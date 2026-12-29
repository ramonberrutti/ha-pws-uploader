"""Test the WindGuru sink."""

import hashlib
from unittest.mock import patch

import pytest
from aiohttp import ClientConnectionError
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.pws_uploader.readings import Readings
from custom_components.pws_uploader.sinks import (
    SinkConnectionError,
    SinkRejectedError,
    WindGuruSink,
)
from custom_components.pws_uploader.sinks.windguru import UPLOAD_URL


@pytest.fixture
def sink(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> WindGuruSink:
    """Return a sink using the mocked session."""
    return WindGuruSink(
        async_get_clientsession(hass),
        {"uid": "mystation", "password": "secret", "interval": 120},
    )


async def test_request(sink: WindGuruSink, aioclient_mock: AiohttpClientMocker) -> None:
    """Test the parameters and authentication of a request."""
    aioclient_mock.get(UPLOAD_URL, text="OK")
    await sink.async_upload(Readings(window=120, temperature=-3.26))
    await sink.async_upload(Readings(window=120, temperature=-3.26))

    first, second = (dict(call[1].query) for call in aioclient_mock.mock_calls)
    salt = first.pop("salt")
    assert salt != second["salt"]
    assert first == {
        "uid": "mystation",
        "hash": hashlib.md5(f"{salt}mystationsecret".encode()).hexdigest(),
        "interval": "120",
        "temperature": "-3.3",
    }


async def test_all_readings(
    sink: WindGuruSink, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the parameter names and units of all readings."""
    aioclient_mock.get(UPLOAD_URL, text="OK")
    await sink.async_upload(
        Readings(
            window=120,
            temperature=0,
            humidity=55.5,
            pressure=1013.25,
            wind_avg=10,
            wind_max=15,
            wind_min=0,
            wind_direction=359.7,
            precipitation=0.254,
        )
    )
    query = dict(aioclient_mock.mock_calls[0][1].query)
    for key in ("uid", "salt", "hash"):
        del query[key]
    assert query == {
        "interval": "120",
        "temperature": "0.0",
        "rh": "55.5",
        "mslp": "1013.2",
        "wind_avg": "19.4",
        "wind_max": "29.2",
        "wind_min": "0.0",
        "wind_direction": "0",
        "precip": "0.25",
        "precip_interval": "120",
    }


async def test_documented_hash(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the hash against the example in WindGuru's documentation."""
    aioclient_mock.get(UPLOAD_URL, text="OK")
    sink = WindGuruSink(
        async_get_clientsession(hass),
        {"uid": "stationXY", "password": "supersecret", "interval": 60},
    )
    with patch(
        "custom_components.pws_uploader.sinks.windguru.time.time_ns",
        return_value=20180214171400,
    ):
        await sink.async_upload(Readings(window=60, temperature=20.5))
    query = aioclient_mock.mock_calls[0][1].query
    assert query["hash"] == "c9441d30280f4f6f4946fe2b2d360df5"


@pytest.mark.parametrize(
    ("response", "error", "message"),
    [
        ({"text": "ERROR (unknown station)"}, SinkRejectedError, "unknown station"),
        ({"text": ""}, SinkRejectedError, "HTTP 200"),
        ({"status": 403, "text": "OK"}, SinkRejectedError, "rejected"),
        ({"status": 503}, SinkConnectionError, "HTTP 503"),
        ({"exc": TimeoutError()}, SinkConnectionError, "TimeoutError"),
        (
            {"exc": ClientConnectionError("https://x/?hash=abc")},
            SinkConnectionError,
            "ClientConnectionError",
        ),
    ],
)
async def test_errors(
    sink: WindGuruSink,
    aioclient_mock: AiohttpClientMocker,
    response: dict,
    error: type[Exception],
    message: str,
) -> None:
    """Test failures are classified and do not leak the request."""
    aioclient_mock.get(UPLOAD_URL, **response)
    with pytest.raises(error, match=message) as exc_info:
        await sink.async_upload(Readings(window=60, temperature=20))
    assert "hash=" not in str(exc_info.value)
