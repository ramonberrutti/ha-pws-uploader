"""WindGuru station upload API.

https://www.windguru.cz/stations/upload_api.php
"""

import hashlib
import time

from aiohttp import ClientError, ClientTimeout
from homeassistant.const import CONF_PASSWORD

from ..const import CONF_INTERVAL, CONF_UID
from ..readings import Metric, Readings
from .base import Sink, SinkConnectionError, SinkRejectedError

# The documentation uses http, but https works too.
UPLOAD_URL = "https://www.windguru.cz/upload/api.php"
TIMEOUT = ClientTimeout(total=20)

# WindGuru parameter name for each metric.
PARAMETERS: dict[Metric, str] = {
    Metric.TEMPERATURE: "temperature",  # °C
}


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
            "interval": str(self._config[CONF_INTERVAL]),
        }
        for metric, parameter in PARAMETERS.items():
            if metric in readings:
                params[parameter] = f"{readings[metric]:.1f}"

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
