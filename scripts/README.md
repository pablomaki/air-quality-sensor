# Scripts

Utility scripts for reading the air quality sensor over Matter and forwarding its
measurements to Prometheus and MQTT.

The sensor is a Matter over Thread device. It has no vendor cloud and no local
HTTP API, so the only way to read it is to speak Matter to it. A Matter server
does that, paired with the sensor as another administrator alongside Apple Home -
Matter's multi-admin support means both controllers see the device at the same
time and neither disturbs the other. The server is shared with other Matter
devices and runs separately, see [docker/](../docker/README.md#matter-server).

Reading the values back out of Apple Home instead is not possible: Apple exposes
no local API for accessory state, so the data has to come from the device.

## Files

- **aqs_matter_client.py**: Subscribes to the sensors' Matter attributes through
  the Matter server, exposes them as Prometheus metrics and publishes them to MQTT.
- **aqs_matter_commission.py**: Pairs a sensor with the Matter server.
- **aqs_matter_nodes.py**: Lists the nodes on the Matter server and removes
  unwanted ones.
- **aqs_matter_update.py**: Uploads firmware images to the Matter server and
  installs them over Matter OTA. An update only counts as done once the sensor
  reports the new version: the server answers as soon as the update is offered,
  and the sensor rolls back an image that does not get back online. Normally
  driven by [docker/aqs_publish_update.sh](../docker/aqs_publish_update.sh).

The scripts run in the container defined in [docker/](../docker/); see that
directory's README for the deployment.

## Exported metrics

Every metric carries `sensor` and `node_id` labels, so one process serves all
sensors on the Matter server.

| Metric | Unit | Matter cluster |
| --- | --- | --- |
| `aqs_temperature_celsius` | °C | Temperature Measurement (0x0402) |
| `aqs_humidity_percent` | % RH | Relative Humidity Measurement (0x0405) |
| `aqs_pressure_hpa` | hPa | Pressure Measurement (0x0403) |
| `aqs_co2_ppm` | ppm | CO2 Concentration Measurement (0x040D) |
| `aqs_air_quality` | 0 unknown … 6 extremely poor | Air Quality (0x005B) |
| `aqs_node_available` | 0 or 1 | reachability, from the Matter server |
| `aqs_last_update_timestamp_seconds` | unix time | last attribute report received |
| `aqs_bridge_connected` | 0 or 1 | bridge to Matter server connection |

A measurement the firmware reports as null - no valid sample - is removed from
the metrics rather than published as zero, so it reads as absent in Prometheus.

The same values are published to MQTT as `<sensor name>/<measurement>`, matching
the topic layout the old BLE client used, with `air_quality` published as its
readable name for [MQTTThing](https://github.com/arachnetech/homebridge-mqttthing).

The VOC and IAQ indices the BLE firmware exposed are not available: the firmware
folds them into the Air Quality rating and does not publish the raw index over
Matter. Battery level is likewise not published.

### Which devices are tracked

The Matter server usually holds other devices as well, and some of them measure
temperature or humidity too. Only nodes whose Matter ProductName starts with
`Air Quality Sensor`, which every firmware variant's does, and nodes listed in
`NODE_NAMES` are exported.

## Dependencies

- **Python 3.9+**
- **`aiohttp`** - WebSocket client for the Matter server
- **`paho-mqtt`** - MQTT communication
- **`prometheus-client`** - Metrics collection and HTTP server
- A running **Matter server**, see [docker/](../docker/README.md#matter-server)

## Network requirements

These apply to the host running the Matter server, not to the one running these
scripts.

The sensor is a Thread end device. The Matter server reaches it over IPv6 through
a Thread border router - an Apple TV or HomePod if the sensor is in Apple Home -
which advertises a route to the Thread mesh prefix on the LAN. Verify that the
route appears, which needs the border router to be up:

```bash
ip -6 route show | grep -i fd
```

If it does not, Linux may be ignoring the advertisements. Enable them for the LAN
interface, replacing `eth0` with the actual one:

```bash
sudo tee /etc/sysctl.d/99-thread.conf <<'EOF'
net.ipv6.conf.eth0.accept_ra = 2
net.ipv6.conf.eth0.accept_ra_rt_info_max_plen = 64
EOF
sudo sysctl -p /etc/sysctl.d/99-thread.conf
```

## Pairing a sensor with the Matter server

If the sensor is already in Apple Home, open pairing mode there rather than
factory resetting it - that keeps the Apple Home pairing intact and adds the
Matter server as another administrator. If Home Assistant uses the same server,
adding the sensor there has the same effect. Otherwise:

1. In the Home app, open the accessory's settings.
2. Choose *Turn On Pairing Mode* and note the setup code it shows.
3. Run the commissioning helper with that code:

```bash
docker exec -it aqs_matter_client python aqs_matter_commission.py 1234-567-8901
```

The helper prints the node id the sensor was assigned. Put it in `NODE_NAMES` in
[docker-compose.yml](../docker/docker-compose.yml) to control the `sensor` label
its metrics carry, then restart the bridge.

For a factory-fresh sensor that is not in any fabric yet, commissioning has to
run over Bluetooth and has to supply the Thread network credentials first. Start
the Matter server with `--bluetooth-adapter 0`, push the dataset, then pair with
the code from the sensor's onboarding label:

```bash
docker exec -it aqs_matter_client python aqs_matter_commission.py --ble 1234-567-8901
```

## Managing the nodes

List what the Matter server currently holds, including devices other than the
sensors:

```bash
docker exec -it aqs_matter_client python aqs_matter_nodes.py list
```

A failed commissioning attempt leaves a node entry behind that will always read
as unreachable, because no device was ever paired to it. Remove those:

```bash
docker exec -it aqs_matter_client python aqs_matter_nodes.py remove <node id>
```

Removing a node that is genuinely paired also tells the device to drop this
fabric, so it disappears from every client of the Matter server, Home Assistant
included; it stays in any other controller's fabric, such as Apple Home.
Removing a leftover entry only clears the server's own storage, since there is no
device on the other end to inform.

## Troubleshooting commissioning

`Commission with code failed` means the Matter server never completed the
pairing. The reason is in the server's own log, which is far more specific than
the helper's error. The usual causes:

- **The test certificate was refused.** The error mentions a test or development
  certificate. Start the Matter server with `--enable-test-net-dcl`.

- **The device was never discovered.** Confirm the sensor is actually advertising
  while pairing mode is open, on the Matter server's host:

  ```bash
  avahi-browse -rt _matterc._udp
  ```

  An empty result means either pairing mode is closed or the border router is
  not relaying the Thread mesh's mDNS onto the LAN.

- **The device was discovered but could not be reached.** This is the IPv6 route
  described above: without it the host resolves the sensor's address and then
  cannot route to it. Verify with `ip -6 route show | grep -i fd`, and ping the
  address `avahi-browse` reported.

- **The commissioning window expired.** It is open for a limited time, and the
  code changes every time it is reopened. Open pairing mode in the Home app
  immediately before running the helper, not minutes ahead.

- **The fabric limit was reached.** The firmware allows five, so this only
  happens after repeated failed attempts have left stale fabrics behind.

## Running outside Docker

```bash
pip install aiohttp paho-mqtt prometheus-client
MATTER_SERVER_URL=ws://localhost:5580/ws PROMETHEUS_PORT=8000 python -u aqs_matter_client.py
```

## Configuration

The scripts are configured through environment variables. All of them read
`MATTER_SERVER_URL`; the rest only concern the bridge.

| Variable | Default | Description |
| --- | --- | --- |
| `MATTER_SERVER_URL` | `ws://localhost:5580/ws` | Matter server WebSocket API |
| `NODE_NAMES` | *(empty)* | `<node id>:<name>` pairs, comma separated |
| `PROMETHEUS_PORT` | `8000` | Port the metrics endpoint listens on |
| `BROKER` | *(empty)* | MQTT broker address; empty disables MQTT |
| `PORT` | `1883` | MQTT broker port |
| `USERNAME` | *(empty)* | MQTT username |
| `PASSWORD` | *(empty)* | MQTT password |

Without `NODE_NAMES` a sensor is named from its Matter NodeLabel, falling back to
its ProductName and then to `node_<id>`. Sensors of the same variant share a
ProductName, so name them to keep their metrics and MQTT topics apart.

## Notes on reporting rate

The bridge never polls. The Matter server holds a subscription and the sensors
push reports to it, so how often values change is set by the firmware's
`CONFIG_REPORT_INTERVAL_MS` and by the subscription intervals the Matter server
negotiates. Scraping Prometheus faster than the firmware reports just re-reads
the last value; use `aqs_last_update_timestamp_seconds` to alert on a sensor that
has gone quiet.
