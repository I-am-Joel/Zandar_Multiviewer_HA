"""Config flow and options flow for the Zandar DX MultiViewer."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.loader import async_get_integration
from homeassistant.helpers.selector import (
    BooleanSelector,
    DurationSelector,
    DurationSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
import voluptuous as vol

from .client import ZandarClient, ZandarError, parse_hex, parse_int
from .const import (
    CONF_HAS_TEMP,
    CONF_INPUT_COUNT,
    CONF_SHOW_ALL_LAYOUTS,
    CONF_TEMP_HOLD,
    CONF_TEMP_THRESHOLD,
    DEFAULT_INPUT_COUNT,
    DEFAULT_INTERVALS,
    DEFAULT_PORT,
    DEFAULT_TEMP_HOLD,
    DOMAIN,
    INPUT_COUNTS,
    ITEM_ALARM,
    ITEM_CLOCK,
    ITEM_GPI,
    ITEM_SYNC,
    ITEM_TEMP,
    MAX_INTERVAL,
    MIN_INTERVAL,
    NAME,
)
from .coordinator import interval_option

_INPUT_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=[str(n) for n in INPUT_COUNTS], mode=SelectSelectorMode.DROPDOWN
    )
)
_DURATION = DurationSelector(DurationSelectorConfig(enable_day=False))
_BACK = vol.Optional("back", default=False)

ITEM_STEPS = {
    "poll_sync": ITEM_SYNC,
    "poll_alarm": ITEM_ALARM,
    "poll_temp": ITEM_TEMP,
    "poll_clock": ITEM_CLOCK,
    "poll_gpi": ITEM_GPI,
}


def to_seconds(value: dict[str, Any]) -> int:
    """Turn a duration selector value into whole seconds."""
    return (
        int(value.get("hours", 0)) * 3600
        + int(value.get("minutes", 0)) * 60
        + int(value.get("seconds", 0))
    )


def to_duration(seconds: int) -> dict[str, int]:
    """Turn seconds into a duration selector value."""
    return {
        "hours": seconds // 3600,
        "minutes": seconds % 3600 // 60,
        "seconds": seconds % 60,
    }


def hhmmss(seconds: int) -> str:
    """Format seconds as HH:MM:SS."""
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


async def _test_unit(host: str, port: int) -> tuple[bool, bool]:
    """Return (answers, has_temperature) for the unit at host:port."""
    client = ZandarClient(host, port)
    try:
        reply = await client.async_command("READ_SYNC_STATUS")
        if parse_hex(reply) is None:
            return False, False
        try:
            temp = await client.async_command("READ_TEMP")
        except ZandarError:
            return True, False
        return True, parse_int(temp) is not None
    finally:
        await client.async_close()


class ZandarConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a unit by its bridge address."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> ZandarOptionsFlow:
        """Return the options flow."""
        return ZandarOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the bridge address and the number of inputs."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = int(user_input[CONF_PORT])
            try:
                answers, has_temp = await _test_unit(host, port)
            except ZandarError:
                errors["base"] = "cannot_connect"
            else:
                if not answers:
                    errors["base"] = "no_answer"
                else:
                    # Reserve the ID only now, so an interrupted attempt never
                    # holds it, and a stale one cannot block this one.
                    await self.async_set_unique_id(
                        f"{host}:{port}", raise_on_progress=False
                    )
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=NAME,
                        data={
                            CONF_HOST: host,
                            CONF_PORT: port,
                            CONF_HAS_TEMP: has_temp,
                        },
                        options={CONF_INPUT_COUNT: int(user_input[CONF_INPUT_COUNT])},
                    )
        defaults = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
                vol.Required(
                    CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
                vol.Required(
                    CONF_INPUT_COUNT,
                    default=str(defaults.get(CONF_INPUT_COUNT, DEFAULT_INPUT_COUNT)),
                ): _INPUT_SELECTOR,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the bridge address."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = int(user_input[CONF_PORT])
            if any(
                other.entry_id != entry.entry_id and other.unique_id == f"{host}:{port}"
                for other in self._async_current_entries()
            ):
                return self.async_abort(reason="already_configured")
            try:
                answers, has_temp = await _test_unit(host, port)
            except ZandarError:
                errors["base"] = "cannot_connect"
            else:
                if not answers:
                    errors["base"] = "no_answer"
                else:
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=f"{host}:{port}",
                        data_updates={
                            CONF_HOST: host,
                            CONF_PORT: port,
                            CONF_HAS_TEMP: has_temp,
                        },
                    )
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str,
                vol.Required(CONF_PORT, default=entry.data[CONF_PORT]): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
            }
        )
        return self.async_show_form(
            step_id="reconfigure", data_schema=schema, errors=errors
        )


class ZandarOptionsFlow(OptionsFlow):
    """Settings that stay open: every change is saved as you go."""

    def __init__(self) -> None:
        """Start with nothing waiting to be reloaded."""
        self._reload = False
        self._result = ""

    @callback
    def async_remove(self) -> None:
        """Reload once, when the dialogue closes, if the entities must change."""
        if self._reload:
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)

    def _save(self, **changes: Any) -> None:
        options = {**self.config_entry.options, **changes}
        for key in [k for k, v in options.items() if v is None]:
            del options[key]
        self.hass.config_entries.async_update_entry(self.config_entry, options=options)
        # Apply it now; the entry is not reloaded for these settings.
        if self.config_entry.state is ConfigEntryState.LOADED:
            self.config_entry.runtime_data.options_changed()

    def _menu(self, step: str, options: list[str]) -> ConfigFlowResult:
        result, self._result = self._result, ""
        return self.async_show_menu(
            step_id=step,
            menu_options=options,
            description_placeholders={"result": result},
        )

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the top menu."""
        options = ["polling"]
        if self.config_entry.data.get(CONF_HAS_TEMP):
            options.append("temperature")
        options += ["inputs", "about", "finish"]
        return self._menu("init", options)

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Close the dialogue; everything is already saved."""
        return self.async_create_entry(data=dict(self.config_entry.options))

    # ----- polling -----

    async def async_step_polling(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """List the polled items."""
        options = ["poll_sync", "poll_alarm"]
        if self.config_entry.data.get(CONF_HAS_TEMP):
            options.append("poll_temp")
        options += ["poll_clock", "poll_gpi", "back_to_init"]
        return self._menu("polling", options)

    async def async_step_back_to_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Go back to the top menu."""
        return await self.async_step_init()

    async def _poll_form(
        self, step: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        item = ITEM_STEPS[step]
        key = interval_option(item)
        current = int(self.config_entry.options.get(key, DEFAULT_INTERVALS[item]))
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("back"):
                return await self.async_step_polling()
            if user_input.get("disable"):
                self._save(**{key: 0})
                self._result = f"{item_label(item)}: polling disabled."
                return await self.async_step_polling()
            seconds = to_seconds(user_input["interval"])
            if MIN_INTERVAL <= seconds <= MAX_INTERVAL:
                self._save(**{key: seconds})
                self._result = f"{item_label(item)}: every {hhmmss(seconds)}."
                return await self.async_step_polling()
            errors["interval"] = "interval_range"
        shown = current or DEFAULT_INTERVALS[item] or 60
        schema = vol.Schema(
            {
                vol.Required("interval", default=to_duration(shown)): _DURATION,
                vol.Optional("disable", default=current == 0): BooleanSelector(),
                _BACK: BooleanSelector(),
            }
        )
        return self.async_show_form(
            step_id=step,
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "now": hhmmss(current) if current else "disabled"
            },
        )

    async def async_step_poll_sync(self, user_input=None) -> ConfigFlowResult:
        """Signal status interval."""
        return await self._poll_form("poll_sync", user_input)

    async def async_step_poll_alarm(self, user_input=None) -> ConfigFlowResult:
        """Alarm interval."""
        return await self._poll_form("poll_alarm", user_input)

    async def async_step_poll_temp(self, user_input=None) -> ConfigFlowResult:
        """Temperature interval."""
        return await self._poll_form("poll_temp", user_input)

    async def async_step_poll_clock(self, user_input=None) -> ConfigFlowResult:
        """Clock interval."""
        return await self._poll_form("poll_clock", user_input)

    async def async_step_poll_gpi(self, user_input=None) -> ConfigFlowResult:
        """GPI interval."""
        return await self._poll_form("poll_gpi", user_input)

    # ----- temperature alert -----

    async def async_step_temperature(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set the temperature alert."""
        options = self.config_entry.options
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("back"):
                return await self.async_step_init()
            hold = to_seconds(user_input["hold"])
            if not 0 <= hold <= MAX_INTERVAL:
                errors["hold"] = "interval_range"
            else:
                threshold = None
                if not user_input.get("remove") and "threshold" in user_input:
                    threshold = int(user_input["threshold"])
                self._save(**{CONF_TEMP_THRESHOLD: threshold, CONF_TEMP_HOLD: hold})
                self._result = (
                    f"Temperature alert: at or above {threshold} °C for {hhmmss(hold)}."
                    if threshold is not None
                    else "Temperature alert: no threshold set."
                )
                return await self.async_step_init()
        threshold = options.get(CONF_TEMP_THRESHOLD)
        schema = vol.Schema(
            {
                vol.Optional(
                    "threshold",
                    **({"default": threshold} if threshold is not None else {}),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0,
                        max=150,
                        step=1,
                        unit_of_measurement="°C",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    "hold",
                    default=to_duration(
                        int(options.get(CONF_TEMP_HOLD, DEFAULT_TEMP_HOLD))
                    ),
                ): _DURATION,
                vol.Optional("remove", default=False): BooleanSelector(),
                _BACK: BooleanSelector(),
            }
        )
        return self.async_show_form(
            step_id="temperature", data_schema=schema, errors=errors
        )

    # ----- inputs -----

    async def async_step_inputs(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the number of inputs and which layouts to offer."""
        options = self.config_entry.options
        if user_input is not None:
            if user_input.get("back"):
                return await self.async_step_init()
            count = int(user_input[CONF_INPUT_COUNT])
            show_all = bool(user_input[CONF_SHOW_ALL_LAYOUTS])
            if count != options.get(
                CONF_INPUT_COUNT, DEFAULT_INPUT_COUNT
            ) or show_all != options.get(CONF_SHOW_ALL_LAYOUTS, False):
                self._reload = True
            self._save(**{CONF_INPUT_COUNT: count, CONF_SHOW_ALL_LAYOUTS: show_all})
            self._result = (
                f"Inputs: {count}. Entities update when this dialogue closes."
                if self._reload
                else f"Inputs: {count}."
            )
            return await self.async_step_init()
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_INPUT_COUNT,
                    default=str(options.get(CONF_INPUT_COUNT, DEFAULT_INPUT_COUNT)),
                ): _INPUT_SELECTOR,
                vol.Required(
                    CONF_SHOW_ALL_LAYOUTS,
                    default=options.get(CONF_SHOW_ALL_LAYOUTS, False),
                ): BooleanSelector(),
                _BACK: BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="inputs", data_schema=schema)

    # ----- about -----

    async def async_step_about(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show what this integration is, then go back."""
        if user_input is not None:
            return await self.async_step_init()
        return self.async_show_form(
            step_id="about",
            data_schema=vol.Schema({}),
            description_placeholders={
                "version": str(
                    (await async_get_integration(self.hass, DOMAIN)).version
                ),
                "host": self.config_entry.data[CONF_HOST],
                "port": str(self.config_entry.data[CONF_PORT]),
            },
        )


def item_label(item: str) -> str:
    """Return a readable name for a polled item."""
    return {
        ITEM_SYNC: "Signal status",
        ITEM_ALARM: "Alarms",
        ITEM_TEMP: "Temperature",
        ITEM_CLOCK: "Unit clock",
        ITEM_GPI: "GPI",
    }[item]
