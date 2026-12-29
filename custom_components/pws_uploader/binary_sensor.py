"""Binary sensors for PWS Uploader."""

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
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
    """Set up the binary sensors of each sink."""
    for subentry_id, coordinator in entry.runtime_data.items():
        async_add_entities(
            [UploadProblemBinarySensor(coordinator)], config_subentry_id=subentry_id
        )


class UploadProblemBinarySensor(SinkEntity, BinarySensorEntity):
    """Whether the last upload failed."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: UploadCoordinator) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, "upload_problem")

    @property
    def is_on(self) -> bool | None:
        """Return True if the last upload failed, None before the first one."""
        if not self.coordinator.last_update_success:
            return True
        return None if self.coordinator.data is None else False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the reason of the failure."""
        failed = not self.coordinator.last_update_success
        return {"error": str(self.coordinator.last_exception) if failed else None}
