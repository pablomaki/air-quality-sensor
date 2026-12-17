# Air Quality Sensor

This repository contains the firmware, hardware design, and scripts for an indoor air quality sensor.

![Air Quality Sensor](images/air_quality_sensor.jpg)

## Features

- **Supported Sensors**: The system supports a variety of sensors for measuring air quality parameters such as:
  - **SHT40/SHT41** temperature and humidity sensor
  - **SGP40** VOC (Volatile Organic Compound) sensor
  - **SCD40/SCD41** Carbon Dioxide (CO2) sensor (includes temperature and humidity reading as well)
  - **BMP390** Pressure sensor
  - **BME680** Gas, humidity, pressure and temperature sensor
- **Electronic paper display**: Support for an Electronic paper display for displaying the measured values.
- **Wireless Communication**: Matter over Thread, so the sensor works with any Matter controller (Apple Home, Google Home, Home Assistant). Bluetooth Low Energy is used only for commissioning.
- **Battery powered**: Battery life sensor and measurement/advertisement frequency dependent, but the default configurations aim for 1+ month up time.
- **Over-the-air updates**: The ESP32-C6 firmware updates over Matter OTA, from the same Matter server, see [docker/](docker/README.md#firmware-updates).
- **Dockerized data receiver**: Reads the sensors through a Matter server, alongside the smart home controller, and republishes the measurements to Prometheus.

![Air Quality Sensor](images/pcb.jpg)

## Structure

- **docker/**: Contains Docker configuration files for setting up the Matter sensor reader.
- **firmware/**: Contains the firmware source code and build files for the air quality sensor on the XIAO nRF52840.
- **firmware-esp32c6/**: Contains the port of the firmware to the XIAO ESP32-C6, with Matter OTA updates. Its design decisions are in `PLAN.md`; built images are in `bin/<variant>/`.
- **pcb/**: Contains the design files for the air quality sensor PCB.
- **enclosure/**: Contains the design files for the air quality sensor enclosure.
- **scripts/**: Contains utility scripts for reading the air quality sensor over Matter and forwarding the data to Prometheus, used by the docker image.

Refer to the README files in each subdirectory for more details.

## TODO
- **Firmware**
    -
- **PCB**
    -
- **Scripts**
    -
- **Other**
    -

## License

This project is licensed under the terms specified in the `LICENSE` file.