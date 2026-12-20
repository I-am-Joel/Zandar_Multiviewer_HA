"""Tests for the entities, polling, services and recovery."""

import asyncio
from collections.abc import Callable

from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)

from custom_components.zandar_multiviewer.const import (
    CONF_INPUT_COUNT,
    CONF_SHOW_ALL_LAYOUTS,
    CONF_TEMP_HOLD,
    CONF_TEMP_THRESHOLD,
    DOMAIN,
)


async def until(check: Callable[[], bool], seconds: float = 8.0) -> None:
    """Wait for a condition, failing the test if it never holds."""
    for _ in range(int(seconds / 0.05)):
        if check():
            return
        await asyncio.sleep(0.05)
    pytest.fail("condition not reached")


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add and load an entry."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def eid(hass: HomeAssistant, entry: MockConfigEntry, platform: str, key: str) -> str:
    """Find an entity id from its unique id key."""
    found = er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{entry.entry_id}_{key}"
    )
    assert found, f"no {platform} entity {key}"
    return found


def state(hass, entry, platform, key) -> str:
    """Return an entity's state string."""
    return hass.states.get(eid(hass, entry, platform, key)).state


@pytest.fixture
async def loaded(hass, make_entry):
    """Load an entry with the default options."""
    entry = make_entry()
    await setup(hass, entry)
    await until(lambda: state(hass, entry, "binary_sensor", "connected") == "on")
    await until(lambda: state(hass, entry, "sensor", "temperature") == "39")
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_read_back_entities(hass, loaded, sim) -> None:
    """Signal, alarm, temperature and clock come from the unit."""
    await until(lambda: state(hass, loaded, "binary_sensor", "signal_8") == "on")
    assert state(hass, loaded, "binary_sensor", "signal_7") == "off"
    assert state(hass, loaded, "binary_sensor", "signal_1") == "off"
    await until(lambda: state(hass, loaded, "binary_sensor", "sync_loss_8") == "off")
    assert state(hass, loaded, "binary_sensor", "sync_loss_8") == "off"
    assert state(hass, loaded, "binary_sensor", "sync_loss_16") == "on"
    assert state(hass, loaded, "sensor", "temperature") == "39"
    assert state(hass, loaded, "sensor", "alarm_raw").startswith("|FF7F|")
    await until(
        lambda: state(hass, loaded, "sensor", "clock") not in ("unknown", "unavailable")
    )


async def test_disabled_item_is_unknown_but_refreshable(hass, loaded, sim) -> None:
    """GPI polling is off by default: unknown, until Refresh now is pressed."""
    assert state(hass, loaded, "sensor", "gpi_value") == "unknown"
    assert not any(c == "GPI_READ" for c in sim.commands)
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": eid(hass, loaded, "button", "refresh_gpi")},
        blocking=True,
    )
    assert state(hass, loaded, "sensor", "gpi_value") == "ffff"


async def test_buttons_send_commands(hass, loaded, sim) -> None:
    """Buttons send exactly their command."""
    for key, command in (
        ("layout_4", "DISPLAY 4"),
        ("border_off", "BORDER_OFF"),
        ("font_size_2", "FONT_SIZE 2"),
        ("full_screen_return", "FULLSCREEN_RET"),
        ("test_pattern_on", "TEST_PATTERN_ON"),
    ):
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": eid(hass, loaded, "button", key)},
            blocking=True,
        )
        assert sim.commands[-1] == command


async def test_all_layouts_for_16_inputs(hass, loaded) -> None:
    """A 16 input unit is offered all eight layouts."""
    for number in range(1, 9):
        eid(hass, loaded, "button", f"layout_{number}")


async def test_layouts_follow_input_count(hass, make_entry) -> None:
    """An 8 input unit does not get layouts that need more inputs."""
    entry = make_entry({CONF_INPUT_COUNT: 8})
    await setup(hass, entry)
    registry = er.async_get(hass)
    ids = {
        key
        for key in (
            "layout_1",
            "layout_2",
            "layout_3",
            "layout_4",
            "layout_5",
            "layout_6",
            "layout_7",
            "layout_8",
        )
        if registry.async_get_entity_id("button", DOMAIN, f"{entry.entry_id}_{key}")
    }
    assert ids == {"layout_4", "layout_6", "layout_7"}
    assert registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_signal_8"
    )
    assert not registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_signal_9"
    )
    await hass.config_entries.async_unload(entry.entry_id)


