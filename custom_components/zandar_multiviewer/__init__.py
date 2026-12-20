"""The Zandar DX MultiViewer integration."""

from __future__ import annotations

import re

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
import voluptuous as vol

from .client import ZandarClient
from .const import (
    DOMAIN,
    MAX_PIPS,
    SERVICE_FREEZE_PIP,
    SERVICE_FULL_SCREEN,
    SERVICE_SET_BACKGROUND,
    SERVICE_SET_CAPTION,
    SERVICE_SET_GPO,
    SERVICE_SET_PIP_LABEL,
    SERVICE_UNFREEZE_PIP,
)
from .coordinator import ZandarCoordinator

type ZandarConfigEntry = ConfigEntry[ZandarCoordinator]

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SENSOR,
    Platform.SWITCH,
]

CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)

_TEXT = re.compile(r"^[A-Za-z0-9+#=\-./ ]{1,16}$")
_COLOUR = re.compile(r"^(?:0x)?([0-9A-Fa-f]{1,2})$")

_PIP = vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_PIPS))
_DEVICE = {vol.Required("device_id"): vol.All(cv.ensure_list, [cv.string])}
_TEXT_FIELD = vol.All(cv.string, vol.Length(min=1, max=16))
_COLOUR_FIELD = vol.All(cv.string, vol.Length(min=1, max=4))


def _text(value: str) -> str:
    """Check label text against what the unit accepts; spaces become '_'."""
    if not _TEXT.match(value):
        raise ServiceValidationError(
            "Text must be 1 to 16 characters: letters, digits, space and + # = - . /"
        )
    return value.replace(" ", "_")


def _colour(value: str, prefix: str = "0x") -> str:
    match = _COLOUR.match(value.strip())
    if not match:
        raise ServiceValidationError(
            "A colour must be a palette value in hex, such as 54 or 0x1B"
        )
    return f"{prefix}{int(match.group(1), 16):02X}"


def _coordinators(hass: HomeAssistant, call: ServiceCall) -> list[ZandarCoordinator]:
    registry = dr.async_get(hass)
    found: list[ZandarCoordinator] = []
    for device_id in call.data["device_id"]:
        device = registry.async_get(device_id)
        if device is None:
            raise ServiceValidationError(f"Unknown device {device_id}")
        entry = (
            hass.config_entries.async_get_entry(device.config_entry_id)
            if device.config_entry_id
            else None
        )
        if (
            entry is not None
            and entry.domain == DOMAIN
            and entry.state is ConfigEntryState.LOADED
        ):
            found.append(entry.runtime_data)
    if not found:
        raise ServiceValidationError("No loaded Zandar DX MultiViewer was targeted")
    return found


def _tail(data: dict, what: str) -> list:
    """Build the optional colour and position arguments, which are positional."""
    fg, bg = data.get("foreground"), data.get("background")
    x, y = data.get("x"), data.get("y")
    if (fg is None) != (bg is None):
        raise ServiceValidationError(f"{what}: give foreground and background together")
    if (x is None) != (y is None):
        raise ServiceValidationError(f"{what}: give x and y together")
    if x is not None and fg is None:
        raise ServiceValidationError(
            f"{what}: the unit takes the position after the colours, so give all four"
        )
    out: list = []
    if fg is not None:
        out += [_colour(fg), _colour(bg)]
    if x is not None:
        out += [x, y]
    return out


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register the actions."""

    async def run(call: ServiceCall, command: str) -> None:
        for coordinator in _coordinators(hass, call):
            await coordinator.async_send(command)

    async def set_pip_label(call: ServiceCall) -> None:
        data = call.data
        parts = ["PIP_TXT_SET", str(data["pip"]), _text(data["text"])]
        parts += [str(v) for v in _tail(data, "Label")]
        await run(call, " ".join(parts))

    async def set_caption(call: ServiceCall) -> None:
        data = call.data
        parts = ["CAPTION_SET", _text(data["text"])]
        parts += [str(v) for v in _tail(data, "Caption")]
        await run(call, " ".join(parts))

    async def set_background(call: ServiceCall) -> None:
        await run(call, f"BG_COLOR {_colour(call.data['colour'], '')}")

    async def freeze(call: ServiceCall) -> None:
        await run(call, f"PIP_FREEZE {call.data['pip']}")

    async def unfreeze(call: ServiceCall) -> None:
        await run(call, f"PIP_UNFREEZE {call.data['pip']}")

    async def full_screen(call: ServiceCall) -> None:
        for coordinator in _coordinators(hass, call):
            if call.data["input"] > coordinator.input_count:
                raise ServiceValidationError(
                    f"Input {call.data['input']} is above this unit's {coordinator.input_count} inputs"
                )
        await run(call, f"FULLSCREEN {call.data['input']}")

    async def set_gpo(call: ServiceCall) -> None:
        await run(call, f"GPO_SET 0x{call.data['value']:04X}")

    def reg(name, handler, fields: dict) -> None:
        hass.services.async_register(
            DOMAIN, name, handler, schema=vol.Schema({**_DEVICE, **fields})
        )

    xy = {
        vol.Optional("foreground"): _COLOUR_FIELD,
        vol.Optional("background"): _COLOUR_FIELD,
        vol.Optional("x"): vol.All(vol.Coerce(int), vol.Range(min=0, max=719)),
        vol.Optional("y"): vol.All(vol.Coerce(int), vol.Range(min=0, max=576)),
    }
    reg(
        SERVICE_SET_PIP_LABEL,
        set_pip_label,
        {vol.Required("pip"): _PIP, vol.Required("text"): _TEXT_FIELD, **xy},
    )
    reg(SERVICE_SET_CAPTION, set_caption, {vol.Required("text"): _TEXT_FIELD, **xy})
    reg(SERVICE_SET_BACKGROUND, set_background, {vol.Required("colour"): _COLOUR_FIELD})
    reg(SERVICE_FREEZE_PIP, freeze, {vol.Required("pip"): _PIP})
    reg(SERVICE_UNFREEZE_PIP, unfreeze, {vol.Required("pip"): _PIP})
    reg(SERVICE_FULL_SCREEN, full_screen, {vol.Required("input"): _PIP})
    reg(
        SERVICE_SET_GPO,
        set_gpo,
        {vol.Required("value"): vol.All(vol.Coerce(int), vol.Range(min=0, max=0xFFFF))},
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ZandarConfigEntry) -> bool:
    """Set up one unit."""
    client = ZandarClient(entry.data[CONF_HOST], entry.data[CONF_PORT])
    coordinator = ZandarCoordinator(hass, entry, client)
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coordinator.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ZandarConfigEntry) -> bool:
    """Unload a unit and free the bridge's single connection."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_stop()
    return unloaded
