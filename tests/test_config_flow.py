"""Tests for the config flow and the options flow."""

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.zandar_multiviewer.config_flow import (
    hhmmss,
    to_duration,
    to_seconds,
)
from custom_components.zandar_multiviewer.const import (
    CONF_HAS_TEMP,
    CONF_INPUT_COUNT,
    CONF_SHOW_ALL_LAYOUTS,
    CONF_TEMP_HOLD,
    CONF_TEMP_THRESHOLD,
    DOMAIN,
)

from .test_integration import setup, until


async def _start(hass):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


async def test_user_flow(hass, sim) -> None:
    """A reachable unit with a working temperature sensor is set up."""
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"host": "127.0.0.1", "port": sim.port, "input_count": "8"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        "host": "127.0.0.1",
        "port": sim.port,
        CONF_HAS_TEMP: True,
    }
    assert result["options"] == {CONF_INPUT_COUNT: 8}
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_user_flow_without_temperature(hass, sim) -> None:
    """If READ_TEMP is refused the entry records that."""
    sim.temp = None
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"host": "127.0.0.1", "port": sim.port, "input_count": "16"},
    )
    assert result["data"][CONF_HAS_TEMP] is False
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_user_flow_cannot_connect(hass) -> None:
    """Nothing listening gives a clear error and the form again."""
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "127.0.0.1", "port": 1, "input_count": "16"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_no_answer(hass, sim) -> None:
    """A bridge that answers with nonsense is not accepted."""
    sim.garbage = True
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"host": "127.0.0.1", "port": sim.port, "input_count": "16"},
    )
    assert result["errors"] == {"base": "no_answer"}


async def test_user_flow_silent_unit(hass, sim) -> None:
    """A bridge with a silent unit is reported as cannot connect."""
    sim.silent = True
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"host": "127.0.0.1", "port": sim.port, "input_count": "16"},
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_duplicate_is_refused(hass, sim, make_entry) -> None:
    """The same bridge and port cannot be added twice."""
    entry = make_entry()
    entry.add_to_hass(hass)
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"host": "127.0.0.1", "port": sim.port, "input_count": "16"},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure(hass, sim, make_entry) -> None:
    """The address can be changed."""
    entry = make_entry()
    await setup(hass, entry)
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "localhost", "port": sim.port}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["host"] == "localhost"
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(entry.entry_id)


def test_duration_helpers() -> None:
    """Durations convert both ways."""
    assert to_seconds({"hours": 1, "minutes": 2, "seconds": 3}) == 3723
    assert to_duration(3723) == {"hours": 1, "minutes": 2, "seconds": 3}
    assert hhmmss(3723) == "01:02:03"
    assert hhmmss(86400) == "24:00:00"


async def _menu(hass, flow_id, choice):
    return await hass.config_entries.options.async_configure(
        flow_id, {"next_step_id": choice}
    )


