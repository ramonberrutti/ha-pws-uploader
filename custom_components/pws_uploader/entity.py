"""Base entity for PWS Uploader."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import UploadCoordinator


class SinkEntity(CoordinatorEntity[UploadCoordinator]):
    """An entity describing the uploads to one sink."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: UploadCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        subentry = coordinator.subentry
        self._attr_translation_key = key
        self._attr_unique_id = f"{subentry.subentry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)},
            name=subentry.title,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        """Stay available when uploads fail, since that is what is reported."""
        return True
