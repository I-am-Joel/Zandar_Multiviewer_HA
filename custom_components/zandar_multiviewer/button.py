"""Buttons: layouts and display settings, plus Refresh now for each polled item."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ZandarConfigEntry
from .const import (
    CONF_HAS_TEMP,
    CONF_SHOW_ALL_LAYOUTS,
    ITEM_ALARM,
    ITEM_CLOCK,
    ITEM_GPI,
    ITEM_SYNC,
    ITEM_TEMP,
    LAYOUTS,
)
from .coordinator import ZandarCoordinator
from .entity import ZandarEntity

DISPLAY_BUTTONS = [
    ("full_screen_return", "Return from full screen", "FULLSCREEN_RET"),
    ("border_on", "Border on", "BORDER_ON"),
    ("border_off", "Border off", "BORDER_OFF"),
    ("clock_display_on", "Clock display on", "CLOCK_ON"),
    ("clock_display_off", "Clock display off", "CLOCK_OFF"),
    ("test_pattern_on", "Test pattern on", "TEST_PATTERN_ON"),
    ("test_pattern_off", "Test pattern off", "TEST_PATTERN_OFF"),
    ("font_size_1", "Font size 1", "FONT_SIZE 1"),
    ("font_size_2", "Font size 2", "FONT_SIZE 2"),
]

REFRESH_BUTTONS = {
    ITEM_SYNC: "Refresh signal status",
    ITEM_ALARM: "Refresh alarms",
    ITEM_TEMP: "Refresh temperature",
    ITEM_CLOCK: "Refresh unit clock",
    ITEM_GPI: "Refresh GPI",
}


class CommandButton(ZandarEntity, ButtonEntity):
    """Sends one fixed command."""

    def __init__(self, coordinator: ZandarCoordinator, key, name, command) -> None:
        """Create the button."""
        super().__init__(coordinator, key)
        self._attr_name = name
        self._command = command

    async def async_press(self) -> None:
        """Send the command."""
        await self.coordinator.async_send(self._command)


class RefreshButton(ZandarEntity, ButtonEntity):
    """Read one polled item now."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: ZandarCoordinator, item: str) -> None:
        """Create the button."""
        super().__init__(coordinator, f"refresh_{item}")
        self._attr_name = REFRESH_BUTTONS[item]
        self._item = item

    async def async_press(self) -> None:
        """Read the item."""
        await self.coordinator.async_refresh_item(self._item)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZandarConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the buttons."""
    coordinator = entry.runtime_data
    show_all = entry.options.get(CONF_SHOW_ALL_LAYOUTS, False)
    entities: list[ZandarEntity] = []
    for number, (name, highest) in LAYOUTS.items():
        if show_all or highest <= coordinator.input_count:
            entities.append(
                CommandButton(
                    coordinator,
                    f"layout_{number}",
                    f"Layout {number} {name}",
                    f"DISPLAY {number}",
                )
            )
    entities.extend(CommandButton(coordinator, *spec) for spec in DISPLAY_BUTTONS)
    for item in REFRESH_BUTTONS:
        if item != ITEM_TEMP or entry.data.get(CONF_HAS_TEMP):
            entities.append(RefreshButton(coordinator, item))
    async_add_entities(entities)
