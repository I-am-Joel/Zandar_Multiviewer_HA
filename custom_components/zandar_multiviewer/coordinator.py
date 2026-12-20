"""Polling, availability and clock sync for the Zandar DX MultiViewer."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
from datetime import datetime
import logging
import time
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .client import ZandarClient, ZandarError, parse_hex, parse_int
from .const import (
    CLOCK_SYNC_DROP_GAP,
    CLOCK_SYNC_INTERVAL,
    CLOCK_TOLERANCE,
    CONF_INPUT_COUNT,
    CONF_TEMP_HOLD,
    CONF_TEMP_THRESHOLD,
    DEFAULT_INPUT_COUNT,
    DEFAULT_INTERVALS,
    DEFAULT_TEMP_HOLD,
    DOMAIN,
    ITEM_ALARM,
    ITEM_CLOCK,
    ITEM_COMMANDS,
    ITEM_GPI,
    ITEM_SYNC,
    ITEM_TEMP,
    ITEMS,
    MISSES_BEFORE_UNAVAILABLE,
    PROBE_INTERVAL,
    RETRY_BACKOFF_MAX,
    RETRY_BACKOFF_START,
    TEMP_HYSTERESIS,
)

if TYPE_CHECKING:
    from . import ZandarConfigEntry

_LOGGER = logging.getLogger(__name__)


def interval_option(item: str) -> str:
    """Return the options key that holds an item's polling interval."""
    return f"interval_{item}"


@dataclass
class ZandarData:
    """Everything the entities show."""

    available: bool = False
    paused: bool = False
    sync_mask: int | None = None
    alarm_raw: str | None = None
    sync_loss_mask: int | None = None
    temperature: int | None = None
    temp_high: bool | None = None
    clock_text: str | None = None
    clock_time: datetime | None = None
    gpi: int | None = None
    last_reply: datetime | None = None
    outages: int = 0
    clock_sync_result: str | None = None
    clock_sync_time: datetime | None = None
    errors: dict[str, str] = field(default_factory=dict)


def parse_unit_clock(text: str) -> datetime | None:
    """Parse the unit's clock text, e.g. '27-9-00 10:20:01' (day-month-year)."""
    try:
        date_part, time_part = text.split()
        day, month, year = (int(x) for x in date_part.split("-"))
        hour, minute, second = (int(x) for x in time_part.split(":"))
        return datetime(
            2000 + year,
            month,
            day,
            hour,
            minute,
            second,
            tzinfo=dt_util.DEFAULT_TIME_ZONE,
        )
    except ValueError:
        return None


