"""Weather readings and the sensors they come from."""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    DEGREE,
    PERCENTAGE,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import State
from homeassistant.util.unit_conversion import (
    BaseUnitConverter,
    DistanceConverter,
    PressureConverter,
    SpeedConverter,
    TemperatureConverter,
)

from .const import CONF_MAX_AGE, DEFAULT_MAX_AGE_MINUTES, LOGGER


class Source(StrEnum):
    """A sensor of the weather station. The value is also the option key."""

    TEMPERATURE = "temperature"
    HUMIDITY = "humidity"
    PRESSURE = "pressure"
    WIND_SPEED = "wind_speed"
    WIND_GUST = "wind_gust"
    WIND_DIRECTION = "wind_direction"
    RAIN = "rain"


@dataclass(frozen=True, kw_only=True)
class SourceDescription:
    """How to select a sensor and normalize its value."""

    unit: str
    # Without a converter, only sensors that already use the unit are accepted.
    converter: type[BaseUnitConverter] | None = None
    # Without device classes, sensors are selected by unit.
    device_classes: tuple[SensorDeviceClass, ...] = ()


# Some integrations, such as BTHome, use the generic speed and pressure classes
# and have no device class for directions.
_WIND = SourceDescription(
    unit=UnitOfSpeed.METERS_PER_SECOND,
    converter=SpeedConverter,
    device_classes=(SensorDeviceClass.WIND_SPEED, SensorDeviceClass.SPEED),
)

SOURCES: dict[Source, SourceDescription] = {
    Source.TEMPERATURE: SourceDescription(
        unit=UnitOfTemperature.CELSIUS,
        converter=TemperatureConverter,
        device_classes=(SensorDeviceClass.TEMPERATURE,),
    ),
    Source.HUMIDITY: SourceDescription(
        unit=PERCENTAGE, device_classes=(SensorDeviceClass.HUMIDITY,)
    ),
    Source.PRESSURE: SourceDescription(
        unit=UnitOfPressure.HPA,
        converter=PressureConverter,
        device_classes=(
            SensorDeviceClass.ATMOSPHERIC_PRESSURE,
            SensorDeviceClass.PRESSURE,
        ),
    ),
    Source.WIND_SPEED: _WIND,
    Source.WIND_GUST: _WIND,
    Source.WIND_DIRECTION: SourceDescription(unit=DEGREE),
    Source.RAIN: SourceDescription(
        unit=UnitOfLength.MILLIMETERS,
        converter=DistanceConverter,
        device_classes=(SensorDeviceClass.PRECIPITATION,),
    ),
}


@dataclass(frozen=True, kw_only=True)
class Readings:
    """Readings to upload. None means not available."""

    # Seconds that the wind and precipitation values cover.
    window: int
    temperature: float | None = None  # °C
    humidity: float | None = None  # %
    pressure: float | None = None  # hPa, at sea level
    wind_avg: float | None = None  # m/s
    wind_max: float | None = None  # m/s
    wind_min: float | None = None  # m/s
    wind_direction: float | None = None  # °
    precipitation: float | None = None  # mm

    def __bool__(self) -> bool:
        """Return True if there is anything to upload."""
        return any(
            value is not None for key, value in vars(self).items() if key != "window"
        )


def max_reading_age(options: Mapping[str, Any]) -> timedelta:
    """Return how long a sensor's last report can be used."""
    return timedelta(minutes=options.get(CONF_MAX_AGE, DEFAULT_MAX_AGE_MINUTES))


def parse_state(state: State | None, source: Source) -> float | None:
    """Return a state's value in the source's unit, or None if unusable."""
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    try:
        value = float(state.state)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        LOGGER.debug("Skipping %s: %r is not a number", state.entity_id, state.state)
        return None

    description = SOURCES[source]
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit == description.unit:
        return value
    if description.converter is None or unit not in description.converter.VALID_UNITS:
        LOGGER.debug("Skipping %s: unsupported unit %r", state.entity_id, unit)
        return None
    return description.converter.convert(value, unit, description.unit)