async def test_options_flow_stays_open_and_saves_as_you_go(hass, make_entry) -> None:
    """Every screen can go back, and each change is saved straight away."""
    entry = make_entry()
    await setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert set(result["menu_options"]) == {
        "polling",
        "temperature",
        "inputs",
        "about",
        "finish",
    }
    flow_id = result["flow_id"]

    # Polling menu, then back out of an item without saving.
    result = await _menu(hass, flow_id, "polling")
    assert "back_to_init" in result["menu_options"]
    result = await _menu(hass, flow_id, "poll_sync")
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        flow_id,
        {"interval": {"hours": 0, "minutes": 0, "seconds": 9}, "back": True},
    )
    assert result["step_id"] == "polling"
    assert "interval_sync" not in entry.options

    # Change the sync interval: saved immediately, menu shows the result.
    result = await _menu(hass, flow_id, "poll_sync")
    result = await hass.config_entries.options.async_configure(
        flow_id, {"interval": {"hours": 0, "minutes": 0, "seconds": 9}}
    )
    assert result["step_id"] == "polling"
    assert (
        result["description_placeholders"]["result"] == "Signal status: every 00:00:09."
    )
    assert entry.options["interval_sync"] == 9
    assert entry.runtime_data.interval("sync") == 9

    # Out of range is refused.
    result = await _menu(hass, flow_id, "poll_alarm")
    result = await hass.config_entries.options.async_configure(
        flow_id, {"interval": {"hours": 0, "minutes": 0, "seconds": 0}}
    )
    assert result["errors"] == {"interval": "interval_range"}
    result = await hass.config_entries.options.async_configure(
        flow_id, {"interval": {"hours": 0, "minutes": 0, "seconds": 1}, "disable": True}
    )
    assert entry.options["interval_alarm"] == 0
    assert result["description_placeholders"]["result"] == "Alarms: polling disabled."

    # Enable GPI, then back to the top menu.
    result = await _menu(hass, flow_id, "poll_gpi")
    await hass.config_entries.options.async_configure(
        flow_id,
        {"interval": {"hours": 0, "minutes": 5, "seconds": 0}, "disable": False},
    )
    assert entry.options["interval_gpi"] == 300
    result = await _menu(hass, flow_id, "back_to_init")
    assert result["step_id"] == "init"

    # Temperature alert.
    result = await _menu(hass, flow_id, "temperature")
    result = await hass.config_entries.options.async_configure(
        flow_id,
        {"threshold": 55, "hold": {"hours": 0, "minutes": 2, "seconds": 0}},
    )
    assert result["step_id"] == "init"
    assert entry.options[CONF_TEMP_THRESHOLD] == 55
    assert entry.options[CONF_TEMP_HOLD] == 120
    result = await _menu(hass, flow_id, "temperature")
    result = await hass.config_entries.options.async_configure(
        flow_id, {"hold": {"hours": 0, "minutes": 2, "seconds": 0}, "remove": True}
    )
    assert CONF_TEMP_THRESHOLD not in entry.options

    # About and back.
    result = await _menu(hass, flow_id, "about")
    assert result["step_id"] == "about"
    result = await hass.config_entries.options.async_configure(flow_id, {})
    assert result["step_id"] == "init"

    # Inputs: back leaves things alone.
    result = await _menu(hass, flow_id, "inputs")
    result = await hass.config_entries.options.async_configure(
        flow_id,
        {CONF_INPUT_COUNT: "4", CONF_SHOW_ALL_LAYOUTS: False, "back": True},
    )
    assert entry.options[CONF_INPUT_COUNT] == 16

    # Finish keeps everything.
    result = await _menu(hass, flow_id, "finish")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["interval_sync"] == 9
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_input_count_change_reloads_once_on_close(hass, make_entry) -> None:
    """Changing the input count reloads the entry when the dialogue closes."""
    entry = make_entry()
    await setup(hass, entry)
    registry = er.async_get(hass)
    assert registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_signal_16"
    )
    result = await hass.config_entries.options.async_init(entry.entry_id)
    flow_id = result["flow_id"]
    result = await _menu(hass, flow_id, "inputs")
    result = await hass.config_entries.options.async_configure(
        flow_id, {CONF_INPUT_COUNT: "4", CONF_SHOW_ALL_LAYOUTS: False}
    )
    assert "when this dialogue closes" in result["description_placeholders"]["result"]
    # Not reloaded yet: the entities still exist.
    assert registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_signal_16"
    )
    await _menu(hass, flow_id, "finish")
    await hass.async_block_till_done()
    await until(
        lambda: (
            entry.runtime_data.input_count == 4
            and hass.states.get(
                registry.async_get_entity_id(
                    "binary_sensor", DOMAIN, f"{entry.entry_id}_signal_16"
                )
            ).state
            == "unavailable"
        )
    )
    assert entry.options[CONF_INPUT_COUNT] == 4
    await hass.config_entries.async_unload(entry.entry_id)


async def test_stale_attempt_does_not_block_a_new_one(hass, sim) -> None:
    """A failed or abandoned attempt leaves nothing behind that blocks the next."""
    sim.silent = True
    first = await _start(hass)
    first = await hass.config_entries.flow.async_configure(
        first["flow_id"],
        {"host": "127.0.0.1", "port": sim.port, "input_count": "16"},
    )
    assert first["errors"] == {"base": "cannot_connect"}
    # The first flow is still open on the form, as after a browser refresh.
    sim.silent = False
    second = await _start(hass)
    second = await hass.config_entries.flow.async_configure(
        second["flow_id"],
        {"host": "127.0.0.1", "port": sim.port, "input_count": "16"},
    )
    assert second["type"] is FlowResultType.CREATE_ENTRY
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_unique_id_not_held_during_the_connection_test(hass, sim) -> None:
    """No ID is reserved until the unit has answered."""
    result = await _start(hass)
    sim.garbage = True
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"host": "127.0.0.1", "port": sim.port, "input_count": "16"},
    )
    assert result["errors"] == {"base": "no_answer"}
    flow = hass.config_entries.flow._progress[result["flow_id"]]
    assert flow.unique_id is None


async def test_about_shows_the_real_version(hass, make_entry) -> None:
    """The About screen reports the manifest version."""
    entry = make_entry()
    await setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await _menu(hass, result["flow_id"], "about")
    assert result["description_placeholders"]["version"] == "0.1.1"
    await hass.config_entries.async_unload(entry.entry_id)