class ZandarCoordinator(DataUpdateCoordinator[ZandarData]):
    """Owns the connection and decides what to read, and when."""

    config_entry: ZandarConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: ZandarClient
    ) -> None:
        """Create the coordinator; call async_start to begin polling."""
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN)
        self.client = client
        self.data = ZandarData()
        self.clock_sync_enabled = False
        self._paused = False
        self._misses = 0
        self._next_attempt = 0.0
        self._due: dict[str, float] = {}
        self._next_clock_sync = 0.0
        self._last_drop_sync: float | None = None
        self._probe_due = 0.0
        self._high_since: float | None = None
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()

    # ----- options -----

    @property
    def input_count(self) -> int:
        """Return the number of inputs the unit has."""
        return int(self.config_entry.options.get(CONF_INPUT_COUNT, DEFAULT_INPUT_COUNT))

    def interval(self, item: str) -> int:
        """Return an item's polling interval in seconds (0 = disabled)."""
        return int(
            self.config_entry.options.get(
                interval_option(item), DEFAULT_INTERVALS[item]
            )
        )

    @property
    def temp_threshold(self) -> int | None:
        """Return the temperature alert threshold in °C, or None if unset."""
        value = self.config_entry.options.get(CONF_TEMP_THRESHOLD)
        return None if value in (None, "") else int(value)

    @property
    def temp_hold(self) -> int:
        """Return how long the threshold must be exceeded, in seconds."""
        return int(self.config_entry.options.get(CONF_TEMP_HOLD, DEFAULT_TEMP_HOLD))

    def options_changed(self) -> None:
        """Apply changed options without a reload."""
        now = time.monotonic()
        for item in ITEMS:
            if self.interval(item):
                self._due[item] = min(
                    self._due.get(item, now), now + self.interval(item)
                )
            else:
                self._due.pop(item, None)
                self._clear_item(item)
        self._high_since = None
        self._set_temp_high()
        self._publish()
        self._wake.set()

    # ----- life cycle -----

    async def async_start(self) -> None:
        """Start the background loop."""
        now = time.monotonic()
        for item in ITEMS:
            if self.interval(item):
                self._due[item] = now
        self._task = self.config_entry.async_create_background_task(
            self.hass, self._run(), f"{DOMAIN} poll loop"
        )

    async def async_stop(self) -> None:
        """Stop polling and release the bridge."""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self.client.async_close()

    async def _async_update_data(self) -> ZandarData:
        """Poll everything once (used only if a refresh is requested directly)."""
        for item in ITEMS:
            if self.interval(item):
                await self._poll(item)
        return self.data

    def _publish(self) -> None:
        self.async_set_updated_data(self.data)

    # ----- pause -----

    async def async_set_paused(self, paused: bool) -> None:
        """Stop talking to the unit (or resume), freeing the bridge's one slot."""
        self._paused = paused
        self.client.paused = paused
        self.data.paused = paused
        if paused:
            await self.client.async_close()
            self.data.available = False
        else:
            self._misses = 0
            self._next_attempt = 0.0
            now = time.monotonic()
            for item in ITEMS:
                if self.interval(item):
                    self._due[item] = now
        self._publish()
        self._wake.set()

    # ----- loop -----

    async def _run(self) -> None:
        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                _LOGGER.exception("Unexpected error in the poll loop")
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), 1)

    async def _tick(self) -> None:
        if self._paused:
            return
        now = time.monotonic()
        if now < self._next_attempt:
            return
        was_available = self.data.available
        if self.interval_any():
            for item in ITEMS:
                if not self.interval(item) or now < self._due.get(item, 0):
                    continue
                if not await self._poll(item):
                    return
                self._due[item] = time.monotonic() + self.interval(item)
                if not was_available and self.data.available:
                    await self._recovered()
                    return
        elif now >= self._probe_due:
            # Nothing is being polled, so check now and then that the unit is there.
            self._probe_due = now + PROBE_INTERVAL
            if await self._command("READ_CLOCK") is None:
                return
            if not was_available and self.data.available:
                await self._recovered()
                return
        if self.clock_sync_enabled and now >= self._next_clock_sync:
            await self.async_sync_clock()

    def interval_any(self) -> bool:
        """Return True if at least one item is being polled."""
        return any(self.interval(item) for item in ITEMS)

    async def _recovered(self) -> None:
        """Refresh everything and sync the clock after the unit comes back."""
        _LOGGER.info("Zandar unit %s is answering", self.client.host)
        now = time.monotonic()
        for item in ITEMS:
            if self.interval(item):
                self._due[item] = now
        if self.clock_sync_enabled and (
            self._last_drop_sync is None
            or now - self._last_drop_sync >= CLOCK_SYNC_DROP_GAP
        ):
            self._last_drop_sync = now
            await self.async_sync_clock()

    # ----- talking to the unit -----

    async def _command(self, command: str) -> str | None:
        """Send a polled command, tracking misses and availability."""
        if self._paused:
            return None
        try:
            reply = await self.client.async_command(command)
        except ZandarError as err:
            if self._paused:
                return None
            self._missed(command, err)
            return None
        self._answered()
        return reply

    def _answered(self) -> None:
        self._misses = 0
        self.data.available = True
        self.data.last_reply = dt_util.utcnow()
        self._publish()

    def _missed(self, command: str, err: Exception) -> None:
        self._misses += 1
        word = command.split(" ", 1)[0]
        _LOGGER.debug("No answer to %s (miss %s): %s", word, self._misses, err)
        self.data.errors[word] = str(err)
        if self._misses >= MISSES_BEFORE_UNAVAILABLE:
            if self.data.available:
                self.data.outages += 1
                _LOGGER.warning(
                    "Zandar unit %s has stopped answering", self.client.host
                )
            self.data.available = False
            step = self._misses - MISSES_BEFORE_UNAVAILABLE
            self._next_attempt = time.monotonic() + min(
                RETRY_BACKOFF_START * 2**step, RETRY_BACKOFF_MAX
            )
        self._publish()

    async def _poll(self, item: str) -> bool:
        """Read one item. Return False if the unit did not answer."""
        reply = await self._command(ITEM_COMMANDS[item])
        if reply is None:
            return False
        self.data.errors.pop(ITEM_COMMANDS[item], None)
        self._store(item, reply)
        self._publish()
        return True

    def _store(self, item: str, reply: str) -> None:
        data = self.data
        if item == ITEM_SYNC:
            data.sync_mask = parse_hex(reply)
        elif item == ITEM_ALARM:
            data.alarm_raw = reply
            first = reply.strip().lstrip("|").split("|", 1)[0]
            data.sync_loss_mask = parse_hex(first)
        elif item == ITEM_TEMP:
            data.temperature = parse_int(reply)
            self._track_temperature()
        elif item == ITEM_CLOCK:
            data.clock_text = reply
            data.clock_time = parse_unit_clock(reply)
        elif item == ITEM_GPI:
            data.gpi = parse_hex(reply)

    def _clear_item(self, item: str) -> None:
        data = self.data
        if item == ITEM_SYNC:
            data.sync_mask = None
        elif item == ITEM_ALARM:
            data.alarm_raw = data.sync_loss_mask = None
        elif item == ITEM_TEMP:
            data.temperature = None
        elif item == ITEM_CLOCK:
            data.clock_text = data.clock_time = None
        elif item == ITEM_GPI:
            data.gpi = None

    async def async_refresh_item(self, item: str) -> None:
        """Read one item now, whatever its interval."""
        if self._paused:
            raise HomeAssistantError("The connection is paused")
        if not await self._poll(item):
            raise HomeAssistantError("The unit did not answer")
        if self.interval(item):
            self._due[item] = time.monotonic() + self.interval(item)

    async def async_send(self, command: str) -> str:
        """Send a command for a button or action and return its reply."""
        if self._paused:
            raise HomeAssistantError("The connection is paused")
        try:
            reply = await self.client.async_command(command)
        except ZandarError as err:
            raise HomeAssistantError(str(err)) from err
        self._answered()
        return reply

    # ----- temperature alert -----

    def _track_temperature(self) -> None:
        temp, limit = self.data.temperature, self.temp_threshold
        now = time.monotonic()
        if temp is None or limit is None:
            self._high_since = None
        elif temp >= limit:
            if self._high_since is None:
                self._high_since = now
        elif temp <= limit - TEMP_HYSTERESIS:
            self._high_since = None
        self._set_temp_high()

    def _set_temp_high(self) -> None:
        temp, limit = self.data.temperature, self.temp_threshold
        if temp is None or limit is None:
            self.data.temp_high = None
        elif self._high_since is not None:
            self.data.temp_high = time.monotonic() - self._high_since >= self.temp_hold
        elif temp <= limit - TEMP_HYSTERESIS:
            self.data.temp_high = False
        elif self.data.temp_high is None:
            self.data.temp_high = False

    # ----- clock sync -----

    def set_clock_sync(self, enabled: bool) -> None:
        """Turn clock syncing on or off; turning it on syncs at once."""
        self.clock_sync_enabled = enabled
        if enabled:
            self._next_clock_sync = 0.0
            self._wake.set()

    async def async_sync_clock(self) -> str:
        """Read the unit's clock and set it only if it is a minute or more out."""
        self._next_clock_sync = time.monotonic() + CLOCK_SYNC_INTERVAL
        result = await self._sync_clock()
        self.data.clock_sync_result = result
        self.data.clock_sync_time = dt_util.utcnow()
        self._publish()
        return result

    async def _sync_clock(self) -> str:
        try:
            for _attempt in range(3):
                text = await self.client.async_command("READ_CLOCK")
                unit = parse_unit_clock(text)
                if unit is None:
                    return f"Failed: could not read the unit's clock ({text!r})"
                now = dt_util.now()
                diff = abs((now - unit).total_seconds())
                if diff < CLOCK_TOLERANCE:
                    self._answered()
                    self.data.clock_text, self.data.clock_time = text, unit
                    return "Already correct" if _attempt == 0 else "Set"
                await self.client.async_command(
                    f"SET_CLOCK {now.day} {now.month} {now.year % 100:02d} "
                    f"{now.hour} {now.minute}"
                )
            return "Failed: the unit's clock did not change after 3 tries"
        except ZandarError as err:
            self._missed("SET_CLOCK", err)
            return f"Failed: {err}"