async def test_show_all_layouts(hass, make_entry) -> None:
    """The option shows every layout whatever the input count."""
    entry = make_entry({CONF_INPUT_COUNT: 4, CONF_SHOW_ALL_LAYOUTS: True})
    await setup(hass, entry)
    for number in range(1, 9):
        eid(hass, entry, "button", f"layout_{number}")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_no_temperature_entities_without_temp(hass, make_entry, sim) -> None:
    """If READ_TEMP did not work at setup there are no temperature entities."""
    entry = make_entry(has_temp=False)
    await setup(hass, entry)
    registry = er.async_get(hass)
    for platform, key in (
        ("sensor", "temperature"),
        ("binary_sensor", "temp_high"),
        ("button", "refresh_temp"),
    ):
        assert not registry.async_get_entity_id(
            platform, DOMAIN, f"{entry.entry_id}_{key}"
        )
    await until(lambda: len(sim.commands) > 2)
    assert "READ_TEMP" not in sim.commands
    await hass.config_entries.async_unload(entry.entry_id)


def device_id(hass, entry) -> str:
    """Return the unit's device id."""
    return (
        dr.async_get(hass)
        .async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
        .id
    )


async def test_actions(hass, loaded, sim) -> None:
    """Actions send the right commands."""
    dev = device_id(hass, loaded)

    async def call(service, **data):
        await hass.services.async_call(
            DOMAIN, service, {"device_id": [dev], **data}, blocking=True
        )

    await call("set_pip_label", pip=3, text="Camera 1")
    assert sim.commands[-1] == "PIP_TXT_SET 3 Camera_1"
    await call(
        "set_pip_label", pip=3, text="A", foreground="0f", background="0x00", x=10, y=20
    )
    assert sim.commands[-1] == "PIP_TXT_SET 3 A 0x0F 0x00 10 20"
    await call("set_caption", text="ZANDAR DX")
    assert sim.commands[-1] == "CAPTION_SET ZANDAR_DX"
    await call("set_background_colour", colour="54")
    assert sim.commands[-1] == "BG_COLOR 54"
    await call("freeze_pip", pip=5)
    assert sim.commands[-1] == "PIP_FREEZE 5"
    await call("unfreeze_pip", pip=5)
    assert sim.commands[-1] == "PIP_UNFREEZE 5"
    await call("full_screen", input=9)
    assert sim.commands[-1] == "FULLSCREEN 9"
    await call("set_gpo", value=0xA5)
    assert sim.commands[-1] == "GPO_SET 0x00A5"


async def test_action_validation(hass, loaded, sim) -> None:
    """Bad input is refused before anything is sent."""
    dev = device_id(hass, loaded)
    sent = len(sim.commands)
    for service, data in (
        ("set_pip_label", {"pip": 1, "text": "bad;text"}),
        ("set_pip_label", {"pip": 1, "text": "x", "foreground": "0f"}),
        ("set_pip_label", {"pip": 1, "text": "x", "x": 1, "y": 2}),
        (
            "set_pip_label",
            {"pip": 1, "text": "x", "foreground": "zz", "background": "00"},
        ),
        ("set_background_colour", {"colour": "red"}),
    ):
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN, service, {"device_id": [dev], **data}, blocking=True
            )
    assert [c for c in sim.commands[sent:] if not c.startswith("READ_")] == []


async def test_full_screen_beyond_inputs(hass, make_entry, sim) -> None:
    """A full screen request above the unit's input count is refused."""
    entry = make_entry({CONF_INPUT_COUNT: 4})
    await setup(hass, entry)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "full_screen",
            {"device_id": [device_id(hass, entry)], "input": 5},
            blocking=True,
        )
    await hass.config_entries.async_unload(entry.entry_id)


async def test_refused_action_is_an_error(hass, loaded, sim) -> None:
    """A rejected command raises a Home Assistant error."""
    with pytest.raises(HomeAssistantError):
        # FONT_SIZE with a bad value is rejected by the unit (FS).
        await loaded.runtime_data.async_send("FONT_SIZE 9")


