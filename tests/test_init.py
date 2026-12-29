"""Test scheduled uploads and the status entities."""

from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.pws_uploader.const import DOMAIN
from custom_components.pws_uploader.sinks.windguru import UPLOAD_URL

from .conftest import SUBENTRY_ID, set_sensor, set_temperature

LAST_UPLOAD = "sensor.windguru_mystation_last_upload"
PROBLEM = "binary_sensor.windguru_mystation_upload_problem"


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set up the entry and wait for the first upload."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def advance(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: int = 61
) -> None:
    """Move time forward and run what became due."""
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_uploads_fail_and_recover(
    hass: HomeAssistant,
    station_with_sink: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test uploads repeat and the entities follow the result."""
    aioclient_mock.get(UPLOAD_URL, text="OK")
    set_temperature(hass)
    await setup(hass, station_with_sink)
    assert aioclient_mock.call_count == 1
    assert hass.states.get(PROBLEM).state == "off"
    uploaded = hass.states.get(LAST_UPLOAD).state
    assert dt_util.parse_datetime(uploaded) == dt_util.utcnow().replace(microsecond=0)

    aioclient_mock.clear_requests()
    aioclient_mock.get(UPLOAD_URL, text="ERROR (unknown station)")
    await advance(hass, freezer)
    assert aioclient_mock.call_count == 1
    problem = hass.states.get(PROBLEM)
    assert problem.state == "on"
    assert "unknown station" in problem.attributes["error"]
    assert hass.states.get(LAST_UPLOAD).state == uploaded

    aioclient_mock.clear_requests()
    aioclient_mock.get(UPLOAD_URL, text="OK")
    await advance(hass, freezer)
    problem = hass.states.get(PROBLEM)
    assert problem.state == "off"
    assert problem.attributes["error"] is None
    assert hass.states.get(LAST_UPLOAD).state != uploaded


async def test_no_request_without_readings(
    hass: HomeAssistant,
    station_with_sink: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test nothing is sent when the sensor is unavailable."""
    set_temperature(hass, "unavailable")
    await setup(hass, station_with_sink)
    assert aioclient_mock.call_count == 0
    assert hass.states.get(PROBLEM).state == "on"
    assert hass.states.get(LAST_UPLOAD).state == "unknown"


async def test_uploads_recorded_wind(
    hass: HomeAssistant,
    station_with_sink: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test the wind between uploads is recorded and summarized."""
    hass.config_entries.async_update_entry(
        station_with_sink, options={"wind_speed": "sensor.wind", "max_age": 15}
    )
    aioclient_mock.get(UPLOAD_URL, text="OK")
    set_sensor(hass, "wind", 10, "kn")
    await setup(hass, station_with_sink)
    for speed in (10, 20, 30):
        freezer.tick(timedelta(seconds=15))
        set_sensor(hass, "wind", speed, "kn")
        await hass.async_block_till_done()
    await advance(hass, freezer, 15)
    await advance(hass, freezer, 1)

    query = aioclient_mock.mock_calls[-1][1].query
    assert aioclient_mock.call_count == 2
    assert float(query["wind_avg"]) == pytest.approx(17.5, abs=0.5)
    assert query["wind_max"] == "30.0"
    assert query["wind_min"] == "10.0"


async def test_waits_for_startup(
    hass: HomeAssistant,
    station_with_sink: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test the first upload happens once Home Assistant has started."""
    aioclient_mock.get(UPLOAD_URL, text="OK")
    hass.set_state(CoreState.starting)
    await setup(hass, station_with_sink)
    assert aioclient_mock.call_count == 0
    assert hass.states.get(PROBLEM).state == "unknown"

    set_temperature(hass)
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert aioclient_mock.call_count == 1
    assert hass.states.get(PROBLEM).state == "off"


async def test_uploads_with_entities_disabled(
    hass: HomeAssistant,
    station_with_sink: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test uploads do not depend on the status entities."""
    for platform, key in (
        ("sensor", "last_upload"),
        ("binary_sensor", "upload_problem"),
    ):
        entity_registry.async_get_or_create(
            platform,
            DOMAIN,
            f"{SUBENTRY_ID}_{key}",
            disabled_by=er.RegistryEntryDisabler.USER,
        )
    aioclient_mock.get(UPLOAD_URL, text="OK")
    set_temperature(hass)
    await setup(hass, station_with_sink)
    assert not hass.states.async_entity_ids("binary_sensor")
    await advance(hass, freezer)
    assert aioclient_mock.call_count == 2


async def test_removing_sink_stops_uploads(
    hass: HomeAssistant,
    station_with_sink: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test removing the sink removes its entities and stops uploads."""
    aioclient_mock.get(UPLOAD_URL, text="OK")
    set_temperature(hass)
    await setup(hass, station_with_sink)
    hass.config_entries.async_remove_subentry(station_with_sink, SUBENTRY_ID)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(PROBLEM) is None
    await advance(hass, freezer)
    assert aioclient_mock.call_count == 1


async def test_unload_stops_uploads(
    hass: HomeAssistant,
    station_with_sink: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test unloading the station stops uploads."""
    aioclient_mock.get(UPLOAD_URL, text="OK")
    set_temperature(hass)
    await setup(hass, station_with_sink)
    assert await hass.config_entries.async_unload(station_with_sink.entry_id)
    await advance(hass, freezer)
    assert aioclient_mock.call_count == 1
