"""The PWS Uploader integration."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.start import async_at_started

from .coordinator import PwsUploaderConfigEntry, UploadCoordinator
from .station import Station

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: PwsUploaderConfigEntry) -> bool:
    """Set up a weather station and its sinks."""
    station = Station(hass, entry.options)
    entry.async_on_unload(station.async_start())
    entry.runtime_data = {
        subentry_id: UploadCoordinator(hass, entry, subentry, station)
        for subentry_id, subentry in entry.subentries.items()
    }
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def async_start_uploads(hass: HomeAssistant) -> None:
        for coordinator in entry.runtime_data.values():
            # Coordinators only run while they have a listener. Keep uploading
            # even if the user disables all the status entities.
            entry.async_on_unload(coordinator.async_add_listener(_noop))
            entry.async_create_background_task(
                hass, coordinator.async_refresh(), f"{coordinator.name} first upload"
            )

    # Sensors from other integrations may not be ready before this.
    entry.async_on_unload(async_at_started(hass, async_start_uploads))
    # Covers changed options and added, changed or removed sinks.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: PwsUploaderConfigEntry
) -> bool:
    """Unload a weather station."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: PwsUploaderConfigEntry) -> None:
    """Reload the entry after a change."""
    await hass.config_entries.async_reload(entry.entry_id)


@callback
def _noop() -> None:
    """Do nothing."""
