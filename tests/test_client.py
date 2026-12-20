"""Tests for the TCP client."""

import time

import pytest

from custom_components.zandar_multiviewer.client import (
    ZandarClient,
    ZandarError,
    ZandarRefused,
    check_allowed,
    parse_hex,
    parse_int,
    strip_reply,
)


async def test_reply_without_echo_or_prompt(sim) -> None:
    """The echo, the prompt and blank lines are removed."""
    client = ZandarClient("127.0.0.1", sim.port)
    try:
        assert await client.async_command("READ_SYNC_STATUS") == "0080"
        assert await client.async_command("READ_TEMP") == "39"
        assert await client.async_command("BORDER_ON") == ""
    finally:
        await client.async_close()


async def test_echo_off_is_quick(sim) -> None:
    """A unit with echo switched off still answers promptly, with or without data."""
    sim.echo = False
    client = ZandarClient("127.0.0.1", sim.port)
    try:
        start = time.monotonic()
        assert await client.async_command("READ_TEMP") == "39"
        assert await client.async_command("BORDER_ON") == ""
        with pytest.raises(ZandarRefused):
            await client.async_command("NOPE")
        assert time.monotonic() - start < 1.5
    finally:
        await client.async_close()


async def test_refused_commands_raise(sim) -> None:
    """FC and FS replies are errors."""
    client = ZandarClient("127.0.0.1", sim.port)
    try:
        with pytest.raises(ZandarRefused):
            await client.async_command("NOT_A_COMMAND")
        with pytest.raises(ZandarRefused):
            await client.async_command("FONT_SIZE 5")
        # The connection is still good afterwards.
        assert await client.async_command("GPI_READ") == "ffff"
    finally:
        await client.async_close()


@pytest.mark.parametrize(
    "command",
    [
        "BAUD 9600",
        "RS232_WRITE x",
        "RS422_WRITE x",
        "SET_BAUD 1",
        "SET_ANYTHING 1",
        "Z_Update",
        "Z_Upgrade",
        "Z_ShowFile 2",
        "FACTORY_RESET",
        "DEFAULT_SETUP",
        "ERASE_ALL",
        "FLASH_WRITE",
        "BOOT",
        "SAVE_SETUP",
        "LOAD_SETUP",
        "CLEAR_ALL",
        "POWER_OFF",
        "SHUTDOWN",
        "",
    ],
)
async def test_forbidden_commands_never_sent(sim, command) -> None:
    """Dangerous names are refused before anything reaches the wire."""
    client = ZandarClient("127.0.0.1", sim.port)
    with pytest.raises(ZandarError):
        await client.async_command(command)
    assert sim.commands == []
    assert sim.connections == 0


@pytest.mark.parametrize(
    "command",
    [
        "SET_CLOCK 1 2 26 3 4",
        "SET_MUL_TALLY 1",
        "GPO_SET 0x00FF",
        "PIP_TXT_SET 1 A",
        "CAPTION_SET A",
        "READ_ALARM",
        "DISPLAY 1",
    ],
)
def test_allowed_commands(command) -> None:
    """The documented commands the integration uses pass the check."""
    check_allowed(command)


async def test_silence_is_an_error_and_closes(sim) -> None:
    """No answer raises, and the next command reconnects."""
    client = ZandarClient("127.0.0.1", sim.port)
    try:
        await client.async_command("READ_TEMP")
        sim.silent = True
        with pytest.raises(ZandarError):
            await client.async_command("READ_TEMP")
        assert not client.connected
        sim.silent = False
        assert await client.async_command("READ_TEMP") == "39"
        assert sim.connections == 2
    finally:
        await client.async_close()


async def test_server_closing_is_an_error(sim) -> None:
    """A dropped connection raises and is recovered from."""
    client = ZandarClient("127.0.0.1", sim.port)
    try:
        await client.async_command("READ_TEMP")
        sim.drop_connections()
        with pytest.raises(ZandarError):
            await client.async_command("READ_TEMP")
        assert await client.async_command("READ_TEMP") == "39"
    finally:
        await client.async_close()


async def test_cannot_connect() -> None:
    """A closed port raises ZandarError."""
    client = ZandarClient("127.0.0.1", 1)
    with pytest.raises(ZandarError):
        await client.async_command("READ_TEMP")


def test_strip_reply_variants() -> None:
    """Replies are cleaned whether or not the unit echoes."""
    assert strip_reply("READ_TEMP", "READ_TEMP\r\n39\r\n>") == "39"
    assert strip_reply("READ_TEMP", "\r\n39\r\n>") == "39"
    assert strip_reply("READ_TEMP", ">READ_TEMP\r\n39\r\n>") == "39"
    assert strip_reply("DISPLAY 1", "DISPLAY 1\r\n>") == ""
    assert strip_reply("READ_ALARM", "READ_ALARM\r\n|ff7f|0|\r\n>") == "|ff7f|0|"


def test_parsers() -> None:
    """Hex and whole-number parsing."""
    assert parse_hex("ff7f") == 0xFF7F
    assert parse_hex("0xFF7F") == 0xFF7F
    assert parse_hex("banana") is None
    assert parse_int("39") == 39
    assert parse_int("FC") is None


def test_strip_reply_real_unit_bytes() -> None:
    """The real unit puts the reply on the echo's line (captured 20 Dec 2026)."""
    assert strip_reply("READ_SYNC_STATUS", "READ_SYNC_STATUS0\r\n>") == "0"
    assert strip_reply("READ_TEMP", "READ_TEMP39\r\n>") == "39"
    assert strip_reply("READ_ALARM", "READ_ALARM|FF7F|0|2|\r\n>") == "|FF7F|0|2|"
    assert strip_reply("NOPE", "NOPEFC\r\n>") == "FC"
    assert strip_reply("FONT_SIZE 9", "FONT_SIZE 9FS\r\n>") == "FS"
    assert strip_reply("DISPLAY 4", "DISPLAY 4\r\n>") == ""
    assert strip_reply("read_temp", "read_temp39\r\n>") == "39"
    assert strip_reply("READ_CLOCK", "READ_CLOCK20-12-26 12:01:14\r\n>") == (
        "20-12-26 12:01:14"
    )


@pytest.mark.parametrize("chunked", [False, True])
@pytest.mark.parametrize("style", ["same_line", "new_line"])
@pytest.mark.parametrize("echo", [True, False])
async def test_every_reply_format(sim, echo, style, chunked) -> None:
    """Replies read the same whatever the echo style, with or without echo."""
    sim.echo, sim.echo_style, sim.chunked = echo, style, chunked
    client = ZandarClient("127.0.0.1", sim.port)
    try:
        assert await client.async_command("READ_SYNC_STATUS") == "0080"
        assert await client.async_command("READ_TEMP") == "39"
        assert await client.async_command("BORDER_ON") == ""
        with pytest.raises(ZandarRefused):
            await client.async_command("NOPE")
        with pytest.raises(ZandarRefused):
            await client.async_command("FONT_SIZE 9")
    finally:
        await client.async_close()
