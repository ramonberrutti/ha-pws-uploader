# PWS Uploader for Home Assistant

Upload readings from your Home Assistant sensors to personal weather station
services.

| Service     | Status    |
| ----------- | --------- |
| WindGuru    | Supported |
| Windy       | Planned   |
| Ecowitt.net | Planned   |

It uploads temperature, humidity, sea-level pressure, wind (average, maximum,
minimum and direction) and rain. All sensors are optional.

## Installation

Requires Home Assistant 2026.10 or newer.

### HACS

[![Open this repository in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ramonberrutti&repository=ha-pws-uploader&category=integration)

1. Use the button above. Or, in HACS, open the menu at the top right, choose
   **Custom repositories**, and add
   `https://github.com/ramonberrutti/ha-pws-uploader` with the type
   **Integration**.
2. Download **PWS Uploader**.
3. Restart Home Assistant.

### Manual

1. Copy `custom_components/pws_uploader` into the `custom_components` folder of
   your Home Assistant configuration.
2. Restart Home Assistant.

## Setup

1. Go to **Settings > Devices & services > Add integration** and choose
   **PWS Uploader**. Name the station and choose its sensors.
2. On the integration page, choose **Add WindGuru** and enter the station's UID,
   password and upload interval. Register the station at WindGuru with the type
   "Other (upload API)" first.

Adding WindGuru uploads the current readings once, to check the details.

Units are converted for you, so a sensor in °F works.

## Wind and rain

You only need a sensor with the current wind speed. Its reports are recorded and
summarized over the upload interval, or over the last minute if you upload more
often than that:

- **Average**: weighted by how long each value lasted. Direction is averaged too.
- **Maximum**: the highest gust if you chose a gust sensor, or the highest wind
  speed.
- **Minimum**: the lowest wind speed.

The minimum, and the maximum without a gust sensor, need at least three reports
in that time. They are left out otherwise.

Rain needs a counter that goes up as it rains, such as daily or total rain.
Resets are handled. Rain is first sent after one full interval, since the amount
is the difference over that time.

## Pressure

Services expect pressure reduced to sea level (relative pressure). If your sensor
reports absolute pressure, turn on **Convert pressure to sea level**. It uses the
elevation in your Home Assistant settings and the outdoor temperature.

## Ecowitt WS90 over Bluetooth

The Shelly version of the WS90 reaches Home Assistant through the BTHome
integration. Choose its gust sensor as the wind gust, its precipitation sensor as
the rain counter, and turn on the pressure conversion.

## Status

Each service gets two entities:

- **Last upload**: when the last upload succeeded.
- **Upload problem**: on when the last upload failed or there was nothing to
  upload. The `error` attribute has the reason.

A reading is left out when its sensor is unavailable or has not reported within
the maximum reading age (15 minutes by default). Reports from other sensors of
the same device count too, since some sensors only report when the value changes.

## Development

Requires Python 3.14.2 or newer.

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

To add a service, subclass `Sink` in `sinks/`, register it in `SINKS`, and add a
subentry flow for its settings. To add a reading, add its sensor to `SOURCES` and
its value to `Readings` in `readings.py`, fill it in `station.py`, and add it to
each sink that accepts it and to the translations.

## License

[MIT](LICENSE)
