"""Shared fixtures."""

from types import MappingProxyType

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.pws_uploader.const import DOMAIN

SENSOR = "sensor.outdoor"
SUBENTRY_ID = "windguru_subentry"


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom integrations in every test."""


@pytest.fixture
def station(hass: HomeAssistant) -> MockConfigEntry:
    """Return a weather station without sinks."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Home",
        options={"temperature": SENSOR, "max_age": 15},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def station_with_sink(hass: HomeAssistant, station: MockConfigEntry) -> MockConfigEntry:
    """Return a weather station with a WindGuru sink."""
    hass.config_entries.async_add_subentry(
        station,
        ConfigSubentry(
            data=MappingProxyType(
                {"uid": "mystation", "password": "secret", "interval": 60}
            ),
            subentry_id=SUBENTRY_ID,
            subentry_type="windguru",
            title="WindGuru mystation",
            unique_id="windguru_mystation",
        ),
    )
    return station


def set_sensor(hass: HomeAssistant, name: str, value: float | str, unit: str) -> None:
    """Report a value for a sensor."""
    hass.states.async_set(f"sensor.{name}", str(value), {"unit_of_measurement": unit})


def set_temperature(
    hass: HomeAssistant, value: str = "21.54", unit: str | None = "°C"
) -> None:
    """Set the outdoor temperature."""
    hass.states.async_set(
        SENSOR, value, {"unit_of_measurement": unit, "device_class": "temperature"}
    )
