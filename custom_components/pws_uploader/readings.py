"""Collect weather readings from Home Assistant sensors."""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import BaseUnitConverter, TemperatureConverter

from .const import CONF_MAX_AGE, DEFAULT_MAX_AGE_MINUTES, LOGGER


class Metric(StrEnum):
    """A weather metric. The value is also the station option key."""

    TEMPERATURE = "temperature"


@dataclass(frozen=True, kw_only=True)
class MetricDescription:
    """How to select a metric's sensor and normalize its value."""

    device_class: SensorDeviceClass
    unit: str
    converter: type[BaseUnitConverter]


METRICS: dict[Metric, MetricDescription] = {
    Metric.TEMPERATURE: MetricDescription(
        device_class=SensorDeviceClass.TEMPERATURE,
        unit=UnitOfTemperature.CELSIUS,
        converter=TemperatureConverter,
    ),
}

# Values are always in the unit given by METRICS, whatever unit the sensor uses.
type Readings = dict[Metric, float]


@callback
def collect_readings(hass: HomeAssistant, options: Mapping[str, Any]) -> Readings:
    """Return the current readings, leaving out unusable and stale sensors."""
    max_age = timedelta(minutes=options.get(CONF_MAX_AGE, DEFAULT_MAX_AGE_MINUTES))
    readings: Readings = {}
    for metric, description in METRICS.items():
        if entity_id := options.get(metric):
            value = _read_sensor(hass, entity_id, description, max_age)
            if value is not None:
                readings[metric] = value
    return readings


def _read_sensor(
    hass: HomeAssistant,
    entity_id: str,
    description: MetricDescription,
    max_age: timedelta,
) -> float | None:
    """Return a sensor's value in the metric's unit, or None if unusable."""
    state = hass.states.get(entity_id)
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        LOGGER.debug("Skipping %s: not available", entity_id)
        return None

    # last_reported also advances when a sensor reports an unchanged value.
    if dt_util.utcnow() - state.last_reported > max_age:
        LOGGER.debug("Skipping %s: last reported %s", entity_id, state.last_reported)
        return None

    try:
        value = float(state.state)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        LOGGER.debug("Skipping %s: %r is not a number", entity_id, state.state)
        return None

    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit not in description.converter.VALID_UNITS:
        LOGGER.debug("Skipping %s: unsupported unit %r", entity_id, unit)
        return None
    return description.converter.convert(value, unit, description.unit)
