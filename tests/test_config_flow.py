"""Test the config, options and sink flows."""

import pytest
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.pws_uploader.const import DOMAIN
from custom_components.pws_uploader.sinks.windguru import UPLOAD_URL

from .conftest import SENSOR, SUBENTRY_ID, set_temperature

CREDENTIALS = {"uid": "mystation", "password": "secret", "interval": 60}


async def add_sink(hass: HomeAssistant, entry: MockConfigEntry) -> dict:
    """Start adding a WindGuru sink."""
    return await hass.config_entries.subentries.async_init(
        (entry.entry_id, "windguru"), context={"source": SOURCE_USER}
    )


async def reconfigure_sink(hass: HomeAssistant, entry: MockConfigEntry) -> dict:
    """Start reconfiguring the WindGuru sink."""
    return await hass.config_entries.subentries.async_init(
        (entry.entry_id, "windguru"),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": SUBENTRY_ID},
    )


@pytest.mark.parametrize(
    ("name", "title"),
    [
        ({"name": "Home"}, "Home"),
        ({}, "PWS Uploader"),
        ({"name": " "}, "PWS Uploader"),
    ],
)
async def test_add_station(hass: HomeAssistant, name: dict, title: str) -> None:
    """Test adding a station."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**name, "temperature": SENSOR}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == title
    assert result["options"] == {
        "temperature": SENSOR,
        "absolute_pressure": False,
        "max_age": 15,
    }


async def test_station_needs_a_sensor(hass: HomeAssistant) -> None:
    """Test a station without sensors is refused, and any one sensor is enough."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Home"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_sensors"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"wind_speed": "sensor.wind"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == {
        "wind_speed": "sensor.wind",
        "absolute_pressure": False,
        "max_age": 15,
    }


async def test_change_sensors(hass: HomeAssistant, station: MockConfigEntry) -> None:
    """Test changing the sensors of a station."""
    assert await hass.config_entries.async_setup(station.entry_id)
    result = await hass.config_entries.options.async_init(station.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"temperature": "sensor.other", "max_age": 30}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert station.options == {
        "temperature": "sensor.other",
        "absolute_pressure": False,
        "max_age": 30,
    }

    result = await hass.config_entries.options.async_init(station.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"max_age": 30}
    )
    assert result["errors"] == {"base": "no_sensors"}


@pytest.mark.parametrize(
    ("response", "error"),
    [
        ({"text": "ERROR (unknown station)"}, "rejected"),
        ({"exc": TimeoutError()}, "cannot_connect"),
    ],
)
async def test_add_windguru(
    hass: HomeAssistant,
    station: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    response: dict,
    error: str,
) -> None:
    """Test adding WindGuru after a failed attempt starts uploads."""
    set_temperature(hass)
    assert await hass.config_entries.async_setup(station.entry_id)

    aioclient_mock.get(UPLOAD_URL, **response)
    result = await add_sink(hass, station)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], dict(CREDENTIALS)
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    aioclient_mock.clear_requests()
    aioclient_mock.get(UPLOAD_URL, text="OK")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**CREDENTIALS, "uid": " mystation "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)
    (subentry,) = station.subentries.values()
    assert subentry.data == CREDENTIALS
    assert subentry.title == "WindGuru mystation"
    state = hass.states.get("binary_sensor.windguru_mystation_upload_problem")
    assert state.state == "off"


async def test_add_windguru_without_readings(
    hass: HomeAssistant, station: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test an unavailable sensor does not block setup."""
    result = await add_sink(hass, station)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], dict(CREDENTIALS)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert aioclient_mock.call_count == 0


async def test_add_duplicate(
    hass: HomeAssistant, station_with_sink: MockConfigEntry
) -> None:
    """Test a WindGuru station can't be used by two weather stations."""
    other = MockConfigEntry(domain=DOMAIN, options=dict(station_with_sink.options))
    other.add_to_hass(hass)
    result = await add_sink(hass, other)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], dict(CREDENTIALS)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_interval(
    hass: HomeAssistant,
    station_with_sink: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test the password is kept when blank and not tested again."""
    set_temperature(hass)
    result = await reconfigure_sink(hass, station_with_sink)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"uid": "mystation", "interval": 10}
    )
    assert result["reason"] == "reconfigure_successful"
    data = station_with_sink.subentries[SUBENTRY_ID].data
    assert data == {**CREDENTIALS, "interval": 10}
    assert aioclient_mock.call_count == 0


async def test_reconfigure_credentials(
    hass: HomeAssistant,
    station_with_sink: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test new credentials are checked before they are saved."""
    set_temperature(hass)
    aioclient_mock.get(UPLOAD_URL, text="ERROR (unknown station)")
    result = await reconfigure_sink(hass, station_with_sink)
    new = {"uid": "other", "password": "new", "interval": 60}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], dict(new)
    )
    assert result["errors"] == {"base": "rejected"}
    assert station_with_sink.subentries[SUBENTRY_ID].data == CREDENTIALS

    aioclient_mock.clear_requests()
    aioclient_mock.get(UPLOAD_URL, text="OK")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], dict(new)
    )
    assert result["reason"] == "reconfigure_successful"
    subentry = station_with_sink.subentries[SUBENTRY_ID]
    assert subentry.data == new
    assert subentry.title == "WindGuru other"
    assert subentry.unique_id == "windguru_other"
