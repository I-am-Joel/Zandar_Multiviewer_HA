# Zandar DX MultiViewer for Home Assistant

Control and monitor a Zandar Technologies **DX Series** multiviewer from Home Assistant, over its RS232 command line through an Ethernet-to-serial bridge.

**Version 0.1.0.** Developed and tested against a **DX-16**. The DX-4, DX-8 and DX-12 use the same command set in the same user guide, so they are expected to work, but they are **unverified**: choose the number of inputs when you add the unit. Only the DX Series is covered.

## What you need

- A DX Series unit with its RS232 port connected (null-modem cable) to a serial-to-Ethernet bridge.
- The bridge set to **raw TCP**, **57600 baud, 8N1, no flow control**, one TCP port for that serial port (for example 9001).
- Home Assistant 2026.10 or later (tested on 2026.10.4).

The bridge accepts **one TCP client at a time**. This integration holds that connection, so close anything else that uses the port, or use the **Connection paused** switch while you test with something else.

## Install

1. In HACS, add this repository as a custom repository (category *Integration*) and install **Zandar DX MultiViewer**.
2. Restart Home Assistant.
3. *Settings > Devices & services > Add integration > Zandar DX MultiViewer*. Enter the bridge address, the TCP port and the number of inputs (4, 8, 12 or 16).

At setup the integration asks the unit for its signal status and for the (undocumented) `READ_TEMP`. Temperature entities are created only if `READ_TEMP` answers with a number.

## Entities

Only things that can be read back from the unit have a state. Anything the unit accepts but cannot report is a button or an action, with no state.

| Entity | Notes |
| --- | --- |
| **PiP n signal** (binary sensor, one per input) | From `READ_SYNC_STATUS`. |
| **PiP n sync loss alarm** (binary sensor, one per input) | First field of `READ_ALARM`. Only reports if the sync-loss alarm is enabled on the unit. |
| **Temperature** (sensor, °C) | From `READ_TEMP`. |
| **Temperature high** (binary sensor) | On when the temperature stays at or above your threshold for the hold time; off again 2 °C below the threshold. No threshold is set until you set one, and until then it shows *unknown*. |
| **Unit clock** (sensor) | From `READ_CLOCK`, read as Home Assistant local time. |
| **GPI value** (sensor, hex) and **GPI 1 to 16** (binary sensors) | From `GPI_READ`. The 16 line sensors are disabled by default in the entity registry. |
| **Connected**, **Last reply**, **Outages**, **Alarm raw text**, **Last clock sync** (diagnostic) | The raw alarm text shows every field, including the ones not decoded here. |
| **Clock sync** (switch) | See below. |
| **Connection paused** (switch) | Closes the connection and stops polling, so the bridge is free. Not restored after a restart. |
| **Layout 1 to 8** (buttons) | `DISPLAY n`: 1 = 4x4 (inputs 1 to 16), 2 = 12+1 (1 to 13), 3 = 3x3 (1 to 9), 4 = 2x2 (1 to 4), 5 = PRST1 (1 to 12), 6 = PRST2 (1 to 8), 7 = PRST3 (1 to 8), 8 = PRST4 (1 to 12). Only layouts that fit the number of inputs are offered, unless you choose to show all. |
| **Return from full screen**, **Border on/off**, **Clock display on/off**, **Test pattern on/off**, **Font size 1/2** (buttons) | Font size takes effect at the next redraw, as on the unit. |
| **Refresh ...** (buttons) | Reads one polled item now, even if its polling is disabled. |

## Polling

The unit sends nothing by itself, so five items are polled, each with its own interval, set in **HH:MM:SS** (1 second to 24 hours) or disabled:

| Item | Default |
| --- | --- |
| Signal status | 5 seconds |
| Alarms | 5 seconds |
| Temperature | 1 minute |
| Unit clock | 1 hour |
| GPI | Disabled |

A disabled item shows *unknown* (not unavailable) and its Refresh button still works. Commands go one at a time, at least 50 ms apart, each waiting for the unit's `>` prompt.

If the unit stops answering, its entities become unavailable after three misses. The integration keeps trying, with growing pauses, and recovers by itself. It does not re-send any settings after a drop: it refreshes the polled items and, if Clock sync is on, syncs the clock (at most once every 10 minutes for drops).

## Clock sync

When on, the clock is checked every 24 hours and after the connection comes back following a drop. Turning it on syncs straight away. The unit's clock is read first and only set if it is a minute or more out, because `SET_CLOCK` has no seconds. The result is read back, retried up to three times, and shown in **Last clock sync**. It sets Home Assistant's local time.

## Actions

Target the unit's device.

| Action | Does |
| --- | --- |
| `zandar_multiviewer.set_pip_label` | `PIP_TXT_SET`: text of up to 16 characters (letters, digits, space and `+ # = - . /`), with optional colours and position. |
| `zandar_multiviewer.set_caption` | `CAPTION_SET`: as above. |
| `zandar_multiviewer.set_background_colour` | `BG_COLOR` with a palette value in hex, such as `54`. |
| `zandar_multiviewer.freeze_pip` / `unfreeze_pip` | `PIP_FREEZE` / `PIP_UNFREEZE`. |
| `zandar_multiviewer.full_screen` | `FULLSCREEN n`. |
| `zandar_multiviewer.set_gpo` | `GPO_SET` with all 16 lines as a number (0 to 65535). The unit cannot report outputs back, so there is no per-line state. |

On the unit the colour and position arguments are positional: give foreground and background together, and x and y only together with colours.

## Configure

*Settings > Devices & services > Zandar DX MultiViewer > Configure* opens a menu that stays open and saves each change as you go. Every screen has a Back; **Finish** closes it. It holds the polling intervals, the temperature alert, the number of inputs (with the option to show every layout button) and an About screen. Changing the number of inputs updates the entities when you close the menu. The bridge address is changed with *Reconfigure*.

## What is not verified

- **Signal bits**: only PiP 8 was proven on the DX-16; the other bits follow the manual's rule (least significant bit is PiP 1).
- **Alarms**: only sync loss is decoded, and was seen working with the alarm enabled. Black-picture and frozen-picture alarms were not tested; see the raw text sensor.
- **Temperature**: `READ_TEMP` is not in the user guide. It returns whole degrees, probably °C, and responds to airflow with a lag of 10 to 30 seconds. Where the sensor sits inside the unit is not known, so choose an alert threshold from your own readings.
- **GPI**: with nothing wired the unit read `ffff`. Line numbering (GPI 1 as bit 0) follows the manual's GPO numbering and is not verified.
- **Colours**: the user guide shows colours as hex palette values; the actions follow its examples.
- **Clock text**: read as day-month-year, as in the user guide's example.
- **DX-4, DX-8, DX-12**: unverified, as above.

## Safety

The integration never sends `BAUD`, `RS232_WRITE`, `RS422_WRITE`, the `Z_` file and upgrade commands, any `SET_` command other than `SET_CLOCK`, or any command whose name contains reset, default, factory, erase, flash, boot, update, upgrade, format, save, load, write, clear, power or shutdown. This is enforced in the client, whatever calls it. The unit has no password on its serial port, so keep the bridge on a private network.

## Development

```
pip install -r requirements.txt
ruff check .
pytest
```

The tests run against a simulated unit on localhost.

## Licence

MIT. Copyright (c) 2026 Joel Goodman. This is an independent project and is not affiliated with Zandar Technologies.
