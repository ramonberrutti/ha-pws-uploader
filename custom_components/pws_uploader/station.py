"""Record a weather station's sensors and summarize them for upload."""

import math
from collections import deque
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any, NamedTuple, TypeIs

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    EventStateReportedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.util import dt as dt_util

from .const import CONF_ABSOLUTE_PRESSURE, LOGGER, MAX_INTERVAL_SECONDS
from .readings import Readings, Source, max_reading_age, parse_state

# Wind is summarized over at least a minute, even with more frequent uploads.
MIN_WINDOW_SECONDS = 60
# With fewer reports in a window, its extremes say nothing about the wind.
MIN_REPORTS_FOR_EXTREMES = 3
# A counter that drops below this part of its value has been reset. Smaller
# drops are noise. Home Assistant does the same for total_increasing sensors.
RESET_RATIO = 0.9

# Entities updated by the same transmission are written within this time.
SAME_REPORT = timedelta(seconds=1)
STANDARD_TEMPERATURE = 15.0

HISTORY = timedelta(seconds=MAX_INTERVAL_SECONDS)
RECORDED_SOURCES = (
    Source.WIND_SPEED,
    Source.WIND_GUST,
    Source.WIND_DIRECTION,
    Source.RAIN,
)


class Sample(NamedTuple):
    """A sensor report. The value is None if it was not usable."""

    time: datetime
    value: float | None


class Span(NamedTuple):
    """A value and for how many seconds of a window it was current."""

    value: float
    seconds: float


