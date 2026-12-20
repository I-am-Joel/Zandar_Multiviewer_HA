"""Sensors: temperature, unit clock, GPI value and diagnostics."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ZandarConfigEntry
from .const import CONF_HAS_TEMP
from .coordinator import ZandarCoordinator
from .entity import ZandarEntity


class Temperature(ZandarEntity, SensorEntity):
    """The unit's internal temperature."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_name = "Temperature"

    def __init__(self, coordinator: ZandarCoordinator) -> None:
        """Create the sensor."""
        super().__init__(coordinator, "temperature")

    @property
    def native_value(self) -> int | None:
        """Return whole degrees."""
        return self.coordinator.data.temperature


class UnitClock(ZandarEntity, SensorEntity):
    """The unit's own clock, read as Home Assistant local time."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_name = "Unit clock"

    def __init__(self, coordinator: ZandarCoordinator) -> None:
        """Create the sensor."""
        super().__init__(coordinator, "clock")

    @property
    def native_value(self) -> datetime | None:
        """Return the time as it was when last read."""
        return self.coordinator.data.clock_time


class GpiValue(ZandarEntity, SensorEntity):
    """All 16 GPI lines as hex."""

    _attr_name = "GPI value"

    def __init__(self, coordinator: ZandarCoordinator) -> None:
        """Create the sensor."""
        super().__init__(coordinator, "gpi_value")

    @property
    def native_value(self) -> str | None:
        """Return four hex digits."""
        gpi = self.coordinator.data.gpi
        return None if gpi is None else f"{gpi:04x}"


class ClockSyncResult(ZandarEntity, SensorEntity):
    """What the last clock sync did."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_name = "Last clock sync"
    _always_available = True

    def __init__(self, coordinator: ZandarCoordinator) -> None:
        """Create the sensor."""
        super().__init__(coordinator, "clock_sync_result")

    @property
    def native_value(self) -> str | None:
        """Return the outcome."""
        return self.coordinator.data.clock_sync_result

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        """Return when the sync ran."""
        when = self.coordinator.data.clock_sync_time
        return {"time": when.isoformat() if when else None}


class LastReply(ZandarEntity, SensorEntity):
    """When the unit last answered."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_name = "Last reply"
    _always_available = True

    def __init__(self, coordinator: ZandarCoordinator) -> None:
        """Create the sensor."""
        super().__init__(coordinator, "last_reply")

    @property
    def native_value(self) -> datetime | None:
        """Return the time of the last answer."""
        return self.coordinator.data.last_reply


class Outages(ZandarEntity, SensorEntity):
    """How many times the unit stopped answering since Home Assistant started."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_name = "Outages"
    _always_available = True

    def __init__(self, coordinator: ZandarCoordinator) -> None:
        """Create the sensor."""
        super().__init__(coordinator, "outages")

    @property
    def native_value(self) -> int:
        """Return the count."""
        return self.coordinator.data.outages


class AlarmRaw(ZandarEntity, SensorEntity):
    """The unit's READ_ALARM reply as received, for fields not decoded here."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_name = "Alarm raw text"

    def __init__(self, coordinator: ZandarCoordinator) -> None:
        """Create the sensor."""
        super().__init__(coordinator, "alarm_raw")

    @property
    def native_value(self) -> str | None:
        """Return the reply, cut to Home Assistant's 255 character limit."""
        raw = self.coordinator.data.alarm_raw
        return None if raw is None else raw.replace("\n", " ")[:255]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZandarConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    coordinator = entry.runtime_data
    entities: list[ZandarEntity] = [
        UnitClock(coordinator),
        GpiValue(coordinator),
        ClockSyncResult(coordinator),
        LastReply(coordinator),
        Outages(coordinator),
        AlarmRaw(coordinator),
    ]
    if entry.data.get(CONF_HAS_TEMP):
        entities.append(Temperature(coordinator))
    async_add_entities(entities)
