"""Test collecting readings."""

from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant

from custom_components.pws_uploader.readings import collect_readings

from .conftest import SENSOR, set_temperature

OPTIONS = {"temperature": SENSOR, "max_age": 15}


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [("21.5", "°C", 21.5), ("50", "°F", 10), ("273.15", "K", 0), ("0", "°C", 0)],
)
async def test_converts_to_celsius(
    hass: HomeAssistant, value: str, unit: str, expected: float
) -> None:
    """Test values are normalized to Celsius."""
    set_temperature(hass, value, unit)
    assert collect_readings(hass, OPTIONS) == {"temperature": pytest.approx(expected)}


@pytest.mark.parametrize(
    ("value", "unit"),
    [
        ("unavailable", "°C"),
        ("unknown", "°C"),
        ("warm", "°C"),
        ("nan", "°C"),
        ("inf", "°C"),
        ("20", "hPa"),
        ("20", None),
    ],
)
async def test_skips_unusable(
    hass: HomeAssistant, value: str, unit: str | None
) -> None:
    """Test unusable states are left out."""
    set_temperature(hass, value, unit)
    assert collect_readings(hass, OPTIONS) == {}


async def test_skips_missing_sensor(hass: HomeAssistant) -> None:
    """Test a sensor that does not exist is left out."""
    assert collect_readings(hass, OPTIONS) == {}


async def test_skips_stale(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Test age counts from the last report, not the last change."""
    set_temperature(hass)
    freezer.tick(timedelta(minutes=14))
    set_temperature(hass)  # Same value reported again.
    freezer.tick(timedelta(minutes=14))
    assert collect_readings(hass, OPTIONS)
    freezer.tick(timedelta(minutes=2))
    assert collect_readings(hass, OPTIONS) == {}
