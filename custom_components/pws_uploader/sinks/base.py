"""Base class for sinks."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any

from aiohttp import ClientSession

from ..readings import Readings


class SinkError(Exception):
    """An upload failed. The message is shown to the user: no credentials."""


class SinkConnectionError(SinkError):
    """The service could not be reached."""


class SinkRejectedError(SinkError):
    """The service refused the upload."""


class Sink(ABC):
    """A service that accepts weather readings."""

    def __init__(self, session: ClientSession, config: Mapping[str, Any]) -> None:
        """Initialize the sink from its config subentry data."""
        self._session = session
        self._config = config

    @abstractmethod
    async def async_upload(self, readings: Readings) -> None:
        """Upload readings, raising SinkError on failure."""
