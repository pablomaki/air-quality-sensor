# Air Quality Sensor Firmware for ESP32-C6

## Overview

This firmware runs on the Seeed XIAO ESP32-C6. It is a port of the nRF52840
firmware in [../firmware](../firmware/README.md) to ESP-IDF and esp-matter: the
same sensors and Matter data model, plus firmware updates over Matter OTA. The
decisions behind the port and the flash layout are in [PLAN.md](PLAN.md).

### Key Features

- **Sensor variants**: One build per sensor combination, see [Variants](#variants).
- **Matter over Thread**: Commissioned over Bluetooth LE, which is released
  afterwards, then reports over Thread. Wi-Fi is disabled.
- **Sleepy end device**: Between polls of its Thread parent the radio is off and
  the chip in light sleep, which also keeps self-heating out of the temperature
  reading. See [Power and sleep](#power-and-sleep).
- **Updates over the air**: Signed images, offered by a Matter server and rolled
  back automatically when a new image cannot get back online. See
  [Firmware updates](#firmware-updates).
- **Per-board identity from one binary**: Derived from the factory MAC, see
  [Device identity](#device-identity).
- **Factory reset**: By power cycling five times in a row or holding the BOOT
  button, see [Factory reset](#factory-reset).
- **Thread recovery**: A commissioned device that stays detached from Thread for
  10 minutes reboots, which reattaches it within seconds.

## Variants

Each variant has a defaults fragment in [variants/](variants/) selecting its
sensors, Matter product ID and product name. All use the Matter test vendor ID
`0xFFF1`, so a Matter server only accepts them with `--enable-test-net-dcl`.

| Variant | Product ID | Product name | Sensors |
| --- | --- | --- | --- |
| aqs_001 | `0x8001` | Air Quality Sensor TH-CO2 | SHT41, SCD41 |
| aqs_002 | `0x8002` | Air Quality Sensor VOC | SGP40 |
| aqs_003 | `0x8003` | Air Quality Sensor IAQ | BME680 (BSEC) |
| aqs_004 | `0x8004` | Air Quality Sensor CO2-IAQ | SCD41, BME680 (BSEC) |

The sensors sit on I2C at D4/D5 (GPIO22/GPIO23). The BMP390 is supported too, but
shares its address with the BME680, so the two cannot be fitted together.

### Matter data model

Each quantity is reported on its own endpoint, created only when a fitted sensor
measures it, in this order:

| Device type | Reports | Created when |
| --- | --- | --- |
| Temperature Sensor | temperature | SHT4x, SCD4x or BME680 |
| Humidity Sensor | relative humidity | SHT4x, SCD4x or BME680 |
| Pressure Sensor | pressure | BMP390 or BME680 |
| Air Quality Sensor | air quality, CO2 concentration | always; CO2 with SCD4x |

The Air Quality endpoint is always present, as it is the device type of the
product. Without a gas sensor (SGP40 or BME680) its rating stays *unknown*. With
both it uses the BME680's IAQ. A quantity with no valid reading is reported as
`null`.

### Device identity

The serial number (`AQS-` and the factory MAC in hex), unique ID and setup
discriminator are derived from the SoC's factory MAC on every boot, so every
board flashed with the same image still presents itself as a separate device,
and keeps its identity across a factory reset. The setup passcode is Matter's
test passcode, shared by every board. The serial number and discriminator are
logged at startup:

```
device_identity: Device identity: serial number AQS-..., discriminator 0x...
```

## Building

### Prerequisites

- **ESP-IDF v6.0.2** at `~/esp/esp-idf-v6.0.2`, override with `IDF_PATH`.
- **esp-matter `release/v1.6.1`** at `~/esp/esp-matter`, override with
  `ESP_MATTER_PATH`.
- **Bosch BSEC 2.6.1**, for aqs_003 and aqs_004 only: the `esp32_c2c3` build of
  the generic release, from `~/Downloads/bsec2-6-1-0_generic_release_22102024`
  by default, override with `BSEC_DIR`. The build fails early when it is missing.
- **The OTA signing key**, see [Signing key](#signing-key).

### Build

```bash
scripts/build_variants.sh              # every variant
scripts/build_variants.sh aqs_001      # one variant
scripts/build_variants.sh -p aqs_001   # pristine, discarding build/aqs_001
```

The script sets up the ESP-IDF and esp-matter environment itself (`-E` uses the
current shell's instead). Builds run one at a time, pinned to four cores, because
the Matter step spawns a nested ninja that ignores the outer job count and would
otherwise exhaust RAM. Change the cores with `CPUS`, e.g. `CPUS=0-7`.

Each variant's images land in `bin/<variant>/`:

| File | Use |
| --- | --- |
| `factory.bin` | Merged image for the first flash over USB, at offset `0x0` |
| `app.bin` | Signed application image |
| `<variant>-<version>.ota` | Matter OTA image |
| `<variant>-<version>.json` | Manifest of the OTA image: version, size and checksum |

`bin/` keeps only the newest version of each variant. When committing a new
build, remove the previous version's `.ota` and `.json`; older images stay in the
git history.

### Versions

Matter OTA only offers and accepts an image whose version number is higher than
the running one. For every release, bump both `PROJECT_VER` and
`PROJECT_VER_NUMBER` in [CMakeLists.txt](CMakeLists.txt).

### Signing key

Every image is signed, and a board only accepts updates signed with the same key
as the image it runs. The key lives outside the repository, at
`~/.config/air-quality-sensor/ota_signing_key.pem` (override with
`AQS_SIGNING_KEY`). The build script creates one if it is missing. Back it up:
losing it means reflashing every board over USB. No eFuses are burned, so this is
signature checking without secure boot, and stays reversible.

## Flashing over USB

The first install goes over USB, from a shell with the ESP-IDF environment
(`source ~/esp/esp-idf-v6.0.2/export.sh`). Hold BOOT while plugging the board in
if it does not enter the bootloader on its own:

```bash
esptool --chip esp32c6 write-flash 0x0 bin/aqs_001/factory.bin
```

`factory.bin` covers the flash from `0x0` through the application, including the
`nvs` partition, so this leaves the board uncommissioned. Update boards that are
already paired over the air instead.

### Viewing the log output

The log goes to the USB Serial/JTAG console:

```bash
idf.py -B build/aqs_001 monitor
```

While a USB host is connected, the chip stays out of light sleep so the console
keeps working. It runs warmer then, so temperature reads high; on a charger it
sleeps normally.

## Commissioning

An uncommissioned board advertises over Bluetooth LE. Pair it with a Matter
controller such as Apple Home, then share it to the Matter server that reads the
sensors and serves updates. See
[scripts/README.md](../scripts/README.md#pairing-a-sensor-with-the-matter-server).

## Firmware updates

Updates are offered by a Matter server acting as the OTA provider. Build the new
version, then publish and install it with
[docker/aqs_publish_update.sh](../docker/aqs_publish_update.sh), see
[Firmware updates](../docker/README.md#firmware-updates):

```bash
cd ../docker
DOCKER_HOST=ssh://paavop@192.168.0.74 ./aqs_publish_update.sh ../firmware-esp32c6/bin/aqs_001/aqs_001-1.2.1 10 12
```

The server matches an image to a board by vendor and product ID, so each variant
only receives its own images. A transfer over Thread takes about seven minutes.

After the reboot, the new image has to get back onto the network within 10
minutes. Until then it is unconfirmed, and if it does not make it, the board
rolls back to the previous image. Fabrics, keys and Thread credentials live in
`nvs`, which an update never touches, so the board stays paired either way.

## Factory reset

A commissioned board stops advertising over Bluetooth LE, so a board whose fabric
is lost has to be erased before it can be paired again. Either:

- **Power cycle it five times in a row**, leaving it powered for less than five
  seconds each time, or
- **Hold the BOOT button for five seconds** while it runs.

The board then erases its Matter configuration and its own settings (the boot
count and the BSEC calibration state) and reboots uncommissioned. Its identity
stays the same.

## Status LED

The onboard user LED is a single color, so colors are told apart by blink speed:
fast for green, medium for yellow, slow for red.

| Blinks | Green | Red |
| --- | --- | --- |
| 3 | initialized | initialization failed |
| 2 | started | start failed |
| 1 | sample taken | sample failed |

A single yellow blink is a sample with a warning. `CONFIG_ENABLE_EVENT_LED=n`
turns the LED off.

## Power and sleep

The board is a Matter Intermediate Connectivity Device (ICD). It polls its Thread
parent every 5 seconds while idle and every 200 ms while active, so a message to
it waits up to 5 seconds. Reports it sends itself are not delayed. The intervals
are in [sdkconfig.defaults](sdkconfig.defaults).

## Configuration

Options live in [main/Kconfig.projbuild](main/Kconfig.projbuild). Set them in
`sdkconfig.defaults` for every variant, or in `variants/<variant>.defaults` for
one.

| Option | Default | Meaning |
| --- | --- | --- |
| `SAMPLE_INTERVAL_MS` | 30000 (aqs_002: 5000) | How often the sensors are read |
| `REPORT_INTERVAL_MS` | 60000 | How often the averaged samples are reported over Matter |
| `SCD4X_ALTITUDE` | 10 | Metres above sea level, for CO2 compensation without a pressure sensor |
| `SCD4X_TEMPERATURE_OFFSET_MILLI_C` | 500 | SCD4x self-heating offset, in milli-degrees |
| `BME680_TEMPERATURE_OFFSET_CENTI_C` | 100 | BME680 self-heating offset, in centi-degrees |
| `BME680_STATE_SAVE_INTERVAL_MINUTES` | 60 | How often the BSEC calibration is saved |
| `FACTORY_RESET_POWER_CYCLES` | 5 | Power cycles that trigger a factory reset |
| `FACTORY_RESET_POWER_CYCLE_WINDOW_MS` | 5000 | How short each power cycle has to be |
| `FACTORY_RESET_BUTTON_HOLD_MS` | 5000 | BOOT button hold that triggers a factory reset |
| `THREAD_DETACHED_REBOOT_MINUTES` | 10 | Detached time before a reboot, 0 to disable |
| `THREAD_DIAGNOSTICS_INTERVAL_S` | 30 | Thread link diagnostics log interval, 0 to disable |
| `ENABLE_EVENT_LED` | y | Blink the LED on events |

The partition table in [partitions.csv](partitions.csv) is fixed: moving `nvs`
would orphan every commissioned board.
