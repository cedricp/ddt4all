# ddt4all-j2534 v1.1 (pre-release)

Unofficial build of **DDT4ALL 3.1.7** with **J2534 (PassThru) adapter support** for Windows, plus several fixes to the CAN ECU scanner. Also submitted upstream as a pull request.

This release contains **only the files that are new or changed** compared with upstream 3.1.7. The complete source is in GitHub's automatic "Source code" archive of this release. 

## What's included

### J2534 (PassThru) support
- New **"J2534 PassThru"** tile in the device dialog. It lists the installed J2534 drivers and shows which interface is connected right now (OpenPort 2.0, GODIAG GD101, ... any J2534 04.04 driver).
- New backend (`core/j2534/j2534_device.py`): ISO15765 with ISO-TP and flow control done by the device, 11-bit and 29-bit CAN ids, 500/250 kbps, response-pending handling, configurable "Can timeout", thread-safe, device-loss detection with reconnect, CAN sniffer through a raw CAN channel.
- "ELM benchmark" button runs a J2534 check (battery voltage and opening an ISO15765 channel).

### CAN scanner fixes (`core/ecu/ecu_scanner.py`)
- **Tries every known CAN id pair of an address.** On the C1A platform (Sandero / Logan III) the engine (`7A`) and the ABS/ESP (`01`) answer on 29-bit ids (`18DA15F1`, `18DA2DF1`), but the scanner only tried the 11-bit pair, so they were never found. This also helps ELM327 users.
- **ECUs with ASCII versions are no longer dropped silently** (e.g. ABS `N58CG001321...`, UPC `v1900`). They are matched to the closest ECU file by text similarity and reported as "not perfect match".
- **ECUs that answer but have no ECU file** are now reported (red) instead of disappearing, and are listed in the ECU window (`ui/main_window/main_widget.py`). They cannot be opened from the list, because there is no file for them.
- Non-hexadecimal answers to `F194` / `F195` no longer abort the whole scan.
- A short reason is logged when an ECU answers but cannot be identified.
- Each physical ECU is counted once even when it answers under two logical addresses (`7A`/`15`, `01`/`2D`).
- The scan result is also written as a readable table to the console and to `scan_result.txt` in the logs folder (useful when the log window is flooded by tester-present lines).
- The journal (`elm_<name>.txt`) records which CAN id pair was used.

### Other changes
- `main.py`: also fixes `options.get_last_error()` being called twice (the first call clears the error), which left the DoIP error text empty.
- New tile icon registered in `icons_paths.py`, `resources.qrc`, `generated/resources_rc.py`.
- Experimental environment switches for the J2534 backend: DDT4ALL_J2534_PADDING=0 (unpadded ISO-TP frames), DDT4ALL_J2534_SAMPLE_POINT and DDT4ALL_J2534_SJW (best-effort bit timing, percent).

## Files (paths relative to the project root)

| File | Status |
|---|---|
| `src/ddt4all/core/j2534/j2534_device.py` | new |
| `src/ddt4all/core/j2534/__init__.py` | new (only if other packages have one) |
| `src/ddt4all/ui/main_window/j2534_tile.py` | new |
| `src/ddt4all/resources/icons/j2534.png` | new |
| `src/ddt4all/main.py` | replace |
| `src/ddt4all/core/elm/elm.py` | replace |
| `src/ddt4all/core/elm/device_manager.py` | replace |
| `src/ddt4all/core/ecu/ecu_scanner.py` | replace |
| `src/ddt4all/ui/main_window/main_window_options.py` | replace |
| `src/ddt4all/ui/main_window/main_widget.py` | replace |
| `src/ddt4all/ui/main_window/icons_paths.py` | replace |
| `resources.qrc` and `src/ddt4all/generated/resources_rc.py` | replace (icon registration; keep their locations as in the repository) |

## Installation

1. Back up your DDT4ALL folder.
2. Unzip `ddt4all-j2534-v1.1-overlay.zip` into the project root (the folder structure matches the repository) and confirm overwriting.
3. Run DDT4ALL with **32-bit Python** and the installed J2534 driver of your interface (GODIAG GD101 must be in J2534 mode).

Whole files are replaced, so local changes in them are lost. Use only with the upstream version these files are based on.

## Requirements

- **Windows** and a J2534 driver.
- **32-bit Python**: this is how it was tested and how it works properly. The OpenPort 2.0 driver is 32-bit; with 64-bit Python it is listed with the message "32-bit driver: run DDT4All with 32-bit Python". 64-bit drivers with 64-bit Python were **not** tested.

## Tested

**Setup:** Windows 10 x64, Python 3.8.6 (32-bit), Dacia Sandero 2023 1.0 Eco-G. Interfaces: Tactrix OpenPort 2.0, GODIAG GD101 (J2534 mode), VX Nano NX200. The detected ECUs were the same with every interface.

**CAN scan result on the vehicle above:** 11 ECUs answer, the same 11 that pyren (CLIP data over J2534) lists.

| Result | ECUs |
|---|---|
| Identified with an ECU file | BCM, front radar, airbag, instrument cluster, A-IVC, CAN gateway |
| Closest file ("not perfect match") | ABS/ESP, UPC |
| Found, but no matching ECU file in the database used | engine, EPS, ULC (navigation) |

## Not tested / known limitations

- **Writing to ECUs (expert mode, macros): not tested.**
- CAN sniffer, automatic reconnect after unplugging the device, DDT2000 macro plugin: implemented, **not tested on hardware**.
- **CAN only.** K-line (KWP2000 / ISO8) is not supported; a warning is logged if such an ECU is opened.
- No "double BRP" auto-detection (250 then 500 kbps): 500 kbps is used unless the ECU file or the "CAN line" selector says 250.
- Raw ELM commands (`AT...`, `_xxx` in DDT2000 macros) are ignored by the J2534 backend.
- Other J2534 interfaces should work (the implementation is generic) but only the three above were tested.
- Some entries of the address table look wrong (`D5`, `E6`, `E4`); they were not changed.

Developed with the help of **Claude (Anthropic)**. The code was written with AI assistance and tested manually by me on real hardware, as listed above.
