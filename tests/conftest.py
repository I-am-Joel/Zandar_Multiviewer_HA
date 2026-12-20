"""Test setup: let Home Assistant load the integration from this repository."""

from collections.abc import AsyncGenerator

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.zandar_multiviewer import (
    client as client_module,
    coordinator as coordinator_module,
)
from custom_components.zandar_multiviewer.const import (
    CONF_HAS_TEMP,
    CONF_INPUT_COUNT,
    DOMAIN,
)

from .sim import SimUnit


@pytest.fixture(autouse=True)
def _enable_custom_integrations(enable_custom_integrations):
    """Allow the custom integration to load."""
    yield


@pytest.fixture(autouse=True)
def _allow_local_sockets(socket_enabled):
    """Point the tests at a simulated unit on localhost."""
    yield


@pytest.fixture(autouse=True)
def _quick_timeouts(monkeypatch):
    """Shorten the waits that only matter on a real unit."""
    monkeypatch.setattr(client_module, "READ_TIMEOUT", 0.3)
    monkeypatch.setattr(client_module, "ACTION_TIMEOUT", 0.5)
    monkeypatch.setattr(coordinator_module, "RETRY_BACKOFF_START", 1)


@pytest.fixture
async def sim() -> AsyncGenerator[SimUnit]:
    """Run a simulated unit."""
    unit = SimUnit()
    await unit.start()
    yield unit
    await unit.stop()


@pytest.fixture
def make_entry(sim):
    """Build a config entry pointing at the simulated unit."""

    def _make(options=None, has_temp=True) -> MockConfigEntry:
        return MockConfigEntry(
            domain=DOMAIN,
            title="Zandar DX MultiViewer",
            unique_id=f"127.0.0.1:{sim.port}",
            data={"host": "127.0.0.1", "port": sim.port, CONF_HAS_TEMP: has_temp},
            options={CONF_INPUT_COUNT: 16, **(options or {})},
        )

    return _make
