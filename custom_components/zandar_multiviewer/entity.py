"""Base entity for the Zandar DX MultiViewer."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import ZandarCoordinator


class ZandarEntity(CoordinatorEntity[ZandarCoordinator]):
    """An entity that belongs to one unit."""

    _attr_has_entity_name = True
    _always_available = False

    def __init__(self, coordinator: ZandarCoordinator, key: str) -> None:
        """Set the unique id and device."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Zandar Technologies",
            model="DX Series MultiViewer",
        )

    @property
    def available(self) -> bool:
        """Return True while the unit is answering."""
        return self._always_available or self.coordinator.data.available
