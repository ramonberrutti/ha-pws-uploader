"""Constants for the PWS Uploader integration."""

import logging
from typing import Final

DOMAIN: Final = "pws_uploader"
LOGGER = logging.getLogger(__package__)

# Station options (config entry).
DEFAULT_NAME: Final = "PWS Uploader"
CONF_ABSOLUTE_PRESSURE: Final = "absolute_pressure"
CONF_MAX_AGE: Final = "max_age"
DEFAULT_MAX_AGE_MINUTES: Final = 15

# Sink settings (config subentries).
CONF_INTERVAL: Final = "interval"
CONF_UID: Final = "uid"
DEFAULT_INTERVAL_SECONDS: Final = 60
MIN_INTERVAL_SECONDS: Final = 10
MAX_INTERVAL_SECONDS: Final = 3600

SINK_WINDGURU: Final = "windguru"
