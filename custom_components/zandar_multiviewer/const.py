"""Constants for the Zandar DX MultiViewer integration."""

from __future__ import annotations

DOMAIN = "zandar_multiviewer"
NAME = "Zandar DX MultiViewer"

CONF_INPUT_COUNT = "input_count"
CONF_HAS_TEMP = "has_temp"
CONF_SHOW_ALL_LAYOUTS = "show_all_layouts"
CONF_TEMP_THRESHOLD = "temp_threshold"
CONF_TEMP_HOLD = "temp_hold"

DEFAULT_PORT = 9001
INPUT_COUNTS = [4, 8, 12, 16]
DEFAULT_INPUT_COUNT = 16
MAX_PIPS = 16

# Polled items. Intervals are stored in seconds; 0 means disabled.
ITEM_SYNC = "sync"
ITEM_ALARM = "alarm"
ITEM_TEMP = "temp"
ITEM_CLOCK = "clock"
ITEM_GPI = "gpi"
ITEMS = (ITEM_SYNC, ITEM_ALARM, ITEM_TEMP, ITEM_CLOCK, ITEM_GPI)
DEFAULT_INTERVALS = {
    ITEM_SYNC: 5,
    ITEM_ALARM: 5,
    ITEM_TEMP: 60,
    ITEM_CLOCK: 3600,
    ITEM_GPI: 0,
}
MIN_INTERVAL = 1
MAX_INTERVAL = 24 * 3600
ITEM_COMMANDS = {
    ITEM_SYNC: "READ_SYNC_STATUS",
    ITEM_ALARM: "READ_ALARM",
    ITEM_TEMP: "READ_TEMP",
    ITEM_CLOCK: "READ_CLOCK",
    ITEM_GPI: "GPI_READ",
}

DEFAULT_TEMP_HOLD = 60
TEMP_HYSTERESIS = 2

# Layouts: id -> (name, highest input used).
LAYOUTS: dict[int, tuple[str, int]] = {
    1: ("4x4", 16),
    2: ("12+1", 13),
    3: ("3x3", 9),
    4: ("2x2", 4),
    5: ("PRST1", 12),
    6: ("PRST2", 8),
    7: ("PRST3", 8),
    8: ("PRST4", 12),
}

CLOCK_SYNC_INTERVAL = 24 * 3600
CLOCK_SYNC_DROP_GAP = 600
CLOCK_TOLERANCE = 60

MISSES_BEFORE_UNAVAILABLE = 3
PROBE_INTERVAL = 30
RETRY_BACKOFF_START = 5
RETRY_BACKOFF_MAX = 120

SERVICE_SET_PIP_LABEL = "set_pip_label"
SERVICE_SET_CAPTION = "set_caption"
SERVICE_SET_BACKGROUND = "set_background_colour"
SERVICE_FREEZE_PIP = "freeze_pip"
SERVICE_UNFREEZE_PIP = "unfreeze_pip"
SERVICE_FULL_SCREEN = "full_screen"
SERVICE_SET_GPO = "set_gpo"
