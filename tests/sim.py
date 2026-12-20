"""A simulated Zandar DX unit behind a bridge, listening on localhost."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from homeassistant.util import dt as dt_util

OK_COMMANDS = {
    "DISPLAY",
    "FULLSCREEN",
    "FULLSCREEN_RET",
    "FONT_SIZE",
    "PIP_FREEZE",
    "PIP_UNFREEZE",
    "PIP_TXT_SET",
    "CAPTION_SET",
    "BG_COLOR",
    "BORDER_ON",
    "BORDER_OFF",
    "CLOCK_ON",
    "CLOCK_OFF",
    "TEST_PATTERN_ON",
    "TEST_PATTERN_OFF",
    "GPO_SET",
}


class SimUnit:
    """Answers like the unit does: echo on, a prompt after every reply."""

    def __init__(self) -> None:
        """Set the unit's starting state."""
        self.sync = 0x0080
        self.sync_loss = 0xFF7F
        self.alarm_tail = "|0|0|2|0|0|0|0|0|0|0|0|0|0|0|0|0"
        self.temp: int | None = 39
        self.gpi = 0xFFFF
        self.clock_offset = timedelta(0)
        self.commands: list[str] = []
        self.silent = False
        self.echo = True
        # "same_line" is what the real unit does: the reply follows the echo
        # with no line break. "new_line" is the older assumption.
        self.echo_style = "same_line"
        self.chunked = False
        self.garbage = False
        self.connections = 0
        self.port = 0
        self._server: asyncio.Server | None = None
        self._writers: list[asyncio.StreamWriter] = []

    async def start(self) -> None:
        """Listen on a free local port."""
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        """Stop listening and drop every connection."""
        self.drop_connections()
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    def drop_connections(self) -> None:
        """Close all open connections."""
        for writer in self._writers:
            writer.close()
        self._writers.clear()

    def clock_text(self) -> str:
        """Return the clock the way the unit prints it."""
        t = dt_util.now() + self.clock_offset
        return f"{t.day}-{t.month}-{t.year % 100:02d} {t:%H:%M:%S}"

    def reply(self, line: str) -> str:
        """Return the reply text for one command (empty means plain OK)."""
        parts = line.split()
        word, args = parts[0].upper(), parts[1:]
        if self.garbage:
            return "banana"
        if word == "READ_SYNC_STATUS":
            return f"{self.sync:04x}"
        if word == "READ_ALARM":
            return f"|{self.sync_loss:X}{self.alarm_tail}|"
        if word == "READ_TEMP":
            return "FC" if self.temp is None else str(self.temp)
        if word == "READ_CLOCK":
            return self.clock_text()
        if word == "GPI_READ":
            return f"{self.gpi:04x}"
        if word == "SET_CLOCK" and len(args) == 5:
            d, m, y, h, mi = (int(a) for a in args)
            now = dt_util.now()
            target = now.replace(
                year=2000 + y, month=m, day=d, hour=h, minute=mi, second=0
            )
            self.clock_offset = target - now
            return ""
        if word == "FONT_SIZE" and args not in (["1"], ["2"]):
            return "FS"
        if word in OK_COMMANDS:
            return ""
        return "FC"

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.connections += 1
        self._writers.append(writer)
        buf = b""
        try:
            while data := await reader.read(1024):
                buf += data
                while b"\r" in buf:
                    raw, buf = buf.split(b"\r", 1)
                    line = raw.decode().strip()
                    if not line or self.silent:
                        continue
                    self.commands.append(line)
                    body = self.reply(line)
                    if not self.echo:
                        text = ""
                    elif self.echo_style == "new_line":
                        text = f"{line}\r\n"
                    else:
                        text = line
                    text += f"{body}\r\n" if body else "\r\n"
                    text += ">"
                    if self.chunked:
                        for ch in text:
                            writer.write(ch.encode())
                            await writer.drain()
                            await asyncio.sleep(0.002)
                    else:
                        writer.write(text.encode())
                        await writer.drain()
        except ConnectionError, OSError:
            pass
        finally:
            writer.close()
