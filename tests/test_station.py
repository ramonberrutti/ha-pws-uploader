"""Test recording sensors and summarizing them."""

from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.pws_uploader.station import Station

from .conftest import set_sensor

OPTIONS = {
    "temperature": "sensor.temperature",
    "humidity": "sensor.humidity",
    "pressure": "sensor.pressure",
    "wind_speed": "sensor.wind",
    "wind_gust": "sensor.gust",
    "wind_direction": "sensor.direction",
    "rain": "sensor.rain",
    "max_age": 15,
}
WIND_ONLY = {"wind_speed": "sensor.wind", "max_age": 15}


@pytest.fixture
def bluetooth_station(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Register sensors of one device, like a WS90 connected over BTHome."""
    entry = MockConfigEntry(domain="bthome")
    entry.add_to_hass(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("bthome", "ws90")}
    )
    for name in ("temperature", "wind", "rain"):
        entity_registry.async_get_or_create(
            "sensor",
            "bthome",
            name,
            suggested_object_id=name,
            config_entry=entry,
            device_id=device.id,
        )


class Recorder:
    """Report sensor values at given times to a started station."""

    def __init__(
        self, hass: HomeAssistant, freezer: FrozenDateTimeFactory, options: dict
    ) -> None:
        """Start a station."""
        self.hass = hass
        self.freezer = freezer
        self.station = Station(hass, options)
        self.stop = self.station.async_start()

    async def report(
        self, name: str, unit: str, *values: float | str, every: int = 10
    ) -> None:
        """Report values, waiting after each one."""
        for value in values:
            set_sensor(self.hass, name, value, unit)
            await self.hass.async_block_till_done()
            self.freezer.tick(timedelta(seconds=every))


@pytest.mark.parametrize(
    ("source", "value", "unit", "expected"),
    [
        ("temperature", "21.5", "°C", 21.5),
        ("temperature", "50", "°F", 10),
        ("temperature", "0", "°C", 0),
        ("humidity", "55", "%", 55),
        ("pressure", "1013", "mbar", 1013),
        ("pressure", "29.92", "inHg", 1013.2),
    ],
)
async def test_current_values(
    hass: HomeAssistant, source: str, value: str, unit: str, expected: float
) -> None:
    """Test current values are converted."""
    set_sensor(hass, source, value, unit)
    readings = Station(hass, OPTIONS).collect(60)
    assert readings
    assert getattr(readings, source) == pytest.approx(expected, abs=0.05)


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
    set_sensor(hass, "temperature", value, unit)
    assert not Station(hass, OPTIONS).collect(60)


async def test_skips_missing_sensors(hass: HomeAssistant) -> None:
    """Test sensors that do not exist are left out."""
    assert not Station(hass, OPTIONS).collect(60)


async def test_skips_stale(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Test age counts from the last report, not the last change."""
    station = Station(hass, OPTIONS)
    set_sensor(hass, "temperature", 20, "°C")
    freezer.tick(timedelta(minutes=14))
    set_sensor(hass, "temperature", 20, "°C")  # Same value reported again.
    freezer.tick(timedelta(minutes=14))
    assert station.collect(60)
    freezer.tick(timedelta(minutes=2))
    assert not station.collect(60)


async def test_wind_without_history(hass: HomeAssistant) -> None:
    """Test the current values are used right after starting."""
    set_sensor(hass, "wind", 36, "km/h")
    set_sensor(hass, "direction", 90, "°")
    readings = Station(hass, OPTIONS).collect(60)
    assert readings.wind_avg == pytest.approx(10)
    assert readings.wind_direction == 90
    assert readings.wind_max is None
    assert readings.wind_min is None


async def test_wind_from_speed_only(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test the average is weighted by time and the extremes are found."""
    recorder = Recorder(hass, freezer, WIND_ONLY)
    await recorder.report("wind", "m/s", 100, every=60)  # Before the window.
    await recorder.report("wind", "m/s", 2, 8, every=10)
    await recorder.report("wind", "m/s", 5, every=40)
    readings = recorder.station.collect(60)
    assert readings.window == 60
    assert readings.wind_avg == pytest.approx((2 * 10 + 8 * 10 + 5 * 40) / 60)
    # The first report is exactly at the start of the window.
    assert readings.wind_max is None

    await recorder.report("wind", "m/s", 5, every=1)
    readings = recorder.station.collect(120)
    assert readings.window == 120
    assert readings.wind_max == 100
    assert readings.wind_min == 2


async def test_steady_wind_has_extremes(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test unchanged reports count as reports."""
    recorder = Recorder(hass, freezer, WIND_ONLY)
    await recorder.report("wind", "m/s", 0, 0, 0, 0)
    readings = recorder.station.collect(60)
    assert (readings.wind_avg, readings.wind_max, readings.wind_min) == (0, 0, 0)


async def test_short_interval_uses_a_minute(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test frequent uploads still summarize a full minute."""
    recorder = Recorder(hass, freezer, WIND_ONLY)
    await recorder.report("wind", "m/s", 1, 2, 3, 4)
    readings = recorder.station.collect(10)
    assert readings.window == 60
    assert readings.wind_avg == pytest.approx(2.5)
    assert readings.wind_max == 4


async def test_gust_sensor(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Test the maximum comes from the gust sensor, never below the wind speed."""
    recorder = Recorder(hass, freezer, OPTIONS)
    await recorder.report("wind", "m/s", 5)
    await recorder.report("gust", "m/s", 12, 7)
    readings = recorder.station.collect(60)
    assert readings.wind_max == 12
    assert readings.wind_min is None

    await recorder.report("wind", "m/s", 20, every=100)
    readings = recorder.station.collect(60)
    assert readings.wind_max == 20


async def test_wind_gap_is_left_out(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test time without data does not affect the average."""
    recorder = Recorder(hass, freezer, WIND_ONLY)
    await recorder.report("wind", "m/s", 4, "unavailable", every=20)
    assert not recorder.station.collect(60)
    await recorder.report("wind", "m/s", 8, every=20)
    assert recorder.station.collect(60).wind_avg == pytest.approx(6)


@pytest.mark.parametrize(
    ("directions", "expected"),
    [((350, 10), 0), ((80, 100), 90), ((180, 270), 225), ((0, 180), 180)],
)
async def test_wind_direction(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    directions: tuple[int, ...],
    expected: float,
) -> None:
    """Test directions are averaged around the compass."""
    recorder = Recorder(hass, freezer, OPTIONS)
    await recorder.report("direction", "°", *directions)
    direction = recorder.station.collect(60).wind_direction
    assert (direction - expected + 180) % 360 - 180 == pytest.approx(0, abs=1e-6)


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ((5, 5, 5, 5), 0),
        ((5, 5.5, 6, 6), 1),
        ((5, 6, 0, 0.5), 1.5),  # Reset at midnight.
        ((5, 6, 5.9, 6), 1),  # Noise is not a reset.
        ((5, "unavailable", 6, 6), 1),
    ],
)
async def test_rain(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    values: tuple[float | str, ...],
    expected: float,
) -> None:
    """Test rain is the increase of the counter."""
    recorder = Recorder(hass, freezer, OPTIONS)
    await recorder.report("rain", "mm", *values)
    # Not known until a full window has been recorded.
    assert recorder.station.collect(60).precipitation is None
    freezer.tick(timedelta(seconds=20))
    assert recorder.station.collect(60).precipitation == pytest.approx(expected)


async def test_rain_after_long_gap(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test rain that fell during a long gap is not reported as current."""
    recorder = Recorder(hass, freezer, OPTIONS)
    await recorder.report("rain", "mm", 5, every=3600)
    await recorder.report("rain", "mm", 25, 25.5)
    assert recorder.station.collect(60).precipitation == pytest.approx(0.5)


async def test_history_is_bounded(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test old reports are forgotten, and none are recorded after stopping."""
    recorder = Recorder(hass, freezer, WIND_ONLY)
    await recorder.report("wind", "m/s", *range(80), every=60)
    (samples,) = recorder.station._samples.values()
    assert len(samples) == 61
    recorder.stop()
    await recorder.report("wind", "m/s", 1)
    assert len(samples) == 61


@pytest.mark.usefixtures("bluetooth_station")
async def test_unchanged_values_of_live_device(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test calm and dry weather is reported when only other values change."""
    set_sensor(hass, "wind", 0, "m/s")
    set_sensor(hass, "rain", 12, "mm")
    recorder = Recorder(hass, freezer, OPTIONS)
    await recorder.report("temperature", "°C", *range(400), every=9)
    readings = recorder.station.collect(60)
    assert (readings.wind_avg, readings.wind_max, readings.wind_min) == (0, 0, 0)
    assert readings.precipitation == 0

    # The first rain after an hour without any.
    await recorder.report("rain", "mm", 12.3, every=9)
    assert recorder.station.collect(60).precipitation == pytest.approx(0.3)


@pytest.mark.usefixtures("bluetooth_station")
async def test_silent_device_is_stale(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test nothing is uploaded when the whole device stops reporting."""
    recorder = Recorder(hass, freezer, OPTIONS)
    await recorder.report("wind", "m/s", 3)
    await recorder.report("temperature", "°C", 20, every=901)
    assert not recorder.station.collect(60)
    # Losing the device is not a sign of life.
    await recorder.report("temperature", "°C", "unavailable")
    assert not recorder.station.collect(60)


@pytest.mark.usefixtures("bluetooth_station")
async def test_one_transmission_is_one_report(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test several values received together do not count as several reports."""
    recorder = Recorder(hass, freezer, OPTIONS)
    await recorder.report("wind", "m/s", 3, every=70)
    for _ in range(2):
        await recorder.report("temperature", "°C", 20, 21, every=0)
        await recorder.report("wind", "m/s", 4, every=10)
    readings = recorder.station.collect(60)
    assert readings.wind_avg is not None
    assert readings.wind_min is None


@pytest.mark.parametrize(
    ("elevation", "temperature", "expected"),
    [(0, 15, 954.6), (500, 15, 1013.25), (500, None, 1013.25), (500, 30, 1009.8)],
)
async def test_absolute_pressure(
    hass: HomeAssistant, elevation: int, temperature: float | None, expected: float
) -> None:
    """Test absolute pressure is reduced to sea level."""
    hass.config.elevation = elevation
    set_sensor(hass, "pressure", 954.6, "hPa")
    if temperature is not None:
        # The standard atmosphere has 15 °C at sea level.
        set_sensor(hass, "temperature", temperature - 0.0065 * elevation, "°C")
    station = Station(hass, {**OPTIONS, "absolute_pressure": True})
    assert station.collect(60).pressure == pytest.approx(expected, abs=2)