class Station:
    """The sensors of a weather station."""

    def __init__(self, hass: HomeAssistant, options: Mapping[str, Any]) -> None:
        """Initialize the station from the config entry options."""
        self._hass = hass
        self._max_age = max_reading_age(options)
        self._entity_ids: dict[Source, str] = {
            source: options[source] for source in Source if options.get(source)
        }
        self._absolute_pressure: bool = options.get(CONF_ABSOLUTE_PRESSURE, False)
        # Some integrations, such as those using Bluetooth, only write a state
        # when its value changes. Any report from the same device then shows that
        # the other values are still current.
        self._siblings: dict[Source, set[str]] = {
            source: _entities_of_same_device(hass, entity_id)
            for source, entity_id in self._entity_ids.items()
        }
        self._started = dt_util.utcnow()
        self._samples: dict[Source, deque[Sample]] = {}
        for source in RECORDED_SOURCES:
            if entity_id := self._entity_ids.get(source):
                samples = self._samples[source] = deque()
                if state := hass.states.get(entity_id):
                    samples.append(
                        Sample(state.last_reported, parse_state(state, source))
                    )

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Start recording. Return a function that stops it."""
        entity_ids = set().union(*(self._siblings[source] for source in self._samples))
        if not entity_ids:
            return lambda: None
        unsubscribers = (
            async_track_state_change_event(self._hass, entity_ids, self._async_changed),
            # Repeated values count too: steady wind is not missing wind.
            async_track_state_report_event(
                self._hass, entity_ids, self._async_reported
            ),
        )

        @callback
        def async_stop() -> None:
            for unsubscribe in unsubscribers:
                unsubscribe()

        return async_stop

    @callback
    def _async_changed(self, event: Event[EventStateChangedData]) -> None:
        state = event.data["new_state"]
        time = state.last_updated if state else event.time_fired
        self._record(event.data["entity_id"], time, state)

    @callback
    def _async_reported(self, event: Event[EventStateReportedData]) -> None:
        self._record(
            event.data["entity_id"],
            event.data["last_reported"],
            event.data["new_state"],
        )

    def _record(self, entity_id: str, time: datetime, state: State | None) -> None:
        """Record a report and forget the ones that are too old to matter."""
        for source, samples in self._samples.items():
            if self._entity_ids[source] == entity_id:
                samples.append(Sample(time, parse_state(state, source)))
            elif (
                entity_id in self._siblings[source]
                and _is_available(state)
                and samples
                and time - samples[-1].time >= SAME_REPORT
            ):
                # The value was still the same at this time.
                samples.append(Sample(time, samples[-1].value))
            else:
                continue
            # Keep one older sample: its value was current when HISTORY starts.
            while len(samples) > 1 and samples[1].time <= time - HISTORY:
                samples.popleft()

    @callback
    def collect(self, interval: int) -> Readings:
        """Return the readings for an upload that happens every interval seconds."""
        window = max(interval, MIN_WINDOW_SECONDS)
        now = dt_util.utcnow()
        start = now - timedelta(seconds=window)
        wind_avg, wind_max, wind_min = self._wind(start, now)
        return Readings(
            window=window,
            temperature=self._current(Source.TEMPERATURE, now),
            humidity=self._current(Source.HUMIDITY, now),
            pressure=self._pressure(now),
            wind_avg=wind_avg,
            wind_max=wind_max,
            wind_min=wind_min,
            wind_direction=self._wind_direction(start, now),
            precipitation=self._precipitation(start, now),
        )

    def _current(self, source: Source, now: datetime) -> float | None:
        """Return a sensor's value, or None if it is unusable or stale."""
        entity_id = self._entity_ids.get(source)
        if entity_id is None or (state := self._hass.states.get(entity_id)) is None:
            return None
        # last_reported also advances when a sensor reports an unchanged value.
        siblings = map(self._hass.states.get, self._siblings[source])
        last_reported = max(
            [state.last_reported]
            + [s.last_reported for s in siblings if _is_available(s)]
        )
        if now - last_reported > self._max_age:
            LOGGER.debug("Skipping %s: last reported %s", entity_id, last_reported)
            return None
        return parse_state(state, source)

    def _pressure(self, now: datetime) -> float | None:
        """Return the sea-level pressure."""
        pressure = self._current(Source.PRESSURE, now)
        if pressure is None or not self._absolute_pressure:
            return pressure
        temperature = self._current(Source.TEMPERATURE, now)
        if temperature is None:
            temperature = STANDARD_TEMPERATURE
        # Barometric formula with the standard lapse rate of 6.5 °C per km.
        lapse = 0.0065 * self._hass.config.elevation
        return pressure * (1 - lapse / (temperature + 273.15 + lapse)) ** -5.257

    def _wind(
        self, start: datetime, now: datetime
    ) -> tuple[float | None, float | None, float | None]:
        """Return the average, maximum and minimum wind speed."""
        average = maximum = minimum = None
        if self._current(Source.WIND_SPEED, now) is not None:
            samples = self._samples[Source.WIND_SPEED]
            if spans := self._spans(samples, start, now):
                average = _average(spans)
                if _count_reports(samples, start) >= MIN_REPORTS_FOR_EXTREMES:
                    maximum = max(span.value for span in spans)
                    minimum = min(span.value for span in spans)

        if self._current(Source.WIND_GUST, now) is not None:
            spans = self._spans(self._samples[Source.WIND_GUST], start, now)
            candidates = [span.value for span in spans]
            candidates += [value for value in (average, maximum) if value is not None]
            maximum = max(candidates, default=None)
        return average, maximum, minimum

    def _wind_direction(self, start: datetime, now: datetime) -> float | None:
        """Return the average wind direction."""
        current = self._current(Source.WIND_DIRECTION, now)
        if current is None:
            return None
        spans = self._spans(self._samples[Source.WIND_DIRECTION], start, now)
        # Average as vectors, so that 350° and 10° give 0° and not 180°.
        x = sum(math.cos(math.radians(s.value)) * s.seconds for s in spans)
        y = sum(math.sin(math.radians(s.value)) * s.seconds for s in spans)
        if math.hypot(x, y) < 1e-6:
            # Just started, or opposite directions that cancel out.
            return current % 360
        return math.degrees(math.atan2(y, x)) % 360

    def _precipitation(self, start: datetime, now: datetime) -> float | None:
        """Return how much a rain counter went up."""
        if self._started > start or self._current(Source.RAIN, now) is None:
            return None
        total = 0.0
        previous: Sample | None = None
        counter = 0.0  # Highest value since the last reset.
        for sample in self._samples[Source.RAIN]:
            if sample.value is None:
                continue
            if sample.value < counter * RESET_RATIO:
                counter = 0.0
            increase = max(sample.value - counter, 0)
            # After a long gap there is no telling when the rain fell.
            if (
                previous
                and sample.time > start
                and sample.time - previous.time <= self._max_age
            ):
                total += increase
            counter += increase
            previous = sample
        return total

    def _spans(
        self, samples: Iterable[Sample], start: datetime, now: datetime
    ) -> list[Span]:
        """Return the values that were current between start and now."""
        spans = []
        for sample, following in pairwise((*samples, Sample(now, None))):
            if sample.value is None:
                continue
            begin = max(sample.time, start)
            end = min(following.time, sample.time + self._max_age)
            if end > begin or sample.time > start:
                seconds = max((end - begin).total_seconds(), 0)
                spans.append(Span(sample.value, seconds))
        return spans


def _entities_of_same_device(hass: HomeAssistant, entity_id: str) -> set[str]:
    """Return an entity and the ones its integration updates for the same device."""
    registry = er.async_get(hass)
    entry = registry.async_get(entity_id)
    if entry is None or entry.device_id is None:
        return {entity_id}
    return {entity_id} | {
        sibling.entity_id
        for sibling in er.async_entries_for_device(registry, entry.device_id)
        if sibling.config_entry_id == entry.config_entry_id
        and sibling.platform == entry.platform
    }


def _is_available(state: State | None) -> TypeIs[State]:
    """Return True if a state comes from a device that is available."""
    return state is not None and state.state != STATE_UNAVAILABLE


def _average(spans: list[Span]) -> float:
    """Return the average value, weighted by time."""
    seconds = sum(span.seconds for span in spans)
    if not seconds:
        return spans[-1].value
    return sum(span.value * span.seconds for span in spans) / seconds


def _count_reports(samples: Iterable[Sample], start: datetime) -> int:
    """Return how many usable reports arrived after start."""
    count = 0
    previous: datetime | None = None
    for sample in samples:
        if sample.time <= start or sample.value is None:
            continue
        if previous is None or sample.time - previous >= SAME_REPORT:
            count += 1
            previous = sample.time
    return count
