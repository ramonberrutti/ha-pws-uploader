"""WindGuru station upload API.

https://www.windguru.cz/stations/upload_api.php
"""

import hashlib
import time

from aiohttp import ClientError, ClientTimeout
from homeassistant.const import CONF_PASSWORD, UnitOfSpeed
from homeassistant.util.unit_conversion import SpeedConverter

from ..const import CONF_UID
from ..readings import Readings
from .base import Sink, SinkConnectionError, SinkRejectedError

# The documentation uses http, but https works too.
UPLOAD_URL = "https://www.windguru.cz/upload/api.php"
TIMEOUT = ClientTimeout(total=20)


def _measurements(readings: Readings) -> dict[str, str]:
    """Return the WindGuru parameters for the available readings."""
    params: dict[str, str] = {}
    for parameter, speed in (
        ("wind_avg", readings.wind_avg),
        ("wind_max", readings.wind_max),
        ("wind_min", readings.wind_min),
    ):
        if speed is not None:
            knots = SpeedConverter.convert(
                speed, UnitOfSpeed.METERS_PER_SECOND, UnitOfSpeed.KNOTS
            )
            params[parameter] = f"{knots:.1f}"
    if readings.wind_direction is not None:
        params["wind_direction"] = str(round(readings.wind_direction) % 360)
    if readings.temperature is not None:
        params["temperature"] = f"{readings.temperature:.1f}"
    if readings.humidity is not None:
        params["rh"] = f"{readings.humidity:.1f}"
    if readings.pressure is not None:
        params["mslp"] = f"{readings.pressure:.1f}"
    if readings.precipitation is not None:
        params["precip"] = f"{readings.precipitation:.2f}"
        params["precip_interval"] = str(readings.window)
    return params


class WindGuruSink(Sink):
    """Upload readings to a WindGuru station."""

    async def async_upload(self, readings: Readings) -> None:
        """Upload readings to WindGuru."""
        uid = self._config[CONF_UID]
        # The salt must be different in every request.
        salt = str(time.time_ns())
        digest = hashlib.md5(
            f"{salt}{uid}{self._config[CONF_PASSWORD]}".encode(),
            usedforsecurity=False,
        ).hexdigest()
        params = {
            "uid": uid,
            "salt": salt,
            "hash": digest,
            "interval": str(readings.window),
            **_measurements(readings),
        }

        try:
            async with self._session.get(
                UPLOAD_URL, params=params, timeout=TIMEOUT
            ) as response:
                status = response.status
                body = (await response.text(errors="replace")).strip()
        except (ClientError, TimeoutError) as err:
            # Not str(err): aiohttp can include the URL, which holds the hash.
            raise SinkConnectionError(
                f"Could not reach WindGuru ({type(err).__name__})"
            ) from None

        if status >= 500:
            raise SinkConnectionError(f"WindGuru returned HTTP {status}")
        # Errors such as "ERROR (unknown station)" arrive with HTTP 200.
        if status != 200 or not body.startswith("OK"):
            raise SinkRejectedError(
                f"WindGuru rejected the upload: {body[:200] or f'HTTP {status}'}"
            )
