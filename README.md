# PWS Uploader for Home Assistant

Upload readings from your Home Assistant sensors to personal weather station
services.

| Service     | Status    | Readings    |
| ----------- | --------- | ----------- |
| WindGuru    | Supported | Temperature |
| Windy       | Planned   |             |
| Ecowitt.net | Planned   |             |

## Installation

Requires Home Assistant 2026.10 or newer.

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

## Status

Each service gets two entities:

- **Last upload**: when the last upload succeeded.
- **Upload problem**: on when the last upload failed or there was nothing to
  upload. The `error` attribute has the reason.

A reading is left out when its sensor is unavailable or has not reported within
the maximum reading age (15 minutes by default). Some sensors only report when
the value changes. Increase the age for those.

## Development

Requires Python 3.14.2 or newer.

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

To add a service, subclass `Sink` in `sinks/`, register it in `SINKS`, and add a
subentry flow for its settings. To add a reading, add it to `Metric` and
`METRICS` in `readings.py`, to the parameters of each sink that accepts it, and
to the translations.
