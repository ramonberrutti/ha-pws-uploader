"""Services that weather readings can be uploaded to."""

from ..const import SINK_WINDGURU
from .base import Sink, SinkConnectionError, SinkError, SinkRejectedError
from .windguru import WindGuruSink

# Keyed by config subentry type.
SINKS: dict[str, type[Sink]] = {
    SINK_WINDGURU: WindGuruSink,
}

__all__ = [
    "SINKS",
    "Sink",
    "SinkConnectionError",
    "SinkError",
    "SinkRejectedError",
    "WindGuruSink",
]
