# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**Easymine Gateway Updater** — simplified desktop GUI (Python + CustomTkinter) wrapping `esptool.py` to update the firmware of the **Easymine Gateway (ESP32 only)**. Designed for non-technical users. Supports ZIP-based firmware import. (Internal Python package is still named `esp32_flasher`; the product/display name is "Easymine Gateway Updater".)

## Commands

```bash
pip install -r requirements.txt
python -m esp32_flasher
pip install pyinstaller && pyinstaller build.spec
```

No tests or linting configured.

## Architecture

Same three-module structure as the parent project, simplified:

- **gui.py** — `ESP32FlasherApp`. Fixed chip (ESP32), ZIP import, error translation display in red, no chip/baud/filter controls.
- **flasher.py** — `ESP32Flasher`. Hardcoded `--chip esp32`. Error translation via `_translate_error()`. Dual mode: subprocess (dev) / in-process (PyInstaller frozen).
- **serial_monitor.py** — `SerialMonitor`. CRLF always enabled.

### Non-obvious cross-module contracts

- **Error coloring is a string contract.** `flasher._translate_error()` prefixes translated messages with `[ERRO]`; raw internal errors use `[Erro`. `gui._on_flash_output()` greps for `[ERRO]`/`[Erro` to route a line to `log_append_error()` (red). Adding a new error path means keeping these prefixes consistent across both modules, or it won't render red.
- **ZIP auto-classification** (`gui._import_firmware_zip`): `.bin` files are matched by filename substring — `bootloader`, `partitions`, `boot_app0` — and `firmware.bin` by exact name; any unmatched `.bin` falls back to "largest remaining file = firmware". `boot_app0` is optional; the other three are required to flash.
- **Frozen dispatch** (`flasher._run_cmd`): commands are always built as `[sys.executable, "-m", "esptool", ...]`; when frozen, the first three tokens are sliced off (`cmd[3:]`) and passed to `esptool.main()` in-process, capturing `SystemExit.code` as the return code. Keep the 3-token prefix shape if you change how commands are assembled.
- **Monitor open never pulses DTR/RTS implicitly** (`SerialMonitor.start`): the port is built with `serial.Serial()`, `dtr`/`rts` set to `False` *before* `open()`, so opening does not trigger the board's auto-reset. Reset is an explicit RTS pulse (100 ms) only when `reset=True` (checkbox `monitor_reset_var`, persisted as `monitor_reset`). Don't go back to `serial.Serial(port, baud)` — pyserial asserts both lines on open and that resets the ESP32.
- **Progress bar** is driven by regex `\((\d+)\s*%\)` scanning esptool output lines in `gui._on_flash_output`.

## Key Conventions

- Python 3.8+. Docstrings/comments in Portuguese. Identifiers in English.
- Threading: daemon threads for I/O, `self.after()` for GUI updates.
- Config: `~/.easymine_gateway_updater/config.json` (separate from parent project). Saved on `destroy()`; only `port`, `monitor_baud`, `timestamps`, `open_monitor`, `monitor_reset`, and `file_*` paths persist — fixed settings (chip, flash baud, erase, CRLF) are never stored.
- Requires **esptool >= 4.0**: subcommands use hyphenated form (`write-flash`, `erase-flash`), not the old underscore names.
- **PyInstaller frozen build:** `build.spec` uses `collect_submodules('esptool')` + `collect_data_files('esptool')`. The data-files collection is **mandatory** for esptool 5.x — the stub flashers live as JSON data (`esptool/targets/stub_flasher/{1,2}/*.json`); without them the frozen `.exe` fails at runtime with `Stub flasher JSON file for ESP32 not found` (works in dev because the subprocess path uses the installed package). `tkinterdnd2` is listed in `requirements.txt` but is currently unused (no drag-and-drop in this simplified version).

## Fixed ESP32 Flash Addresses

| File | Address |
|------|---------|
| Bootloader | 0x1000 |
| Partitions | 0x8000 |
| boot_app0 | 0xe000 |
| Firmware | 0x10000 |

## Differences from Parent Project

- Chip selector removed (ESP32 only)
- Flash baud fixed at 921600
- ZIP import instead of folder import
- Erase flash always active
- CRLF always active
- No filter, no detect chip, no erase button, no baud input
- Error messages translated and shown in red
- Post-flash serial monitor is optional via checkbox (backed by `monitor_var`, persisted as `open_monitor`); flash result shown as a large colored banner (`flash_result_label`) plus a modal `messagebox` on both success and error
