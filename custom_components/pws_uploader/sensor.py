"""Sensors for PWS Uploader."""

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import PwsUploaderConfigEntry, UploadCoordinator
from .entity import SinkEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PwsUploaderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors of each sink."""
    for subentry_id, coordinator in entry.runtime_data.items():
        async_add_entities(
            [LastUploadSensor(coordinator)], config_subentry_id=subentry_id
        )


class LastUploadSensor(SinkEntity, SensorEntity):
    """Time of the last successful upload."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: UploadCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "last_upload")

    @property
    def native_value(self) -> datetime | None:
        """Return the time of the last successful upload."""
        return self.coordinator.data
