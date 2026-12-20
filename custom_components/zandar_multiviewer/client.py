"""Async TCP client for the Zandar DX CLI behind an Ethernet-to-serial bridge."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time

_LOGGER = logging.getLogger(__name__)

MIN_GAP = 0.05
CONNECT_TIMEOUT = 5.0
READ_TIMEOUT = 3.0
ACTION_TIMEOUT = 8.0
PROMPT_GRACE = 0.3

# Commands this integration must never send, whatever calls the client.
_FORBIDDEN_WORDS = (
    "RESET",
    "DEFAULT",
    "FACTORY",
    "ERASE",
    "FLASH",
    "BOOT",
    "UPDATE",
    "UPGRADE",
    "FORMAT",
    "SAVE",
    "LOAD",
    "WRITE",
    "CLEAR",
    "POWER",
    "SHUTDOWN",
)
_ALLOWED_SET = ("SET_CLOCK", "SET_MUL_TALLY")
_FORBIDDEN_PREFIXES = ("BAUD", "RS232_WRITE", "RS422_WRITE", "Z_")


class ZandarError(Exception):
    """The unit did not answer, or refused a command."""


class ZandarRefused(ZandarError):
    """The unit answered but rejected the command (FC or FS)."""


def check_allowed(command: str) -> None:
    """Refuse any command that is outside what this integration may send."""
    word = command.strip().split(" ", 1)[0].upper()
    if not word:
        raise ZandarError("Empty command")
    if word.startswith(_FORBIDDEN_PREFIXES):
        raise ZandarError(f"Command {word} is not permitted")
    if word.startswith("SET_") and word not in _ALLOWED_SET:
        raise ZandarError(f"Command {word} is not permitted")
    if any(bad in word for bad in _FORBIDDEN_WORDS):
        raise ZandarError(f"Command {word} is not permitted")


def strip_reply(command: str, raw: str) -> str:
    """Remove the echo, prompt and blank lines from a raw reply.

    The unit's echo is not followed by a line break, so the reply starts on the
    same line as the echoed command (for example ``READ_TEMP39``).
    """
    lines = [
        line.strip() for line in raw.replace("\r", "\n").split("\n") if line.strip()
    ]
    cmd = command.strip().upper()
    if lines:
        first = lines[0].lstrip(">").lstrip()
        if first.upper().startswith(cmd):
            rest = first[len(cmd) :].strip()
            lines = ([rest] if rest else []) + lines[1:]
        else:
            lines[0] = first
    text = "\n".join(line for line in lines if line).strip()
    text = text.removeprefix(">").strip()
    return text.removesuffix(">").strip()


class ZandarClient:
    """One TCP connection, one command at a time, each waiting for the prompt."""

    def __init__(self, host: str, port: int) -> None:
        """Set up the client; nothing is opened until the first command."""
        self.host = host
        self.port = port
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()
        self._last_end = 0.0
        self.paused = False

    @property
    def connected(self) -> bool:
        """Return True while a socket is open."""
        return self._writer is not None and not self._writer.is_closing()

    async def async_close(self) -> None:
        """Close the socket (frees the bridge's single client slot)."""
        writer, self._writer, self._reader = self._writer, None, None
        if writer is not None:
            writer.close()
            with contextlib.suppress(OSError, TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), 2)

    async def _async_open(self) -> None:
        if self.connected:
            return
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), CONNECT_TIMEOUT
            )
        except (OSError, TimeoutError) as err:
            self._reader = self._writer = None
            raise ZandarError(f"Cannot connect to {self.host}:{self.port}") from err

    async def async_command(self, command: str, timeout: float | None = None) -> str:
        """Send one command and return its reply without echo or prompt."""
        check_allowed(command)
        if self.paused:
            raise ZandarError("The connection is paused")
        if timeout is None:
            timeout = (
                READ_TIMEOUT
                if command.upper().startswith(("READ_", "GPI_READ"))
                else ACTION_TIMEOUT
            )
        async with self._lock:
            wait = MIN_GAP - (time.monotonic() - self._last_end)
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                if self.paused:
                    raise ZandarError("The connection is paused")
                await self._async_open()
                raw = await self._async_exchange(command, timeout)
            except ZandarError:
                await self.async_close()
                raise
            finally:
                self._last_end = time.monotonic()
        text = strip_reply(command, raw)
        if text in ("FC", "FS", "F"):
            raise ZandarRefused(f"{command.split(' ', 1)[0]} was rejected ({text})")
        return text

    async def _async_exchange(self, command: str, timeout: float) -> str:
        reader, writer = self._reader, self._writer
        if reader is None or writer is None:
            raise ZandarError("Not connected")
        # Throw away anything left over from earlier (a late prompt, say).
        try:
            while True:
                stale = await asyncio.wait_for(reader.read(4096), 0.01)
                if not stale:
                    raise ZandarError("Connection closed by the bridge")
        except TimeoutError:
            pass
        except OSError as err:
            raise ZandarError("Connection lost") from err
        try:
            writer.write(command.strip().encode("latin-1") + b"\r")
            await writer.drain()
        except OSError as err:
            raise ZandarError("Connection lost") from err
        buf = b""
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                if buf.strip() == b">":
                    # Prompt only: the unit has echo switched off and nothing to say.
                    return ""
                raise ZandarError(f"No reply to {command.split(' ', 1)[0]}")
            try:
                chunk = await asyncio.wait_for(reader.read(4096), left)
            except TimeoutError:
                continue
            except OSError as err:
                raise ZandarError("Connection lost") from err
            if not chunk:
                raise ZandarError("Connection closed by the bridge")
            buf += chunk
            text = buf.decode("latin-1")
            if text.strip() == ">":
                # Only a prompt: with echo off that is the whole reply. Give a
                # late echo or data a moment to arrive, then accept it.
                deadline = min(deadline, time.monotonic() + PROMPT_GRACE)
            if text.rstrip().endswith(">") and text.strip() != ">":
                return text


_HEX = re.compile(r"^(?:0x)?([0-9a-fA-F]+)$")


def parse_hex(text: str) -> int | None:
    """Parse a hex reply such as 'ff7f' or '0xFF7F'."""
    match = _HEX.match(text.strip())
    return int(match.group(1), 16) if match else None


def parse_int(text: str) -> int | None:
    """Parse a whole-number reply such as a temperature."""
    try:
        return int(text.strip())
    except ValueError:
        return None
