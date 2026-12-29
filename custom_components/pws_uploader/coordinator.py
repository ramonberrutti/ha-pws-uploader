"""Scheduled uploads to a sink."""

from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import CONF_INTERVAL, DOMAIN, LOGGER
from .sinks import SINKS, SinkError
from .station import Station

# Upload coordinators by config subentry ID.
type PwsUploaderConfigEntry = ConfigEntry[dict[str, UploadCoordinator]]


class UploadCoordinator(DataUpdateCoordinator[datetime | None]):
    """Upload readings to one sink. The data is the time of the last success."""

    config_entry: PwsUploaderConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: PwsUploaderConfigEntry,
        subentry: ConfigSubentry,
        station: Station,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {subentry.title}",
            update_interval=timedelta(seconds=subentry.data[CONF_INTERVAL]),
        )
        self.subentry = subentry
        self._station = station
        self._sink = SINKS[subentry.subentry_type](
            async_get_clientsession(hass), subentry.data
        )

    async def _async_update_data(self) -> datetime:
        """Upload the current readings."""
        readings = self._station.collect(self.subentry.data[CONF_INTERVAL])
        if not readings:
            raise UpdateFailed("No up-to-date sensor readings to upload")
        try:
            await self._sink.async_upload(readings)
        except SinkError as err:
            raise UpdateFailed(str(err)) from err
        return dt_util.utcnow()
