# CLAUDE.md

## Project Overview

Simplified desktop GUI (Python + CustomTkinter) wrapping `esptool.py` for flashing firmware onto **ESP32 only**. Designed for non-technical users. Supports ZIP-based firmware import.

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

## Key Conventions

- Python 3.8+. Docstrings/comments in Portuguese. Identifiers in English.
- Threading: daemon threads for I/O, `self.after()` for GUI updates.
- Config: `~/.esp32_flasher_easy/config.json` (separate from parent project).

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
