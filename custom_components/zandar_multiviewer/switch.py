"""Switches for the integration's own settings."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import ZandarConfigEntry
from .coordinator import ZandarCoordinator
from .entity import ZandarEntity


class ClockSync(ZandarEntity, SwitchEntity, RestoreEntity):
    """Keep the unit's clock right: every 24 hours and after a dropped connection."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_name = "Clock sync"
    _always_available = True

    def __init__(self, coordinator: ZandarCoordinator) -> None:
        """Create the switch."""
        super().__init__(coordinator, "clock_sync")

    async def async_added_to_hass(self) -> None:
        """Restore the last setting."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self.coordinator.set_clock_sync(last.state == "on")

    @property
    def is_on(self) -> bool:
        """Return True while syncing is on."""
        return self.coordinator.clock_sync_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn syncing on (it syncs straight away)."""
        self.coordinator.set_clock_sync(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn syncing off."""
        self.coordinator.set_clock_sync(False)
        self.async_write_ha_state()


class ConnectionPaused(ZandarEntity, SwitchEntity):
    """Let go of the bridge so something else (a probe, say) can use it."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_name = "Connection paused"
    _always_available = True

    def __init__(self, coordinator: ZandarCoordinator) -> None:
        """Create the switch."""
        super().__init__(coordinator, "connection_paused")

    @property
    def is_on(self) -> bool:
        """Return True while paused."""
        return self.coordinator.data.paused

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Close the connection and stop polling."""
        await self.coordinator.async_set_paused(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Reconnect and resume polling."""
        await self.coordinator.async_set_paused(False)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZandarConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the switches."""
    coordinator = entry.runtime_data
    async_add_entities([ClockSync(coordinator), ConnectionPaused(coordinator)])
