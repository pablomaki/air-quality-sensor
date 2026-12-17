# Docker

Deployment for the host that reads the air quality sensors over Matter and
forwards their measurements to Prometheus.

## Files

- **docker-compose.yml**: Defines the bridge service.
- **Dockerfile**: Builds the image for the scripts in [scripts/](../scripts/).
- **aqs_publish_update.sh**: Publishes a firmware update and installs it on
  sensors over Matter OTA, see [Firmware updates](#firmware-updates).

## Matter server

The bridge reads the sensors through a Matter server, which owns the Matter
fabric and is shared by every Matter device and client in the home, so it is not
part of this repository. Use an
[Open Home Foundation Matter Server](https://github.com/matter-js/matterjs-server),
for example the one Home Assistant uses, and point `MATTER_SERVER_URL` at it.

The server needs:

- **`--enable-test-net-dcl`** (`ENABLE_TEST_NET_DCL=true`). The sensors use
  Matter test certificates, which it rejects otherwise. Firmware updates depend
  on it too.
- **Its WebSocket port, 5580 by default, reachable from this host.** The API has
  no authentication, so keep it inside the LAN.
- **IPv6 and mDNS access to the Thread network**, see the server's
  [OS requirements](https://github.com/matter-js/matterjs-server/blob/main/docs/os_requirements.md).

Back up the server's data directory: losing it means pairing every sensor again.

## Bridge

One `aqs_matter_client` container serves all sensors, with Prometheus metrics on
port 8000 told apart by the `sensor` label. Other devices on the Matter server
are ignored, see
[Which devices are tracked](../scripts/README.md#which-devices-are-tracked).

It runs with `network_mode: host`, so `localhost` in `MATTER_SERVER_URL` means
this host.

## Usage

Review the environment variables in `docker-compose.yml`, in particular
`MATTER_SERVER_URL` and `NODE_NAMES`, then start the bridge:

```bash
docker compose up -d --build
```

Run the same after a `git pull` to deploy changes to the bridge.

Pair the sensors with the Matter server before expecting any metrics; the
[scripts README](../scripts/README.md) covers that. To check that the bridge
works, follow its logs:

```bash
docker compose logs -f aqs_matter_client
```

Or scrape the metrics endpoint directly:

```bash
curl -s http://localhost:8000/metrics | grep aqs_
```

## Firmware updates

The Matter server doubles as the OTA provider for the ESP32-C6 sensors.
`aqs_publish_update.sh` does the whole round in one go: it checks a variant's
manifest against its image, uploads the image to the server through the bridge
container, and then updates the given nodes one at a time.

Run it on the build machine, with `DOCKER_HOST` pointing at the host that runs
the bridge. The image is read locally and only the `docker exec` calls go over
SSH, so this needs key login to that host as a user in its `docker` group:

```bash
DOCKER_HOST=ssh://paavop@192.168.0.74 ./aqs_publish_update.sh ../firmware-esp32c6/bin/aqs_001/aqs_001-1.2.1 10 12
```

Run on the bridge host itself, it can instead fetch the image with scp, given
as `user@buildmachine:path/to/aqs_001-1.2.1`, which needs that host's key to be
authorized on the build machine.

The source is the image path without its extension; the `.ota` and `.json` from
`firmware-esp32c6/bin/<variant>/` are both needed. A node only counts as updated
once it reports the new version, which can take a few minutes after the
transfer, and the script stops at the first node that does not get there, so a
bad image never reaches the next sensor. `-s MINUTES` waits between nodes, to
watch one sensor before updating the next. Look up node ids, and the version
each sensor runs, with:

```bash
DOCKER_HOST=ssh://paavop@192.168.0.74 docker exec aqs_matter_client python aqs_matter_nodes.py list
DOCKER_HOST=ssh://paavop@192.168.0.74 docker exec aqs_matter_client python aqs_matter_update.py check 10
```

Do not restart the Matter server while an update runs: that aborts the transfer,
and Home Assistant shares the same server.

A transfer over Thread takes around seven minutes per sensor. Publishing without
node ids just stages the image: the server only offers it to a sensor once an
update of that sensor is requested, here or in another client such as Home
Assistant.

If an update fails, the server still offers that image when the sensor asks for
one during the next 24 hours, so a sensor that rolled back may try it again.
