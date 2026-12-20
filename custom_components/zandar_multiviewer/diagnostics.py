"""Diagnostics for the Zandar DX MultiViewer."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from . import ZandarConfigEntry

TO_REDACT = {CONF_HOST, "unique_id"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ZandarConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a unit."""
    coordinator = entry.runtime_data
    data = asdict(coordinator.data)
    for key in ("last_reply", "clock_time", "clock_sync_time"):
        data[key] = str(data[key]) if data[key] else None
    return {
        "entry": async_redact_data(
            {"data": dict(entry.data), "options": dict(entry.options)}, TO_REDACT
        ),
        "state": data,
        "clock_sync_enabled": coordinator.clock_sync_enabled,
        "connected": coordinator.client.connected,
    }