async def test_temperature_high(hass, make_entry, sim) -> None:
    """The alert needs a threshold, holds for the hold time and clears below it."""
    entry = make_entry({CONF_TEMP_THRESHOLD: 45, CONF_TEMP_HOLD: 0})
    sim.temp = 40
    await setup(hass, entry)
    await until(lambda: state(hass, entry, "sensor", "temperature") == "40")
    assert state(hass, entry, "binary_sensor", "temp_high") == "off"
    coordinator = entry.runtime_data
    sim.temp = 46
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": eid(hass, entry, "button", "refresh_temp")},
        blocking=True,
    )
    assert state(hass, entry, "binary_sensor", "temp_high") == "on"
    sim.temp = 44  # below the threshold but inside the hysteresis band
    await coordinator.async_refresh_item("temp")
    assert state(hass, entry, "binary_sensor", "temp_high") == "on"
    sim.temp = 43
    await coordinator.async_refresh_item("temp")
    assert state(hass, entry, "binary_sensor", "temp_high") == "off"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_temperature_high_unknown_without_threshold(hass, loaded) -> None:
    """With no threshold the alert has no state."""
    assert state(hass, loaded, "binary_sensor", "temp_high") == "unknown"


async def test_temperature_high_hold_time(hass, make_entry, sim) -> None:
    """A brief excursion shorter than the hold time does not alert."""
    entry = make_entry({CONF_TEMP_THRESHOLD: 45, CONF_TEMP_HOLD: 3600})
    sim.temp = 50
    await setup(hass, entry)
    await until(lambda: state(hass, entry, "sensor", "temperature") == "50")
    assert state(hass, entry, "binary_sensor", "temp_high") == "off"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_clock_sync_sets_a_wrong_clock(hass, loaded, sim) -> None:
    """Turning clock sync on corrects a clock that is an hour out."""
    from datetime import timedelta

    sim.clock_offset = timedelta(hours=1)
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": eid(hass, loaded, "switch", "clock_sync")},
        blocking=True,
    )
    await until(lambda: state(hass, loaded, "sensor", "clock_sync_result") == "Set")
    assert any(c.startswith("SET_CLOCK") for c in sim.commands)
    assert abs(sim.clock_offset.total_seconds()) < 60


async def test_clock_sync_leaves_a_right_clock(hass, loaded, sim) -> None:
    """A clock within a minute is left alone, as SET_CLOCK has no seconds."""
    from datetime import timedelta

    sim.clock_offset = timedelta(seconds=30)
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": eid(hass, loaded, "switch", "clock_sync")},
        blocking=True,
    )
    await until(
        lambda: state(hass, loaded, "sensor", "clock_sync_result") == "Already correct"
    )
    assert not any(c.startswith("SET_CLOCK") for c in sim.commands)


async def test_outage_and_recovery(hass, loaded, sim) -> None:
    """A silent unit goes unavailable, then recovers by itself and re-syncs the clock."""
    from datetime import timedelta

    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": eid(hass, loaded, "switch", "clock_sync")},
        blocking=True,
    )
    await until(
        lambda: state(hass, loaded, "sensor", "clock_sync_result") == "Already correct"
    )
    sim.silent = True
    await until(lambda: state(hass, loaded, "binary_sensor", "connected") == "off", 20)
    assert state(hass, loaded, "sensor", "temperature") == "unavailable"
    assert state(hass, loaded, "sensor", "outages") == "1"
    sim.silent = False
    sim.clock_offset = timedelta(hours=2)
    await until(lambda: state(hass, loaded, "binary_sensor", "connected") == "on", 30)
    await until(lambda: state(hass, loaded, "sensor", "temperature") == "39")
    await until(lambda: state(hass, loaded, "sensor", "clock_sync_result") == "Set")
    assert state(hass, loaded, "sensor", "outages") == "1"


async def test_pause_frees_the_bridge(hass, loaded, sim) -> None:
    """Pausing closes the connection and stops polling; resuming picks up again."""
    pause = eid(hass, loaded, "switch", "connection_paused")
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": pause}, blocking=True
    )
    await until(lambda: not loaded.runtime_data.client.connected)
    assert state(hass, loaded, "sensor", "temperature") == "unavailable"
    assert hass.states.get(pause).state == "on"
    count = len(sim.commands)
    await asyncio.sleep(1.5)
    assert len(sim.commands) == count
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": pause}, blocking=True
    )
    await until(lambda: state(hass, loaded, "sensor", "temperature") == "39")


async def test_diagnostics(hass, hass_client, loaded) -> None:
    """Diagnostics hide the address and include the state."""
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded)
    assert result["entry"]["data"]["host"] == REDACTED
    assert result["state"]["temperature"] == 39
    assert result["connected"] is True
