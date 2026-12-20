"""Binary sensors: signal, alarms, temperature alert, GPI and connection."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ZandarConfigEntry
from .const import CONF_HAS_TEMP
from .coordinator import ZandarCoordinator
from .entity import ZandarEntity


def _bit(mask: int | None, index: int) -> bool | None:
    return None if mask is None else bool((mask >> index) & 1)


class _MaskSensor(ZandarEntity, BinarySensorEntity):
    """One bit of a polled mask."""

    def __init__(self, coordinator, key, name, attribute, index) -> None:
        """Create the sensor."""
        super().__init__(coordinator, key)
        self._attr_name = name
        self._attribute = attribute
        self._index = index

    @property
    def is_on(self) -> bool | None:
        """Return the bit, or None when that item is not being read."""
        return _bit(getattr(self.coordinator.data, self._attribute), self._index)


class SignalSensor(_MaskSensor):
    """A signal is present on a PiP."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator, pip: int) -> None:
        """Create the sensor."""
        super().__init__(
            coordinator, f"signal_{pip}", f"PiP {pip} signal", "sync_mask", pip - 1
        )


class SyncLossSensor(_MaskSensor):
    """The unit's sync-loss alarm is raised for a PiP."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator, pip: int) -> None:
        """Create the sensor."""
        super().__init__(
            coordinator,
            f"sync_loss_{pip}",
            f"PiP {pip} sync loss alarm",
            "sync_loss_mask",
            pip - 1,
        )


class GpiLine(_MaskSensor):
    """One GPI line."""

    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator, line: int) -> None:
        """Create the sensor."""
        super().__init__(coordinator, f"gpi_{line}", f"GPI {line}", "gpi", line - 1)


class TemperatureHigh(ZandarEntity, BinarySensorEntity):
    """The temperature has stayed at or above the chosen threshold."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_name = "Temperature high"

    def __init__(self, coordinator: ZandarCoordinator) -> None:
        """Create the sensor."""
        super().__init__(coordinator, "temp_high")

    @property
    def is_on(self) -> bool | None:
        """Return None until a threshold is set and a reading exists."""
        return self.coordinator.data.temp_high


class Connected(ZandarEntity, BinarySensorEntity):
    """The unit is answering."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_name = "Connected"
    _always_available = True

    def __init__(self, coordinator: ZandarCoordinator) -> None:
        """Create the sensor."""
        super().__init__(coordinator, "connected")

    @property
    def is_on(self) -> bool:
        """Return True while the unit is answering."""
        return self.coordinator.data.available


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZandarConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the binary sensors."""
    coordinator = entry.runtime_data
    entities: list[ZandarEntity] = [Connected(coordinator)]
    for pip in range(1, coordinator.input_count + 1):
        entities.append(SignalSensor(coordinator, pip))
        entities.append(SyncLossSensor(coordinator, pip))
    entities.extend(GpiLine(coordinator, line) for line in range(1, 17))
    if entry.data.get(CONF_HAS_TEMP):
        entities.append(TemperatureHigh(coordinator))
    async_add_entities(entities)
