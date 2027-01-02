<div align="center">

# ACE Pro / ACE2 Pro - A Klipper driver for the Anycubic Color Engine Pro (1+2)

</div>

<p align="center">
  <img src="img/ACEPro.png" alt="Overview" width="30%">
</p>

Based on the great work of utkabobr ([DuckACE](https://github.com/utkabobr/DuckACE)) and szkrisz ([ACEPROSV08](https://github.com/szkrisz/ACEPROSV08)).
This is a fork of szkrisz' ACEPRO Klipper driver.
ACE temperature sensor integration adapted from [agrloki/ValgACE](https://github.com/agrloki/ValgACE).

This Anycubic-centric fork has structurally diverged from the original and focuses on:
- Supports classic ACEPRO as well as the new ACE2 PRO
- Supports mixed ACE + ACE2 PRO setups
- Supporting multiple ACE units, assigns ACE instance IDs based on USB topology
- Adds RFID support (to automatically populate inventory)
- Adds more Endless-Spool matching modes (exact, material only or just use the next available spool)
- Splitting functionality into focused modules (instead of one large file)
- Shortening load/unload times with revised feed sequences
- Purge sequence optimizations (avoids purging too much without intermediate flushing)
- Adds more graceful error-handling if ACE rejects commands
- Adding many console commands for experimentation ;)
- Providing ready-to-use printer and ACE configs for Anycubic Kobra S1 and K3 (vanilla Klipper on USB-OTG SBCs like RPi4/5), plus K3M (beta), S1 Max (alpha, untested) and Kobra X (alpha, needs the Kobra Klipper fork)
- Expanding controls/panels in the ACE KlipperScreen panel
- Standalone browser dashboard (ValgACE-inspired) at `/ace.html` of your Mainsail/Fluidd web root

The provided configurations are tailored for use with Kobra-S1 and Kobra-3 printers (I have only those, so it's also only tested with those printers).

For Kobra-3 MAX there is a BETA test configuration available, but its not fully tested yet.

In general other (non-)Anycubic printers are possible to use, but adaptations of the feed/retract lengths and cut tip and wipe macros, etc. will be necessary.
If your printer has only one filament-sensor at the toolhead, use Kobra-3 config files as reference/starting point.
In case your printer has two sensors (one at toolhead, one before that/outside the print chamber), use the KS1 config.

## 📋 Table of Contents

- [Features](#-features)
- [Architecture](#-architecture)
- [Hardware Requirements](#-hardware-requirements)
- [Installation](#-installation)
- [Configuration](#-configuration)
- [Commands Reference](#-commands-reference)
- [Endless Spool Feature](#-endless-spool-feature)
- [Inventory Management](#-inventory-management)
- [Credits](#-credits)

## ✨ Features

### Core Functionality
- ✅ **Multi-ACE Pro Support**: Multiple ACE units support (tested with 3 ACEPRO units for 12-color printing, but more should be possible)
- ✅ **ACE and ACE 2 Support**: Classic ACE PRO (Gen1) as also new ACE2 PRO are supported
- ✅ **Mixed ACE1 and ACE 2 Support**: Both generations (ACE and ACE2) can be used together
- ✅ **Endless Spool**: Automatic filament switching with exact/material/next-ready match modes
- ✅ **Persistent State**: Inventory and settings saved across restarts
- ✅ **Runout Detection**: Real-time state-change detection (toolhead + optional RDM)
- ✅ **Tangle Detection (ACE 1 + ACE 2)**: Pauses the print when the ACE pumps continuously against a blocked spool, via the firmware-reported `cont_assist_time` field. ACE 2 firmware never self-detects tangles during feed assist, so host-side monitoring covers it too
- ✅ **Fast Disconnect Pause**: Pauses within seconds when the ACE feeding the active tool dies mid-print (protocol-aware: ACE 2 clamps the filament and starves the extruder immediately; ACE 1 gets a lenient timeout since the extruder can still pull through it)
- ✅ **Resume Feed-Assist Verification**: Re-enables feed assist on resume if it was silently lost (ACE power cycle, klippy restart) — prevents "resumed but extruding nothing"
- ✅ **Feed Assist Pauses While Idle**: Klipper's idle timeout stops the loaded tool's feed assist (a standing assist warms the ACE motor and starts its fan); the next toolhead activity restores it on the same tool
- ✅ **Feed Fail-Fast**: Load feeds honor the ACE firmware's own error verdict (`feed_error`, `stuck_error`, `tangled_error`, …) and abort within seconds to avoid extruder-assist filament grinding
- ✅ **Filament Tracker Support**: Works with both `filament_switch_sensor` and `filament_tracker` sensor types
- ✅ **ACE Temperature Sensor (optional)**: Expose ACE device temperature via `temperature_ace`
- ✅ **RFID Inventory Sync**: Reads tag material/color on ready state and syncs into Klipper inventory/UI
- ✅ **Multiple-ACE Pro inventory support**: Keeps track of spool data over several ACE units
- ✅ **Connection Supervision**: Monitors ACE connection stability, pauses print and shows dialog if unstable
- ✅ **Klipper Screen ACE-Pro panel enhancements**: Multiple-ACE support, RFID state, extra utilities commands, etc
- ✅ **Standalone ACE Dashboard (ValgACE-inspired)**: Browser-based control/status panel at `/ace.html` of your Mainsail/Fluidd web root, talking to a Moonraker component
- ✅ **Fluidd Dashboard Panel**: Native ACE card on the Fluidd dashboard — slot grid, live filament path with per-sensor auto-detection, jam indicator, feed assist and dryer controls (see [fluidd/](fluidd/))
- ✅ **Spoolman Integration**: Automatic spool selection via RFID-to-ID mapping or manual slot assignment
- ✅ **ACE 2 Firmware Update**: Flash an ACE 2 box from the console (`ACE_FIRMWARE_UPDATE`)
- ✅ **Rollback Assist (ACE 2)**: The ACE follows while the extruder pulls filament back, so an ACE 2 does not clamp against the retract
- 🟠 **Kobra X Tool Changer Integration** *(alpha)*: Works behind the Kobra Klipper fork's `[kx_toolchanger]`, which owns `T<n>` and turns the turret
- ✅ **Driver Version in the Log**: The ACEPRO commit is logged at startup (`ACE: ACEPRO driver ...`) for bug reports
- 🟠 **OrcaSlicer Filament Sync** *(requires recent Orca version)*: Filament type and color can be synced automatically from the ACE inventory into OrcaSlicer via the Moonraker `lane_data` integration — no manual spool selection needed. Manufacturer name sync is not yet supported by Orca.

### Standalone Web Dashboard

The browser-based dashboard (adapted from ValgACE) gives you a full ACE view without opening KlipperScreen:
- Device status, firmware, USB path, RFID state, and temperature at a glance.
- Dryer controls and per-slot actions (load/unload/assist), with RFID badges when tag data drives the slot metadata.
- Multi-instance support on one page, mirroring the KlipperScreen panel layout.
- Served by the web server of Mainsail/Fluidd at `http://<printer-host>/ace.html` once the assets in `ace_status_integration/web` are symlinked into the Mainsail/Fluidd directory (the installer's dashboard step, or manually as described in `ace_status_integration/README.md`); its data comes from the Moonraker component `ace_status.py` (`/server/ace/*` endpoints).

![ACE Dashboard](img/ace-dashboard.png)

### Fluidd Dashboard Panel

For Fluidd users there is a native dashboard card (no KlipperScreen needed):

- Slot grid with per-slot color/material editing (RFID or `ACE_SET_SLOT`); click a spool to load it (`T<n>`).
- Live filament path `ACE -> [SPLITTER] -> [Encoder] -> [Nozzle]` driven by your filament sensors - nodes appear only when the matching sensor exists in the printer config.
- Segment flow animation while ACE is loading/unloading and a jam indicator on the encoder (filament at the nozzle but not at the encoder).
- Feed assist toggle and a per-unit dryer dialog (up to the unit's `max_dryer_temperature`, 30-240 min) with live remaining time.
- Shows up automatically on the Fluidd dashboard when the ACE driver is present; hides itself when the ACE is disconnected.

One command on the Klipper host - it checks Moonraker and the ACE driver objects, installs Node.js/pnpm if missing, builds a fresh Fluidd with the card patched in and deploys it over the detected webroot (backup + verify + rollback):

```bash
curl -fsSL https://raw.githubusercontent.com/Kobra-S1/ACEPRO/dev/fluidd/install.sh | bash
```

See [fluidd/README.md](fluidd/README.md) for details (custom webroot, options, more screenshots).

![ACE Fluidd Panel](fluidd/docs/panel.png)

## 📖 Documentation

**Start here for complete information:**

- **[ARCHITECTURE.md](ARCHITECTURE.md)** - System design, components, data flow
- **[example_cmds.txt](example_cmds.txt)** - G-code command examples and usage
- **[tests/README.md](tests/README.md)** - Test suite documentation

## 🏗️ Architecture

<img src="architecture.png" alt="Architecture Diagram" width="50%">

This implementation is organized into separate modules:

```
extras/ace/
├── __init__.py           # Module initialization
├── manager.py            # AceManager - orchestrates all ACE units
├── instance.py           # AceInstance - per-unit handler
├── protocol.py           # Protocol base: AceProtocolAdapter class, command
│                         #   specs, shared request builders, auto-detection
├── protocol_ace1.py      # ACE1 JSON protocol adapter (frame codec)
├── protocol_ace2.py      # ACE2 protobuf adapter, command catalog, wire helpers
├── ace2_bus.py           # ACE2 shared-bus session: UID discovery, device-id
│                         #   binding, assignment planning
├── ace2_ota.py           # ACE2 box firmware update (IAP): image checks,
│                         #   chunk plan, update state machine
├── serial_manager.py     # Serial transport: connect, frame I/O, request queue
├── endless_spool.py      # Automatic filament switching logic
├── runout_monitor.py     # Filament runout & tangle detection during printing
├── monitor_events.py     # Runout/tangle/dry-resume handling queued as a G-code command
├── connection_pause.py   # Connection-issue pause queued as a G-code command
├── print_tools.py        # Tools a G-code file uses vs usable ACE slots
├── idle_assist.py        # Feed assist paused while the printer is idle
├── intake_gated.py       # Load/unload for an extruder gear between two sensors
├── extruder_move.py      # The driver's own extruder moves, straight to the planner
├── rollback_assist.py    # ACE follows an extruder retract (ACE2 clamps otherwise)
├── tool_base.py          # What a printer-side tool changer tells the driver
├── version.py            # Driver version line for klippy.log
├── commands.py           # G-code command handlers
├── config.py             # Configuration constants and helpers
├── persistent_state.py   # Deferred-flush saved_variables wrapper
└── moonraker_lane_sync.py # OrcaSlicer lane_data sync via Moonraker DB

config/
├── ace_K3.cfg            # Kobra 3 ACE configuration
├── ace_K3M.cfg           # Kobra K3M ACE configuration (BETA)
├── ace_KS1.cfg           # Kobra S1 ACE configuration
├── ace_KS1M.cfg          # Kobra S1 Max ACE configuration (ALPHA - UNTESTED)
├── ace_KX.cfg            # Kobra X ACE configuration (ALPHA)
├── printer_K3.cfg        # Kobra 3 printer macros
├── printer_K3M.cfg       # Kobra K3M printer macros (BETA)
├── printer_KS1.cfg       # Kobra S1 printer macros
├── chamber_light_KS1.cfg # Kobra S1 chamber light switch (optional, on-printer Klipper)
├── printer_KS1M.cfg      # Kobra S1 Max printer macros (ALPHA - UNTESTED)
├── printer_KX.cfg        # Kobra X printer macros (ALPHA, needs the Kobra Klipper fork)
├── printer_generic_macros.cfg # Shared pause/resume/velocity/purge macros
├── ace_macros_generic.cfg # Shared ACE helper macros
└── spoolman_logic.cfg    # Logic for Spoolman ID mapping and tool hooks

extras/
├── ace/                  # ACE core module (multi-instance manager)
├── temperature_ace.py    # Optional ACE temperature sensor for Klipper
└── virtual_pins.py       # Helper for ACE macros

installer.sh              # Menu-driven installer (entry point)
installer/                # Installer modules (ui, detect, backup, steps)
ace_status_integration/   # Moonraker ACE status component + web dashboard
KlipperScreen/            # ACE Pro KlipperScreen panel (acepro.py)
patches/                  # KlipperScreen core patches (ACE subscription)
fluidd/                   # ACE Pro Fluidd dashboard card + installer

ARCHITECTURE.md           # System design, components, data flow
PROTOCOL.md               # ACE serial protocol documentation
PROTOCOL_REDETECTION.md   # Protocol auto-detection details
CONNECTION_SUPERVISION.md # Serial connection supervision notes
example_cmds.txt
README.md                 # This file
```

📖 **For Detailed Architecture Documentation, see [ARCHITECTURE.md](ARCHITECTURE.md)**

## 🔧 Hardware Requirements

### Required Components
- 1 or more **Anycubic Color Engine Pro** units
- **Filament Sensors** (required): 
  - Toolhead sensor (close to the hotend) - for runout detection
  - Optional: RDM sensor (return module in Anycubic terms) - for path validation and unload verification
- **Hotend**: Recommended: Having a filament cutter
- **ACE Adapter**: Adapter which converts the Ace-Pro conector to standard USB


### ACE Pro USB Pin Configuration / Adapter

Which cable you need depends on the ACE generation:

| ACE unit | Signals on the 4-pin connector | What you need |
|----------|--------------------------------|---------------|
| **ACE Pro (gen 1)** | Native USB data | 4-pin → USB-A data cable — build or buy one, see below |
| **ACE 2 Pro** | RS-485 | The **KS1/K3 ACE2 conversion cable** (RS485-to-USB) from the Anycubic ACE2 KS1/K3 kit. A self-built USB cable will **not** work. |

> **IMPORTANT (ACE 2 Pro):** A Kobra-X or KS1-MAX ACE2 cable will **not** work on a KS1/K3/RPi!
> You need the KS1/K3 ACE2 conversion cable / RS485-to-USB adapter first.

#### The original cable and connector genders

Connect the ACE Pro to a regular USB port and configure the sensor pins according to your board layout.
The stock Anycubic cable connects the ACE to the printer like this:

```
  ACE unit                  original Anycubic cable                 printer
┌──────────────┐    ┌────────────┐          ┌────────────┐    ┌──────────────┐
│ 6-pin FEMALE │◄───┤ 6-pin MALE ├━━━━━━━━━━┤ 4-pin MALE ├───►│ 4-pin FEMALE │
│    socket    │    │    plug    │          │    plug    │    │    socket    │
└──────────────┘    └────────────┘          └────────────┘    └──────────────┘
```

> **Connector genders** here refer to the **plastic housing**: a **male** plug's housing
> sticks out and carries metal **sockets** inside; a **female** connector's housing is
> recessed and carries the metal **pins**. Don't let the metal parts confuse you.

There are two ways to give the ACE a standard USB-A connection — pick **one**:

| | Variant A (adapt the printer end) | Variant B (adapt the ACE end) |
|---|---|---|
| Original cable | kept, unmodified | not used |
| You build | 4-pin **female** → USB-A adapter | 6-pin **male** plug → USB-A cable |
| Donor part | ACE extension cable (cut off one end) | 6-pin male plug / pigtail |

Whichever variant you build, only **three wires** are connected: `D+`, `D-` and `GND`.
**Never connect VBUS / 5V** — the ACE has its own power supply.

#### Variant A — the "extension cable hack" (keep the original cable)

The original cable stays untouched. Its 4-pin male plug (the end that normally goes
into the printer) plugs into a small adapter you build: cut a 4-pin molex ACE
**extension cable**, reuse the **female** side, and solder a USB-A connector to the
cut end:

```
 ACE ──(original cable)── 4-pin MALE plug ──► │ 4-pin FEMALE ─── USB-A │
                                              └──── you build this ────┘
```

```
 4-pin MALE plug                       4-pin FEMALE side
 (on the original cable)               (your adapter, from ext. cable)
 view: looking INTO the sockets,       view: looking INTO the pins,
 latch tab on TOP                      latch tab on TOP

       ┌───┐ latch                           ┌───┐ latch
 ┌─────┴───┴─────┐                     ┌─────┴───┴─────┐
 │   D-  │  D+   │                     │   D+  │  D-   │
 ├───────┼───────┤                     ├───────┼───────┤
 │   NC  │  GND  │                     │  GND  │  NC   │
 └───────────────┘                     └───────────────┘

 NC = not connected — never wire VBUS/5V to this pin.
 The two faces are mirror images of each other.
 This is expected for mating connectors, not a labeling error!

 Orientation aids on the female face: the latch tab sits on TOP of the
 housing, and a small molded ▲ sits top-center between D+ and D-.
```

```
 USB-A plug
 (view: looking INTO the plug, plastic insert at the BOTTOM)

 ┌────────────────────────────┐
 │  GND     D+     D-    VBUS │
 │ pin 4   pin 3  pin 2  pin1 │
 │                        ✗   │    ✗ = DO NOT CONNECT
 └────────────────────────────┘
```

Wiring — identify pins **by position** (diagrams above), never by wire color:

| ACE signal | USB-A pin |
|------------|-----------|
| `D+`  | pin 3 (`D+`) |
| `D-`  | pin 2 (`D-`) |
| `GND` | pin 4 (`GND`) |
| NC    | pin 1 (`VBUS`) — leave unconnected on **both** sides |

#### Variant B — build an adapter for the ACE socket directly

This replaces the original cable entirely: a 6-pin male plug goes straight into the
ACE's 6-pin female socket, with a USB-A cable soldered to it:

```
 ACE 6-pin FEMALE socket ──► │ 6-pin MALE plug ─── USB-A │
                             └───── you build this ──────┘
```

Again only `D+`, `D-` and `GND` are wired, to the USB-A pins exactly as in the
Variant A table:

```
 6-pin MALE plug (goes into the ACE backport)
 view: looking INTO the sockets, latch tab on TOP

        ┌────┐ latch
 ┌──────┴────┴─────────┐
 │  D-  │  D+  │  --   │
 ├──────┼──────┼───────┤
 │  ✗   │ GND  │  --   │
 └─────────────────────┘

 ✗  = DO NOT CONNECT (power position)
 -- = unused, no contact fitted
```

The signal block sits in the **left two columns** — the same 2×2 layout as the 4-pin
plug above, plus an unused third column. The ACE's female backport socket is the
mirror image of this face. If in doubt, cross-check by measuring **continuity**
through the original cable from its documented 4-pin male end.

> ⚠️ Wire colors in USB cables and pre-crimped pigtails **vary between manufacturers** — do not copy colors from photos.
> After soldering, use a multimeter to verify the pin assignment and check for shorts **before** plugging anything in.

Ready-made / printable adapter options on printables.com:

- https://www.printables.com/model/1163780-anycubic-ace-pro-usb-a-adapter
- https://www.printables.com/model/1227630-anycubic-acepro-back-cover-for-usb-c

**Reference photos** (click to enlarge):

| 4-pin male plug (original cable) | Adapter build photos, both variants ((c) Gwebster) |
|:---:|:---:|
| [<img src="img/connector.png" alt="Connector pinout photo" width="120">](img/connector.png) | [<img src="img/Ace2USB_gwebster.png" alt="USB adapter build photos" width="240">](img/Ace2USB_gwebster.png) |

## 📦 Installation

### Prerequisites

1. **Clone Repository**
```bash
cd ~
git clone -b dev https://github.com/Kobra-S1/ACEPRO.git
```

2. **Install Python Dependencies (if not already installed)**
```bash
# Activate Klipper virtual environment
source ~/klippy-env/bin/activate

# Install required packages
pip3 install pyserial --upgrade
```

### Option 1: Automatic Installation (Recommended)

Use the interactive installer script for automated setup:

```bash
cd ~/ACEPRO
chmod +x installer.sh
./installer.sh
```

The installer shows a menu (similar to KIAUH): select your printer model first,
then pick the components to install or update:

- ACE driver (Klipper extras symlinks)
- Generic config files (printer_generic_macros.cfg, ace_macros_generic.cfg)
- printer.cfg for your printer model (off by default when one already exists)
- ACE configuration (ace_<MODEL>.cfg)
- Spoolman integration (spoolman_logic.cfg, off by default unless already installed)
- Moonraker ACE status component
- Dashboard files (Mainsail / Fluidd)
- KlipperScreen (panel, core patch, KlipperScreen.conf entries)

The main menu shows the detected install status of every component:

```
╔════════════════════════════════════════════════════════════╗
║                 ACE Pro Driver — Installer                 ║
╟────────────────────────────────────────────────────────────╢
║ Printer:    Kobra 3                                        ║
║ Config dir: ~/printer_data/config                          ║
╟────────────────────────────────────────────────────────────╢
║ 1) Install / Update     Driver:         Installed          ║
║ 2) Select printer       Generic config: Installed          ║
║ 3) Backups              printer.cfg:    Present            ║
║ 4) Paths                ACE config:     Installed          ║
║                         Spoolman:       Installed          ║
║                         Moonraker:      Partial            ║
║                         Mainsail dash:  Installed          ║
║                         Fluidd dash:    Installed          ║
║                         KlipperScreen:  Partial            ║
╟────────────────────────────────────────────────────────────╢
║ Q) Quit                                                    ║
╚════════════════════════════════════════════════════════════╝
```

Every replaced file is backed up into `~/printer_data/config/acepro_backups/<timestamp>/`.
The Backups menu can restore a previous run, prune old backups, and migrate
legacy `*.backup_*` files out of the config root.

For scripted/headless use there is a non-interactive mode:

```bash
./installer.sh --printer K3 --all              # everything, no questions (also replaces printer.cfg, backed up)
./installer.sh --printer K3 --components driver,ace-config
./installer.sh --help                          # all options
```

**Recommended for most users** - handles all steps including backups and conflict detection.

### Option 2: Manual Installation

If you prefer manual setup or the automatic installer doesn't work for your setup:

#### Step 1: Create Required Symlinks

```bash
# Link the ACE module folder to Klipper extras
ln -sf ~/ACEPRO/extras/ace ~/klipper/klippy/extras/ace

# Link the virtual_pins helper used by ACE
ln -sf ~/ACEPRO/extras/virtual_pins.py ~/klipper/klippy/extras/virtual_pins.py

# (Optional) Link ACE temperature sensor
ln -sf ~/ACEPRO/extras/temperature_ace.py ~/klipper/klippy/extras/temperature_ace.py
```

#### Step 2: Backup and Install Printer Configuration
```bash
# Backup your current printer configuration
cp ~/printer_data/config/printer.cfg ~/printer_data/config/printer.cfg.backup

# Choose your printer variant and copy the appropriate configuration
# IMPORTANT: Some macros in printer.cfg are also used by the ACE Pro module.
# The provided configuration includes all necessary macros.
# If you have custom modifications in your original printer.cfg,
# merge them into the new configuration after installation.

# For Kobra 3:
cp ~/ACEPRO/config/printer_K3.cfg ~/printer_data/config/printer.cfg
cp ~/ACEPRO/config/printer_generic_macros.cfg ~/printer_data/config/printer_generic_macros.cfg
cp ~/ACEPRO/config/ace_K3.cfg ~/printer_data/config/ace_K3.cfg
cp ~/ACEPRO/config/ace_macros_generic.cfg ~/printer_data/config/ace_macros_generic.cfg

# For Kobra K3M (BETA):
cp ~/ACEPRO/config/printer_K3M.cfg ~/printer_data/config/printer.cfg
cp ~/ACEPRO/config/printer_generic_macros.cfg ~/printer_data/config/printer_generic_macros.cfg
cp ~/ACEPRO/config/ace_K3M.cfg ~/printer_data/config/ace_K3M.cfg
cp ~/ACEPRO/config/ace_macros_generic.cfg ~/printer_data/config/ace_macros_generic.cfg

# For Kobra S1:
cp ~/ACEPRO/config/printer_KS1.cfg ~/printer_data/config/printer.cfg
cp ~/ACEPRO/config/printer_generic_macros.cfg ~/printer_data/config/printer_generic_macros.cfg
cp ~/ACEPRO/config/ace_KS1.cfg ~/printer_data/config/ace_KS1.cfg
cp ~/ACEPRO/config/ace_macros_generic.cfg ~/printer_data/config/ace_macros_generic.cfg

# For Kobra S1 Max (ALPHA - never run on hardware, see the KS1M section below):
cp ~/ACEPRO/config/printer_KS1M.cfg ~/printer_data/config/printer.cfg
cp ~/ACEPRO/config/printer_generic_macros.cfg ~/printer_data/config/printer_generic_macros.cfg
cp ~/ACEPRO/config/ace_KS1M.cfg ~/printer_data/config/ace_KS1M.cfg
cp ~/ACEPRO/config/ace_macros_generic.cfg ~/printer_data/config/ace_macros_generic.cfg
```


### Post-Installation Configuration

#### Orca Slicer Integration

1. **Update Start G-code**

Update your Orca slicer start machine-gcode to provide the initial_tool parameter to G9111 macro:
```
G9111 bedTemp=[first_layer_bed_temperature] extruderTemp=[first_layer_temperature[initial_tool]] tool=[initial_tool] SKIP_PURGE_FOR_ALREADY_LOADED_TOOL=1
```

**Parameters:**
- `bedTemp` - Bed temperature
- `extruderTemp` - Nozzle temperature for the initial tool
- `tool` - Initial tool index (from `[initial_tool]` Orca variable)
- `SKIP_PURGE_FOR_ALREADY_LOADED_TOOL` - (Optional, K3/K3M configs) Skip purge if the same tool is already loaded and detected at nozzle. This saves time on print restarts. Set to `0` to always purge. The KS1/KS1M configs always skip in that case; the KX config never skips.

Front ends that expect a `PRINT_START` macro, such as HelixScreen, find one in
the printer configs. It takes `BED`, `EXTRUDER` and `TOOL` and calls `G9111`.

2. **Update End G-code**

Update your Orca slicer end machine-gcode to call PRINT_END macro:
```
PRINT_END CUT_TIP=1
```
This will ensure that at print end, the ACE Pro driver (if available) is informed of the print end, the filament is cut and retracted, and the printhead moves to the park position.
If you prefer to NOT get the filament cut at print end, change CUT_TIP argument to zero:
```
PRINT_END CUT_TIP=0
```

⚠️ Place the "PRINT_END" call near the bottom of your machine end gcode section, but above any gcode to disable the motors (as the MACRO potentially needs to move printhead for cutting or retracting filament)

3. **(Optional) Add Adaptive Purge Volume Post-processing**

   To support color change adaptive purge volume:
- In Orca Global Process settings, select the **"Others"** tab
- Scroll down to **"Post-processing Scripts"**
- Add the following line (adapt path to your setup):
```
/usr/bin/python3 /home/YourUserNameHere/ACEPRO/slicer/orca_flush_to_purgelength.py
```
**Note**: Use absolute paths only (not `~/` relative paths) - Orca requires full paths for post-processing scripts.

4. **Optional: Add command to also start filament dryer at print start**

If you want to always dry your filament at print start, use the ACE_START_DRYING command in your start gcode:
```
ACE_START_DRYING TEMP=55 DURATION=240
```
Check the documentation for the possible parameters; you can dry all ACEs or target a specific instance.
Tip: Combined with the G4 dwell G-code, you can start drying first and wait a predefined time before continuing the print.


#### KlipperScreen Panel (Optional, only needed if you chose manual installation)

If you have KlipperScreen installed, link the ACE Pro panel:
```bash
ln -sf ~/ACEPRO/KlipperScreen/acepro.py ~/KlipperScreen/panels/acepro.py
sudo systemctl restart KlipperScreen
```


Also apply the matching core patch from `patches/` (`ace_global_subscription*.patch`, the one that applies cleanly to your KlipperScreen checkout) so KlipperScreen subscribes to the ACE objects, and set `font_size = small` in the `[main]` section of `KlipperScreen.conf`.

#### Add KlipperScreen Panel to menus (required)
Add the panel to your KlipperScreen configuration so it shows both while idle and while printing:
```
[menu __main acepro]
name: ACE Pro
icon: settings
panel: acepro

[menu __print acepro]
name: ACE Pro
icon: settings
panel: acepro
```
Add these to `~/printer_data/config/KlipperScreen.conf`. The `__print` entry makes the panel visible during an active print.

## ⚙️ Configuration

### Configuration File Structure

Configuration files are located in the `config/` folder. Choose the appropriate files for your printer model.

```
config/
├── ace_K3.cfg                  # Kobra 3 ACE configuration
├── ace_K3M.cfg                 # Kobra K3M ACE configuration (BETA)
├── ace_KS1.cfg                 # Kobra S1 ACE configuration
├── ace_KS1M.cfg                # Kobra S1 Max ACE configuration (ALPHA - UNTESTED)
├── ace_KX.cfg                  # Kobra X ACE configuration (ALPHA)
├── ace_macros_generic.cfg      # Shared ACE macros for all printers
├── printer_generic_macros.cfg  # Shared printer macros (pause/resume/velocity/purge)
├── printer_K3.cfg              # Kobra 3 printer macros & settings
├── printer_K3M.cfg             # Kobra K3M printer macros & settings (BETA)
├── printer_KS1.cfg             # Kobra S1 printer macros & settings
├── chamber_light_KS1.cfg       # Kobra S1 chamber light switch (optional, on-printer Klipper with Rinkhals)
├── printer_KS1M.cfg            # Kobra S1 Max printer macros & settings (ALPHA - UNTESTED)
├── printer_KX.cfg              # Kobra X printer macros & settings (ALPHA)
└── spoolman_logic.cfg          # Optional Spoolman ID mapping and tool hooks
```

> [!CAUTION]
> **`printer_KS1M.cfg` / `ace_KS1M.cfg` are ALPHA and have never been run on a
> printer.** They were derived on paper from the stock go-klipper `printer.cfg`
> of the Kobra S1 Max - nothing in them has been checked against real hardware.
> See [Kobra S1 Max (KS1M) - alpha status](#kobra-s1-max-ks1m---alpha-status)
> before using them.

### Include Hierarchy

The configuration uses a modular include structure. The `printer_KS1.cfg`, `printer_KS1M.cfg`, `printer_K3.cfg`, `printer_K3M.cfg` or `printer_KX.cfg` files **are your main printer configuration** - simply copy the appropriate file to `printer.cfg`:

**For Anycubic Kobra S1:**
```
printer.cfg (copy from printer_KS1.cfg)
  ├─ [include mainsail.cfg]
  ├─ [include printer_generic_macros.cfg]
  │   └─ PAUSE/RESUME, velocity stack, purge helpers, wipe/throw moves
  └─ [include ace_KS1.cfg]
      ├─ [include ace_macros_generic.cfg]
      │   └─ ACE helper macros (toolchange hooks, safety wrappers)
      ├─ [save_variables]
      └─ [ace] section with ACE configuration parameters
```

**For Anycubic Kobra 3:**
```
printer.cfg (copy from printer_K3.cfg)
  ├─ [include mainsail.cfg]
  ├─ [include printer_generic_macros.cfg]
  │   └─ PAUSE/RESUME, velocity stack, purge helpers, wipe/throw moves
  └─ [include ace_K3.cfg]
      ├─ [include ace_macros_generic.cfg]
      │   └─ ACE helper macros (toolchange hooks, safety wrappers)
      ├─ [save_variables]
      └─ [ace] section with ACE configuration parameters
```

#### Printer Configuration Files

| File | Purpose | Size | Printer |
|------|---------|------|---------|
| `printer_K3.cfg` | Kobra 3 printer macros & settings | - | Anycubic Kobra 3 |
| `printer_K3M.cfg` | Kobra K3M printer macros & settings (BETA) | - | Anycubic Kobra K3M |
| `printer_KS1.cfg` | Kobra S1 printer macros & settings | - | Anycubic Kobra S1 |
| `printer_KS1M.cfg` | Kobra S1 Max printer macros & settings (**ALPHA - UNTESTED**) | - | Anycubic Kobra S1 Max |
| `printer_KX.cfg` | Kobra X printer macros & settings (**ALPHA**, needs the Kobra Klipper fork) | - | Anycubic Kobra X |
| `printer_generic_macros.cfg` | Shared printer macros (pause/resume, velocity stack, purge helpers) | - | All printers |

### Kobra S1 Max (KS1M) - alpha status

> [!CAUTION]
> **This configuration has never been run on a printer.** It is an initial,
> paper-only port: `printer_KS1M.cfg` was built by taking `printer_KS1.cfg` and
> substituting the hardware and geometry values read out of the stock
> go-klipper `printer.cfg` for the Kobra S1 Max. No pin, no coordinate and no
> timing value in it has been confirmed against real hardware.

Treat every first run as a crash test, with a hand on the power switch. Known
unverified areas:

| Area | What is unverified | Likely symptom if wrong |
|------|--------------------|-------------------------|
| Toolhead filament sensor | `[filament_tracker filament_runout_nozzle]` pin polarity on `nozzle_mcu:PA5`/`PA6`. The MAX has no presence switch, only a quadrature encoder wheel. | Constant false runouts, or runouts never detected. See the note below. |
| X/Y homing | The MAX homes off `PA6`/`PA15`, which look like the TMC `DIAG` lines rather than dedicated switches. | Axis drives into the frame, or homes instantly at the wrong position. |
| Cutter / purge geometry | `CUT_TIP`, `TO_THROW_POSITION`, `TO_BLADE`, wipe pad coordinates. Taken from the stock macros where they exist, scaled from the KS1 where they do not. | Toolhead crashes into the chute, cutter or right-hand wall. |
| Bed mesh | No `faulty_region_*` exclusion zones are defined - the KS1 ones do not apply to the 350x350 bed. | Probe strikes bed clips or leveling pins. |
| ACE tube lengths | `parkposition_to_toolhead_length` is scaled from the stock unwind ratio, not measured. | Loads time out, or filament overshoots the nozzle. |
| Chamber heater | Stock go-klipper reads the chamber NTC through the SoC IIO ADC, which vanilla Klipper cannot do. A commented `[heater_generic chamber_heater]` on `PB8`/`PA7` is provided as a starting point. | No chamber control, or a runaway heater if `PA7` is not the chamber NTC. |

**About the toolhead sensor:** unlike the KS1, the Max has no static filament
presence switch in the toolhead - only an encoder wheel. An encoder can answer
"is filament moving while I extrude?" (clog, tangle, break) but it cannot answer
"is filament present right now?" while everything is stationary. Static queries
(`QUERY_FILAMENT_SENSOR` at idle, the `G9111` smart-skip check, resume-after-pause)
are therefore unreliable on this hardware. If you have fitted a filament presence
switch, use the commented `[filament_switch_sensor filament_runout_nozzle]` block
in `printer_KS1M.cfg` instead - it is strictly more robust.

Fixes, measurements and corrections from anyone with the actual machine are very
welcome - please open an issue or PR with the values you found.

### Kobra X (KX) - alpha status

> [!CAUTION]
> `printer_KX.cfg` has run on one Kobra X; ACE support on the KX is untested.

The Kobra X is not a plain ACE printer: its toolhead has a four-inlet turret,
and the turret, the inlet sensors and the tool changer are printer hardware
driven by the Kobra Klipper fork, not by this driver.

- **Klipper fork required.** `printer_KX.cfg` uses sections that only the
  fork's Kobra X modules provide (`[motor_link]`, `[probe_ks1]`, `[cs1237]`,
  and the `kx_*` sections through `[include kx_multimaterial.cfg]`), and the
  MCUs must run the fork's KX firmware. These
  modules are not on a public branch of the fork yet. The installer refuses
  the KX `printer.cfg` when `klippy/extras/kx_toolchanger.py` is missing.
- **`kx_multimaterial.cfg` comes from the fork** (`config/` of the fork's
  checkout), because it changes with the fork's modules. The installer copies
  it only when it is not there yet; an existing one holds this machine's
  measured `sensor_to_nozzle` and is never overwritten. Compare it against the
  fork's copy after updating the fork.
- **`[kx_toolchanger]` owns `T0..Tn`.** It maps each tool to a turret inlet
  and calls `ACE_CHANGE_TOOL` with the printer tool number for the inlets
  `kx_multimaterial.cfg` marks `ace` (see "ACE tools use printer tool
  numbers" below). `ace_KX.cfg` therefore sets `register_tool_macros: False`;
  without it Klipper stops at startup with `gcode command T0 already
  registered`. `PRINT_END` and `CANCEL_PRINT` unload through
  `KX_CHANGE_TOOL TOOL=-1` for the same reason. The start macro checks the
  print's tools with the fork's `KX_CHECK_PRINT_TOOLS`, not
  `ACE_CHECK_PRINT_TOOLS`.
- **One ACE, a tube per inlet.** Set `topology: combo` in
  `kx_multimaterial.cfg`; printer `T0`-`T3` are ACE slots 0-3, and a second
  ACE unit is refused. No RDM in that path: the tool changer tells this
  driver so at its sensor setup, and a configured RDM sensor is left out
  of use. Every tool change retracts the old filament all the way back to
  the ACE, as on a single-inlet toolhead.
  `KX_UNLOAD_ALL` recovers an ACE filament left in an inlet after a restart.
- **The turret follows this driver.** `kx_multimaterial.cfg` defines
  `_ACE_ROUTE_TOOL`, which the driver calls before it moves a tool's
  filament (tool change, panel, `ACE_SMART_UNLOAD`, endless spool); the
  turret turns to that tool's inlet, or the operation stops. While the ACE
  alone pushes a filament to the inlet switch the turret stays home
  (`FEEDER=ACE`), and engages once the switch has it. Raw `ACE_FEED` and
  `ACE_RETRACT` do not turn it.
- **ACE tools use printer tool numbers.** With direct-fed inlets before the
  ACE, ACEPRO numbers the ACE slots after them (`ace_tool_offset` of
  `[kx_toolchanger]`): behind three direct inlets slot 0 of the first unit
  is `T3`, not `T0`, in the panel, in `ACE_QUERY_SLOTS`, in `T=`/`TOOL=` of
  every ACE command and in its messages; a second unit follows at `T7`.
- **Shared tube with the RDM.** With every ACE slot through inlet 4
  (`topology: shared` in `kx_multimaterial.cfg`), the mainboard's RDM connector
  gives filament presence and movement at the merge point: uncomment
  `[filament_tracker filament_runout_rdm]` in `printer_KX.cfg` and
  `filament_runout_sensor_name_rdm` in `ace_KX.cfg`, and measure
  `parkposition_to_rdm_length`. ADC mode of `[filament_tracker]` needs the
  fork's ADC API fix. Its polarity and `length_per_pulse` are Kobra S1
  values, not checked on a Kobra X.
- **ACE lengths.** `toolchange_load_length` (2000), `extruder_feeding_length`
  (80) and `toolhead_full_purge_length` (63) in `ace_KX.cfg` are Kobra X
  values; `parkposition_to_toolhead_length` (900) and `rdm_overshoot_length`
  (200) are measured for the shared setup with the 4-in-1 and RDM.
- **Orca lanes come from the fork's `[kx_filament]`**, numbered as printer
  tools, ACE-fed ones included. `ace_KX.cfg` therefore sets
  `moonraker_lane_sync_enabled: False`; with it on there would be two writers
  deleting each other's lanes, so `[kx_filament]` then refuses to start.
- **Endless spool on the KX is untested.** With the ACE slots on one shared
  inlet the swap stays in that tube, as on other printers. With a tube per
  inlet the empty spool's tail is left in its own inlet when the turret
  turns to the next one; leave endless spool off there until that is tried
  on a printer.

### Configuration Setup by Printer Model

#### For Anycubic Kobra 3

Copy the configuration files:

```bash
# From ~/ACEPRO directory
cp ~/ACEPRO/config/printer_K3.cfg ~/printer_data/config/printer.cfg
cp ~/ACEPRO/config/printer_generic_macros.cfg ~/printer_data/config/printer_generic_macros.cfg
cp ~/ACEPRO/config/ace_K3.cfg ~/printer_data/config/ace_K3.cfg
cp ~/ACEPRO/config/ace_macros_generic.cfg ~/printer_data/config/ace_macros_generic.cfg
```

If you build your own `printer.cfg`, include the shared files in this order:
```ini
[include printer_generic_macros.cfg]
[include ace_K3.cfg]
# ace_K3.cfg includes ace_macros_generic.cfg for you
```

#### For Anycubic Kobra K3M (BETA)

```bash
cp ~/ACEPRO/config/printer_K3M.cfg ~/printer_data/config/printer.cfg
cp ~/ACEPRO/config/printer_generic_macros.cfg ~/printer_data/config/printer_generic_macros.cfg
cp ~/ACEPRO/config/ace_K3M.cfg ~/printer_data/config/ace_K3M.cfg
cp ~/ACEPRO/config/ace_macros_generic.cfg ~/printer_data/config/ace_macros_generic.cfg
```

If you build your own `printer.cfg`, include the shared files in this order:
```ini
[include printer_generic_macros.cfg]
[include ace_K3M.cfg]
# ace_K3M.cfg includes ace_macros_generic.cfg for you
```

#### For Anycubic Kobra S1 / S1 Pro

```bash
cp ~/ACEPRO/config/printer_KS1.cfg ~/printer_data/config/printer.cfg
cp ~/ACEPRO/config/printer_generic_macros.cfg ~/printer_data/config/printer_generic_macros.cfg
cp ~/ACEPRO/config/ace_KS1.cfg ~/printer_data/config/ace_KS1.cfg
cp ~/ACEPRO/config/ace_macros_generic.cfg ~/printer_data/config/ace_macros_generic.cfg
```

If you build your own `printer.cfg`, include the shared files in this order:
```ini
[include printer_generic_macros.cfg]
[include ace_KS1.cfg]
# ace_KS1.cfg includes ace_macros_generic.cfg for you
```

#### For Anycubic Kobra S1 Max (ALPHA - UNTESTED)

> [!CAUTION]
> Never run on real hardware. Read
> [Kobra S1 Max (KS1M) - alpha status](#kobra-s1-max-ks1m---alpha-status) first
> and expect to correct values yourself.

```bash
cp ~/ACEPRO/config/printer_KS1M.cfg ~/printer_data/config/printer.cfg
cp ~/ACEPRO/config/printer_generic_macros.cfg ~/printer_data/config/printer_generic_macros.cfg
cp ~/ACEPRO/config/ace_KS1M.cfg ~/printer_data/config/ace_KS1M.cfg
cp ~/ACEPRO/config/ace_macros_generic.cfg ~/printer_data/config/ace_macros_generic.cfg
```

If you build your own `printer.cfg`, include the shared files in this order:
```ini
[include printer_generic_macros.cfg]
[include ace_KS1M.cfg]
# ace_KS1M.cfg includes ace_macros_generic.cfg for you
```

#### For Anycubic Kobra X (ALPHA)

> [!CAUTION]
> Read [Kobra X (KX) - alpha status](#kobra-x-kx---alpha-status) first. Needs
> the Kobra Klipper fork with its Kobra X modules in `~/klipper`.

```bash
./installer.sh --printer KX --components driver,generic,printer-config,ace-config
```

Then set `sensor_to_nozzle` and `topology` in
`~/printer_data/config/kx_multimaterial.cfg`. If you build your own
`printer.cfg`, include the files in this order:
```ini
[include printer_generic_macros.cfg]
[include kx_multimaterial.cfg]
[save_variables]
filename: ~/printer_data/config/saved_variables.cfg
[include ace_KX.cfg]
```

### Multi-Unit Configuration

For multiple ACE units, simply set `ace_count`:

```ini
[ace]
ace_count: 2    # Instance 0 (T0-T3) + Instance 1 (T4-T7)
baud: auto      # protocol-aware default (ACE1=115200, ACE2=230400)
feed_speed: 60
# ... rest of config shared by all instances
```

Each unit is automatically detected by USB topology and assigned:
- **Instance 0**: T0-T3 (first ACE connected)
- **Instance 1**: T4-T7 (second ACE connected)
- **Instance 2**: T8-T11 (third ACE connected)
- **Instance 3**: T12-T15 (fourth ACE connected)

Behind a printer-side tool changer with tools of its own (Kobra X direct
inlets) the numbering starts after those, see the Kobra X section.

**Multiple Instance Example:**
```ini
[ace]
ace_count: 4    # e.g. for four ACE units (16 tools total: T0-T15)
baud: auto
feed_speed: 60
retract_speed: 50
```

### Tool Index Assignment

Each ACE instance owns 4 tool slots. Tool indices are assigned sequentially based on instance number:

| Instance | Tools | Slots |
|----------|-------|-------|
| 0 | T0 – T3 | Slot 0–3 on the first ACE unit |
| 1 | T4 – T7 | Slot 0–3 on the second ACE unit |
| 2 | T8 – T11 | Slot 0–3 on the third ACE unit |
| N | T(N×4) – T(N×4+3) | Slot 0–3 on the Nth ACE unit |

The formula is: **Tool = Instance × 4 + LocalSlot**

Instance numbers are assigned by USB topology order (physical port position on the host). The first ACE detected becomes instance 0, the next becomes instance 1, etc. This is deterministic across reboots as long as you don't change which USB ports the ACE units are plugged into.

Use `ACE_GET_STATUS` to verify which instance maps to which physical unit after first setup.

### Protocol Selection (ACE1 / ACE2 / Mixed)

The driver supports two hardware protocols:
- **ACE1** (`ace1_json`): Original ACE Pro units — one dedicated USB port per unit, JSON-over-serial wire format, 115200 baud default.
- **ACE2** (`ace2_proto`): ACE 2 Pro units — multiple units share a single USB-to-RS485 adapter, protobuf wire format, 230400 baud default. Requires bus discovery and device-id assignment (handled automatically by the driver).

Protocol selection is configured via the `protocol` option in `[ace]`:

```ini
[ace]
# Auto-detect (default): assigns dedicated ACE1 ports to lower instance
# numbers, then falls back to ACE2 shared-bus for remaining instances.
protocol: auto

# Force all instances to ACE1:
# protocol: ace1

# Force all instances to ACE2:
# protocol: ace2
```

**Baud rate** is protocol-aware and normally does not need to be set explicitly:
- `baud: auto` (default) uses the baud of the protocol each instance resolves to: 115200 for ACE1, 230400 for ACE2 (also under `protocol: auto`)

You can still override baud explicitly (including per-instance) if needed:
```ini
baud: 115200           # same baud for all instances
baud: 115200,1:230400  # instance 1 uses 230400
```

**Mixed ACE1 + ACE2 setup (auto mode):**

If you have e.g. 2 original ACE Pro units and 1 ACE 2 Pro unit, `protocol: auto` will:
1. Detect ACE1-style USB ports and assign them to lower instance numbers (0, 1)
2. Detect the ACE2 USB-RS485 adapter and assign remaining instances (2) to ACE2

```ini
[ace]
ace_count: 3        # 2x ACE1 + 1x ACE2
protocol: auto      # auto-detect handles mixed hardware
# Instance 0: ACE1 (dedicated USB, 115200 baud)
# Instance 1: ACE1 (dedicated USB, 115200 baud)
# Instance 2: ACE2 (shared RS-485 bus, 230400 baud)
```

**Pure ACE2 setup:**
```ini
[ace]
ace_count: 2
protocol: ace2
# Both instances share one USB-RS485 adapter
# Bus discovery and device-id assignment happen automatically
```

**Protocol aliases:**
| Config value | Resolves to | Description |
|---|---|---|
| `auto` | auto-detect | Default; prefers ACE1 ports, falls back to ACE2 |
| `ace1` / `ace1_json` / `json` | `ace1_json` | Force ACE1 JSON protocol |
| `ace2` / `ace2_proto` / `proto` | `ace2_proto` | Force ACE2 protobuf protocol |

### Sensor Configuration

ACE supports both `filament_switch_sensor <name>` and `filament_tracker <name>` sections; the manager wraps trackers so they behave like standard runout helpers.

**Filament Runout Sensors:**
`filament_runout_sensor_name_nozzle` names the toolhead sensor (default `filament_runout_nozzle`).
`filament_runout_sensor_name_rdm` is optional and helps verify the filament has fully retracted to the hub.

`rdm_overshoot_length` is optional unload tuning (default 50mm): after RDM clears during callback-driven retract, ACE continues retracting by this extra distance before stop. It runs within the same retract command, timed at `retract_speed` (the ACE reports no position), so the ACE does not stop and re-engage its gears; only when that retract ends before the overshoot has run does the whole overshoot follow as a retract of its own.

```ini
[ace]
# Enable RDM (Return Module) sensor monitoring
filament_runout_sensor_name_rdm: filament_runout_rdm

# Enable nozzle/toolhead sensor monitoring
filament_runout_sensor_name_nozzle: filament_runout_nozzle
```

The RunoutMonitor component will pause printing if filament runs out during a job when these sensors are configured (detected by filament_runout_sensor_name_nozzle).

#### Understanding Sensor States

The filament runout sensors in Mainsail/Fluidd show different states depending on filament position:

- **"Runout Nozzle"** - Sensor at the toolhead (close to hotend)
- **"Runout Rdm"** - Sensor at the back of printer (after the 4-in-1 / 8-in-1 filament hub)

**Normal States:**

| Filament State | Runout Nozzle | Runout Rdm | Meaning |
|----------------|---------------|------------|---------|
| Fully unloaded | empty | empty | No filament in path - ready to load |
| Loaded to nozzle | **detected** | **detected** | Filament loaded from ACE into toolhead |

**Troubleshooting:**

- ⚠️ **Both show "detected" when fully unloaded?**
  - Sensors may have stuck/broken filament debris
  - Clean sensors before attempting load/unload operations
  - Use `ACE_DEBUG_SENSORS` to verify sensor states

- ⚠️ **"Detected" at nozzle but "empty" at RDM?**
  - Broken filament path (filament stuck at nozzle but path is broken)
  - System will **refuse to load** in this state to prevent jams
  - Manually retract stuck filament or use `ACE_CHANGE_TOOL TOOL=-1` to force unload

**Debug Command:**
```gcode
ACE_DEBUG_SENSORS  # Shows current state of all sensors
```

#### ACE Temperature Sensor (optional)

You can expose the ACE device temperature as a standard `temperature_sensor`:

```ini
[temperature_sensor ace_temp]
sensor_type: temperature_ace
ace_instance: 0   # Which ACE instance to read (default 0)
min_temp: 0
max_temp: 70
# Place these after your [ace] section so the ACE module registers the sensor factory first.

# Optional block to paste into your ACE configs (ace_K3.cfg / ace_KS1.cfg):
# [temperature_sensor ace_temp]
# sensor_type: temperature_ace
# ace_instance: 0
# min_temp: 0
# max_temp: 70
```

Link `extras/temperature_ace.py` into Klipper extras (see installation) and restart. Each sensor reads one ACE instance’s reported `temp` field.

### Other `[ace]` options worth knowing

The Kobra X options (`tool_changer`, `toolhead_strategy`, `toolhead_paths`, `filament_intake_sensor_name`, `intake_*`, `toolhead_load_retries`, `runout_reload_length`, `toolhead_clear_length`, `toolchange_homing_axes`) are explained where they are set, in `config/ace_KX.cfg`; ARCHITECTURE.md describes the load strategies behind them.

- `tangle_detection` / `tangle_pump_time` / `tangle_verify_time` / `tangle_pump_time_hard`: Enable ACE-side tangle detection (ACE 1 and ACE 2; **enabled by default in the shipped printer configs**, including a Mainsail/Fluidd dashboard slider — the bare code default is off for configs that don't set it). Reads the firmware-reported `cont_assist_time` field (ACE 2 reports milliseconds — normalized internally), so it only works while feed assist is active on the printing unit; it also runs inside the runout monitor loop and is therefore suspended whenever runout detection is (paused, toolchange, detection disabled). ACE 2's own firmware only detects blocked *commanded* feeds (slot LED flashes, `gear_err`); during printing it would pump against a tangle forever — hence host-side detection covers both generations.
  A spool running out **at the ACE** pumps exactly like a tangle ("nothing left to push" vs "can't push"), so the slot presence state decides the verdict instead of pausing blindly:
  - Slot reports **empty** → spool runout: the print keeps running on the remaining filament until the toolhead sensor triggers normal runout/endless-spool handling — no false tangle pause.
  - **ACE 2** (slot state follows its sensor live): a `tangle_pump_time` crossing (default 5.0 s, clamped to 3.0 — ACE 2's starved-runout retry cycles up to ~3.9 s, so lower values sit inside that band) with a non-empty slot **is** a tangle → pause immediately, ~5 s after onset.
  - **ACE 1** (slot state lags ~4 s behind the crossing): the crossing opens a `tangle_verify_time` verdict window (default 7.0 s); pumping reaching `tangle_pump_time_hard` (default 8.0 s, clamped to 6.5 — starved pumping is firmware-capped below it) or the window expiring with a non-empty slot pauses, ~8 s after onset.
  **Tip — printing without endless spool?** Set `tangle_verify_time: 0` to pause right at the threshold (~5 s) on ACE 1 too. The cost is an occasional early, tangle-labeled pause when a spool runs out at the ACE (only when its starved pumping happens to cross the threshold before the firmware gives up) — harmless without endless spool, since that runout pauses the print anyway; with endless spool **on**, keep the window, or false pauses will interrupt the silent automatic swap.
  Toggle live during a print with `ACE_TANGLE_DETECTION ENABLE=0/1` or the `TANGLE_DETECTION` slider — when the slider is configured it is the source of truth, the command keeps it in sync. To disable entirely: set `tangle_detection: False` and comment out the `[output_pin TANGLE_DETECTION]` block.
- `disconnect_pause_timeout`: Seconds the ACE feeding the **active tool** may be continuously disconnected mid-print before the print is paused (default -1 = auto: 30 s for ACE 1, 5 s for ACE 2). ACE 2 clamps the filament whenever it is not actively feeding, so a dead ACE 2 starves the extruder within seconds; ACE 1 lets the extruder drag filament through and usually recovers from brief connection blips on its own. Set 0 to disable the fast path (the reconnect-count instability supervision still applies). Per-instance overridable, e.g. `30,1:5`. Requires `ace_connection_supervision` (default on).
- `persistence_mode`: `deferred` (default) makes `set_and_save` defer disk writes until a safe `flush`; `immediate` writes to disk right away.
- `moonraker_lane_sync_unknown_material_*`: Control how placeholder/unknown materials are published to Orca’s lane data (`passthrough`/`empty`/`map` with marker and map-to settings; default `empty`).
- `rfid_temp_mode`: Which print temperature an RFID tag's extruder range gives a slot: `average` (default), `min` or `max`.

### OrcaSlicer Filament Sync (Moonraker Lane Data)

> **Requires the latest OrcaSlicer Beta build** with Moonraker `lane_data` support.

This driver continuously publishes per-slot inventory (filament type and color) to Moonraker’s `lane_data` namespace. OrcaSlicer reads this data and **automatically pre-fills filament type and color** for each tool — you no longer need to manually select spools in the slicer before slicing.

**What syncs:**
- ✅ Filament material/type (e.g. PLA, PETG, ABS)
- ✅ Filament color (RGB)
- ❌ Manufacturer name — not yet supported by OrcaSlicer

The sync is enabled by default and requires no extra configuration. To control how slots with unknown/unset materials appear in Orca, use the following options in your `[ace]` config section:

```ini
[ace]
# How to publish slots whose material is unknown/unset:
#   passthrough  → publish the raw value as-is
#   empty        → publish as empty slot (Orca treats it as unassigned, default)
#   map          → replace with a configured fallback material name
moonraker_lane_sync_unknown_material_mode: empty

# Comma-separated list of values considered "unknown" (case-insensitive)
moonraker_lane_sync_unknown_material_markers: ???,unknown,n/a,none

# Only used when mode=map: the material name to substitute
moonraker_lane_sync_unknown_material_map_to: PLA
```

**Typical setup (recommended):**
1. Enable RFID or manually label your spools with `ACE_SET_SLOT T=0 MATERIAL="PLA" COLOR=RED TEMP=210`
2. Open OrcaSlicer (latest Beta), connect to your printer via Moonraker
3. Filament type and color will auto-populate in the tool list

### Smart Bed Mesh Management

The provided printer configurations (`printer_K3.cfg` `printer_K3M.cfg` `printer_KS1.cfg` `printer_KS1M.cfg` `printer_KX.cfg`) include an optional option in the start macro (`G9111`) that features selective bed mesh handling to save time before every print.


**How it works:**
1. **Profile Lookup:** The macro reads the target bed temperature (e.g., 60°C) and looks for a saved bed mesh profile named exactly `BED_60`.
2. **Auto-Load:** If a profile matching the temperature exists, it loads it immediately, skipping the lengthy probing process.
3. **Adaptive Fallback:** If no matching profile exists, it automatically performs a fast Adaptive Bed Mesh (`BED_MESH_CALIBRATE PROFILE=adaptive ADAPTIVE=1`) covering only the actual print area.

**No Slicer Changes Required:** You do **not** need to modify your start G-code in your slicer to use this feature. Just create and save a bed mesh with the correct name, and the macro will handle the rest automatically.


### Per-Instance Configuration Overrides

Some configuration parameters can be overridden per ACE instance, allowing different settings for each ACE unit. This is useful when ACE units have different tube lengths or require different speeds.

**Overridable Parameters:**

The following parameters can be set globally (applies to all instances) or overridden per instance:

- `feed_speed` - Default feed speed (mm/s)
- `retract_speed` - Default retract speed (mm/s)
- `total_max_feeding_length` - Safety limit for feeding (mm)
- `toolchange_load_length` - Distance from ACE to splitter (mm)
- `incremental_feeding_length` - Retry feed length (mm)
- `incremental_feeding_speed` - Retry feed speed (mm/s)
- `heartbeat_interval` - Status check interval (seconds)
- `max_dryer_temperature` - Maximum dryer temp (°C)
- `disconnect_pause_timeout` - Disconnect time before a print pauses (seconds)
- `protocol` - `auto`, `ace1` or `ace2`
- `baud` - Serial baud (`auto` follows each instance's protocol)

**Configuration Syntax:**

Per-instance overrides use a comma-separated format with colon notation:

```ini
parameter: default_value                    # Simple: same value for all instances
parameter: default_value,instance:override  # Override specific instance(s)
parameter: 0:value0,1:value1,2:value2      # Explicit value for each instance
```

**Examples:**

**Example 1: Same configuration for all instances**
```ini
[ace]
ace_count: 3
feed_speed: 60
retract_speed: 50
# All 3 instances use feed_speed=60, retract_speed=50
```

**Example 2: Override specific instance(s)**
```ini
[ace]
ace_count: 3
feed_speed: 60,2:45       # Default 60 for instances 0,1; instance 2 uses 45
# Instance 0: 60 mm/s
# Instance 1: 60 mm/s
# Instance 2: 45 mm/s
```

**Example 3: Multiple overrides**
```ini
[ace]
ace_count: 4
toolchange_load_length: 2000,1:2500,3:1800
# Instance 0: 2000 (default)
# Instance 1: 2500 (override)
# Instance 2: 2000 (default)
# Instance 3: 1800 (override)
```

**Example 4: Explicit per-instance values (no default)**
```ini
[ace]
ace_count: 3
feed_speed: 0:60,1:55,2:50   # Each instance has explicit value
# Instance 0: 60 mm/s
# Instance 1: 55 mm/s
# Instance 2: 50 mm/s
```

**Example 5: Multiple parameters with overrides**
```ini
[ace]
ace_count: 2
feed_speed: 60,1:45                      # Instance 1 slower
retract_speed: 50,1:40                   # Instance 1 slower
toolchange_load_length: 2000,1:2500      # Instance 1 longer tube
total_max_feeding_length: 2600,1:3000    # Instance 1 higher limit
```

**Verification:**

Use `ACE_SHOW_INSTANCE_CONFIG` to verify resolved configuration:

```gcode
ACE_SHOW_INSTANCE_CONFIG           # Compare all instances
ACE_SHOW_INSTANCE_CONFIG INSTANCE=0  # Show specific instance
```

### Customization

To customize settings for your specific hardware:

1. Copy the appropriate config file for your printer
2. Modify parameters based on your:
   - Tube lengths between components
   - Desired feed/retract speeds
   - Sensor configuration
   - Printer-specific movement parameters
3. Use per-instance overrides if your ACE units have different characteristics
4. Test with help of the T0, T1, etc. toolchange console commands first before full print cycles

For detailed command examples with config parameters, see [example_cmds.txt](example_cmds.txt)


## 🎯 Commands Reference

**For complete command documentation with examples, see [example_cmds.txt](example_cmds.txt)**

This driver registers these G-code commands (plus the `T<n>` tool macros), organized by category:

A command that fails (`T<n>`, `ACE_CHANGE_TOOL`, `ACE_FEED`, `ACE_RETRACT`, `ACE_STOP_FEED`, `ACE_STOP_RETRACT`, `ACE_SET_SLOT`, ...) answers with a G-code error, so a macro calling it stops at that line. A start macro whose initial tool change fails therefore aborts the print instead of printing without filament.

### Tool Selection

| Command | Description |
|---------|-------------|
| `T0` - `Tn` | Change to tool (auto-registered based on `ace_count`) |
| `ACE_GET_CURRENT_INDEX` | Query currently loaded tool index, plus in-flight/unconfirmed toolchange target |
| `ACE_CHANGE_TOOL` | Execute tool change with validation: `TOOL=<n>`, or `TOOL=-1` to unload (`PARK=1`: only out of the hotend, parked at the toolhead intake) |

**Custom Tool Macro Support:**

ACE automatically detects if you have defined custom `[gcode_macro T<n>]` macros in your printer.cfg and will **not** auto-register those tools. This allows you to implement custom tool change logic for integrations like [Spoolman](https://github.com/Donkie/Spoolman).

**Example for Spoolman integration:**
```ini
# Custom T0 macro with Spoolman support
[gcode_macro T0]
gcode:
    # Set active spool in Spoolman
    SET_ACTIVE_SPOOL ID=1
    # Delegate to ACE for actual tool change
    ACE_CHANGE_TOOL TOOL=0
```

See commented examples in `ace_K3.cfg` and `ace_KS1.cfg` for reference.
(I don't use Spoolman, so this feature is not thoroughly tested.)

### Smart Operations (Recommended)

| Command | Description | Parameters |
|---------|-------------|------------|
| `ACE_SMART_UNLOAD` | Intelligent unload with coordinated retract + RDM-aware validation; when idle, puts the heater back to its previous target after success | `[TOOL=<index>]` (default: current tool) |
| `ACE_SMART_LOAD` | Load all non-empty slots to the verification sensor (RDM if configured, else toolhead) | - |
| `ACE_CHECK_TOOL` | One tool's spool to the toolhead sensor and back to its park; an error if it fails | `TOOL=` |
| `ACE_CHECK_PRINT_TOOLS` | Refuse the print when a tool its file uses has no usable ACE spool (`ready`, `preload` or `identifying`); first command of `G9111` on K3/K3M/KS1/KS1M, no motion | - |
| `ACE_FULL_UNLOAD` | Complete unload until slot sensor reports empty (active/non-active aware flow) | `[TOOL=<index>\|ALL]` (default: current tool) |
| `_ACE_HANDLE_PRINT_END` | End-of-print cleanup (disable runout, optionally unload) | `[CUT_TIP=1]` (1=unload+cut, 0=keep loaded) |

Behavior notes:
- `ACE_FULL_UNLOAD TOOL=<index>` uses two flows:
   - Active tool (currently loaded): toolhead prep + extruder retract + ACE retract.
   - Non-active tool: ACE-only retract (no heating/cut path).
- `ACE_FULL_UNLOAD TOOL=ALL` skips the currently loaded nozzle tool and processes other non-empty slots, so a bulk unload leaves the loaded toolhead alone. Every slot other than the current tool gets an ACE-only retract; the current tool, when its filament is not at the nozzle, gets the active-tool flow (heat, cut, extruder retract). To empty everything, unload the loaded tool first with `ACE_FULL_UNLOAD` (no `TOOL=`), then run `TOOL=ALL`. The KlipperScreen spool screen sends `TOOL=ALL` when Full Unload is pressed with no slot selected (after a confirmation).
- Only unloading the loaded tool itself clears `ace_current_index` (done inside `full_unload_slot`). Unloading any other slot, or `TOOL=ALL` with the nozzle tool skipped, leaves it untouched.

### Manual Feed/Retract Operations

| Command | Description | Parameters |
|---------|-------------|------------|
| `ACE_FEED` | Feed filament from slot | `T=<tool>` or `INSTANCE=<0-3> INDEX=<0-3>`, `LENGTH=<mm> [SPEED=<mm/s>]` |
| `ACE_RETRACT` | Retract filament to slot | `T=<tool>` or `INSTANCE=<0-3> INDEX=<0-3>`, `LENGTH=<mm> [SPEED=<mm/s>]` |
| `ACE_STOP_FEED` | Stop active feed operation | `T=<tool>` or `INSTANCE=<0-3> INDEX=<0-3>` |
| `ACE_STOP_RETRACT` | Stop active retract operation | `T=<tool>` or `INSTANCE=<0-3> INDEX=<0-3>` |
| `ACE_SET_FEED_SPEED` | Dynamically update feed speed | `T=<tool>` or `INSTANCE=<0-3> INDEX=<0-3>`, `SPEED=<mm/s>` |
| `ACE_SET_RETRACT_SPEED` | Dynamically update retract speed | `T=<tool>` or `INSTANCE=<0-3> INDEX=<0-3>`, `SPEED=<mm/s>` |

### Feed Assist Control

| Command | Description | Parameters |
|---------|-------------|------------|
| `ACE_ENABLE_FEED_ASSIST` | Enable auto-push on spool detection | `T=<tool>` or `INSTANCE=<0-3> INDEX=<0-3>` |
| `ACE_DISABLE_FEED_ASSIST` | Disable auto-push | `T=<tool>` or `INSTANCE=<0-3> INDEX=<0-3>` |

### Inventory Management

| Command | Description | Parameters |
|---------|-------------|------------|
| `ACE_SET_SLOT` | Set slot metadata | `T=<tool>` or `INSTANCE=<0-3> INDEX=<0-3>`, `COLOR=R,G,B MATERIAL=<name> TEMP=<°C>` |
| `ACE_SET_SLOT` | Mark slot empty | `T=<tool>` or `INSTANCE=<0-3> INDEX=<0-3>`, `EMPTY=1` |
| `ACE_QUERY_SLOTS` | Query all slots across instances | `[INSTANCE=<0-3>\|TOOL=<n>] [VERBOSE=1]` omit INSTANCE/TOOL for all |
| `ACE_SAVE_INVENTORY` | Persist inventory to saved_variables.cfg | `[INSTANCE=<0-3>]` (default 0) |
| `ACE_RESET_PERSISTENT_INVENTORY` | Clear all slot metadata | `[INSTANCE=<0-3>]` omit for all |

## 🧵 Spoolman Integration

This driver supports integration with [Spoolman](https://github.com/Donkie/Spoolman) to automatically track filament usage and metadata based on ACE RFID tags or manual assignments.

### Prerequisites
1. Spoolman must be installed and configured in your `moonraker.conf`.
2. `[save_variables]` must be defined in your printer configuration (standard in this repo).
3. Include the logic in your `printer.cfg` **before** the ACE config:
   `[include spoolman_logic.cfg]`

### How to use
The integration handles three ways of identifying spools:

* **Custom RFID Tags**: Write your Spoolman ID (integer) directly to a rewritable tag. The driver will load it automatically.
* **Original Anycubic Tags**: Since these are locked, use the UI to map the SKU to a Spoolman ID.
    * Use the macro: `MAP_SKU SKU="HPL17-103" ID=15`.
    * Mappings are saved permanently in `variables.cfg`.
* **Manual Assignment**: For spools without any RFID, lock a specific slot to an ID.
    * Use the macro: `SPOOLMAN_MANUAL_SLOT SLOT=1 ID=5`.
    * This lock remains active until the spool is removed from the slot.

*Note: The included T-macros (T0-T7) are pre-configured to trigger these Spoolman lookups automatically during tool changes.*

### RFID Inventory Sync

| Command | Description | Parameters |
|---------|-------------|------------|
| `ACE_ENABLE_RFID_SYNC` | Enable RFID-driven inventory updates | `[INSTANCE=<0-3>]` omit for all |
| `ACE_DISABLE_RFID_SYNC` | Disable RFID-driven inventory updates | `[INSTANCE=<0-3>]` omit for all |
| `ACE_RFID_SYNC_STATUS` | Show RFID sync enablement state | `[INSTANCE=<0-3>]` omit for all |

### Endless Spool Feature

| Command | Description | Parameters |
|---------|-------------|------------|
| `ACE_ENABLE_ENDLESS_SPOOL` | Enable automatic filament swap on runout | - |
| `ACE_DISABLE_ENDLESS_SPOOL` | Disable endless spool | - |
| `ACE_ENDLESS_SPOOL_STATUS` | Query endless spool status | - |
| `ACE_SET_ENDLESS_SPOOL_MODE` | Set match mode (exact, material, or next-ready) | `MODE=exact\|material\|next` |
| `ACE_GET_ENDLESS_SPOOL_MODE` | Query current match mode | - |


### Dryer Control

| Command | Description | Parameters |
|---------|-------------|------------|
| `ACE_START_DRYING` | Start filament dryer | `[INSTANCE=<0-3>] TEMP=<°C> [DURATION=<minutes>]` |
| `ACE_STOP_DRYING` | Stop dryer | `[INSTANCE=<0-3>]` |

### Configuration & Purge

| Command | Description | Parameters |
|---------|-------------|------------|
| `ACE_SET_PURGE_AMOUNT` | Override purge for next tool change | `PURGELENGTH=<mm> [PURGESPEED=<mm/min>] [INSTANCE=<0-3>]` |
| `ACE_RESET_ACTIVE_TOOLHEAD` | Reset feed assist on all instances, clear current and target tool (-1), filament position to bowden | - |
| `ACE_RESET` | As `ACE_RESET_ACTIVE_TOOLHEAD`, for a front end's Reset button. Refused during a toolchange or print (also paused), and while a path sensor or a tool changer's inlet switch shows filament | - |
| `ACE_TANGLE_DETECTION` | Toggle tangle detection live | `[ENABLE=0\|1]` omit to query |
| `_ACE_TANGLE_DISABLE_AND_RESUME` | Internal: tangle prompt button, disables tangle detection and resumes | - |
| `_ACE_MONITOR_EVENT` | Internal: runs a runout, tangle or dryer-resume event behind the G-code command running when it was detected | - |
| `_ACE_CONNECTION_PAUSE` | Internal: the connection-issue pause, queued the same way | - |

### System & Diagnostics

| Command | Description | Parameters |
|---------|-------------|------------|
| `ACE_GET_STATUS` | Query ACE hardware status | `[INSTANCE=<0-3>] [VERBOSE=1]` - omit INSTANCE for all, VERBOSE=1 for detailed output |
| `ACE_GET_CONNECTION_STATUS` | Query connection stability for all instances | - |
| `ACE_RECONNECT` | Manually reconnect serial | `[INSTANCE=<0-3>] [DELAY=5]` - omit INSTANCE for all, DELAY=reconnect delay in seconds |
| `ACE_RECOVER` | Same as `ACE_RECONNECT`, for a front end's Recover button | `[INSTANCE=<0-3>] [DELAY=5]` |
| `ACE_REDETECT` | Re-detect an instance mis-typed at startup (e.g. ACE2 adapter enumerated late) | - |
| `ACE_RESET_SHARED_BUS_BINDINGS` | Clear persisted ACE2 shared-bus bindings | `[RECONNECT=1\|0] [DELAY=2.0]` |
| `ACE_CLEANUP_STALE_VARS` | List stale ACE saved variables; delete them with `CONFIRM=1` | `[CONFIRM=1]` |
| `ACE_FLUSH` | Start writing pending saved-variable changes to disk | - |
| `ACE_DEBUG_SENSORS` | Print all sensor states | - |
| `ACE_DEBUG_STATE` | Print manager and instance state | - |
| `ACE_DEBUG` | Send raw debug request to hardware | `[INSTANCE=<0-3>] [METHOD=<name>] [PARAMS=<json>]` (defaults: instance 0, `get_status`) |
| `ACE_SHOW_INSTANCE_CONFIG` | Display resolved configuration | `[INSTANCE=<0-3>]` |
| `ACE_FIRMWARE_UPDATE` | Flash an ACE 2 box's firmware (dry run without `CONFIRM=1`) | `INSTANCE=<n> FILE=ACE2_V<x.y.z>_<YYYYMMDD>.bin [CONFIRM=1]` - see below |

#### ACE 2 firmware update

1. Upload the firmware image (for example `ACE2_V1.1.34_20260430.bin`) into
   the config directory with Mainsail's file manager. The name must keep
   Anycubic's pattern: the version sent to the box is read from it. Update
   packages (`.swu`) are not accepted; use the `.bin` inside.
2. Stop the box first: no print running or paused, feed assist off
   (`ACE_DISABLE_FEED_ASSIST`), box status `ready`.
3. `ACE_FIRMWARE_UPDATE INSTANCE=0 FILE=ACE2_V1.1.34_20260430.bin` checks the
   file and prints current and new version: nothing is sent.
4. Repeat with `CONFIRM=1`. Progress is printed in 10 % steps; about 1100
   chunks take a few minutes. Do not power off the box until the result line.

Results: `verified` (the box reports the new version), `unverified` (the image
was committed but the box did not report the new version; run `ACE_RECONNECT
INSTANCE=<n>` and check `ACE_GET_STATUS`), `failed` (aborted before the
commit; the box keeps its current firmware). Only ACE 2 boxes can be updated,
one at a time.

### Testing & Advanced

| Command | Description | Parameters |
|---------|-------------|------------|
| `ACE_DEBUG_INJECT_SENSOR_STATE` | Inject sensor state for testing (1 = filament present) | `TOOLHEAD=0\|1 RDM=0\|1` or `RESET=1` |
| `ACE_DEBUG_SET_CURRENT_INDEX` | Override saved current tool index (also clears the in-flight target) | `[TOOL=<n>]` omit/-1 for none |
| `ACE_DEBUG_SET_TARGET_INDEX` | Override saved in-flight toolchange target | `[TOOL=<n>]` omit/-1 for none |
| `ACE_DEBUG_SET_FILAMENT_STATE` | Override saved filament position (no motion) | `[STATE=bowden\|splitter\|toolhead\|nozzle]` omit to query |

**Command Parameter Resolution (slot commands):**
- **Priority 1**: `T=<tool>` (mapped to instance/slot)
- **Priority 2**: `INSTANCE=<n> INDEX=<n>` (both required)
- Neither given: the command fails with an error


### System Control

The ACE Pro switch in Mainsail (Miscellaneous section) enables or disables the system. The setting is **persistent**, so the next restart follows the last state of the switch.

## 📊 Inventory Management

Track filament materials, RGB colors, and temperatures for intelligent toolchanges and endless spool matching.

### RFID Automatic Sync

When a slot transitions to `ready` state and the ACE reports RFID tag data, the driver automatically:

1. **Reads RFID Data**: Material name, RGB color (0-255), temperature, diameter, brand, SKU, etc.
2. **Updates Inventory**: Copies RFID data to slot inventory
3. **Auto-Temperature**: Takes the tag's extruder temperature range, picked by `rfid_temp_mode` (`average` of min and max by default, or `min`/`max`). Only a tag without a range falls back to a per-material default, for example:
   - PLA → 200°C
   - PLA High Speed → 215°C
   - PETG → 235°C
   - ABS → 240°C
   - TPU → 210°C
4. **Persists State**: Saves to `saved_variables.cfg`
5. **UI Notification**: Emits `// {"instance":..., "slots":...}` for instant KlipperScreen refresh

**RFID Sync Control:**
```gcode
ACE_ENABLE_RFID_SYNC [INSTANCE=0]   # Enable auto-sync (per-instance or all)
ACE_DISABLE_RFID_SYNC [INSTANCE=0]  # Disable auto-sync
ACE_RFID_SYNC_STATUS [INSTANCE=0]   # Check sync status
```

**Black Color Handling**: RGB(0,0,0) from a tag's color list is accepted as valid black and overwrites manual values; an all-zero single `color` field is ignored.

**UI Behavior**: When RFID sync is enabled and a slot has an RFID spool, the KlipperScreen config dialog locks manual material/color changes to prevent conflicts.

### Non-RFID Spools (Manual Configuration)

When a spool **without an RFID tag** is inserted into an empty slot, the driver automatically applies default metadata to make the slot immediately usable:

- **Material**: `Unknown` - Clearly indicates unconfigured spool, won't match in endless spool "exact" or "material" modes
- **Color**: Black RGB(0, 0, 0) - Default empty slot color
- **Temperature**: 0°C - Not set; configure it before use

⚠️ **Important**: It's your responsibility to configure the correct material and temperature for non-RFID spools before use!

**Manual Configuration:**
```gcode
# Set slot with RGB color values
ACE_SET_SLOT T=0 MATERIAL=PLA COLOR=255,0,0 TEMP=210

# Or use named colors
ACE_SET_SLOT T=0 MATERIAL=PETG COLOR=BLUE TEMP=240
```

**Named Colors**: BLACK, BLUE, BLUEISH, CYAN, DARK_GRAY, DARK_YELLOW, GRAY, GREEN, GREENISH, LIGHT_GRAY, MAGENTA, ORANGE, RED, REDISH, YELLOW, WHITE, ORCA

**Metadata Restoration**: If a spool runs out or is removed while printing or paused and is reinserted, its saved metadata (color, material, temp) is restored instead of applying defaults.

For detailed inventory examples, see [example_cmds.txt](example_cmds.txt#inventory-management).

### Set Slot Information

```gcode
# Set slot with filament
ACE_SET_SLOT INSTANCE=0 INDEX=0 COLOR=255,0,0 MATERIAL=PLA TEMP=210

# Set multiple slots
ACE_SET_SLOT INSTANCE=0 INDEX=1 COLOR=0,255,0 MATERIAL=PETG TEMP=240
ACE_SET_SLOT INSTANCE=1 INDEX=0 COLOR=255,0,0 MATERIAL=PLA TEMP=210

# Mark slot as empty
ACE_SET_SLOT INSTANCE=0 INDEX=3 EMPTY=1
```

### Query Inventory

```gcode
# Query all instances
ACE_QUERY_SLOTS

# Query specific instance
ACE_QUERY_SLOTS INSTANCE=0

# Verbose mode (shows all RFID fields)
ACE_QUERY_SLOTS VERBOSE=1
```

**Display Format:**
```
=== ACE Instance 0 Slots ===
[#] T# | Status | RFID     | SKU          | Brand        | Material        | Color            |   Temp | Extruder     | Bed
-------+--------+----------+--------------+--------------+-----------------+------------------+--------+--------------+------------
[0] T0 | -----  | ----     | ---          | ---          | Empty           | RGB(0,0,0)       |    0°C | ---          | ---
[1] T1 | ready  | RFID     | AHPLBK-101   | Anycubic     | PLA             | RGB(255,255,255) |  210°C | 190-230°C    | 50-60°C
[2] T2 | ready  | ----     | ---          | ---          | PETG            | RGB(0,0,255)     |  240°C | ---          | ---
[3] T3 | ready  | RFID     | AHPLBK-101   | Anycubic     | PLA             | RGB(255,0,0)     |  210°C | 190-230°C    | 50-60°C
```

A loaded slot without a material shows `???`.



### Empty Slot Data Retention & Auto-Restore

When a slot becomes empty during a print (runout, spool removed while printing or paused), the driver preserves core metadata. `ACE_SET_SLOT ... EMPTY=1`, or a spool removed while not printing, resets the slot to empty defaults instead.

**Preserved Data:**
- ✅ **RGB Color** - Full RGB(r,g,b) values retained
- ✅ **Material** - Material name (PLA, PETG, etc.)
- ✅ **Temperature** - Print temperature in °C

**Cleared Data:**
- ❌ **RFID Flag** - Set to `False` (no tag physically present)
- ❌ **Extended RFID Fields** - `extruder_temp`, `hotbed_temp`, `diameter`, `sku`, `brand`, etc.

**Why This Matters:**

1. **Auto-Restore**: If you reinsert the same spool, the slot automatically restores to `ready` with its previous RGB color, material, and temperature settings.

2. **Endless Spool Matching**: Preserved metadata enables endless spool to match based on the previous spool's material/color, even after it runs out.


**Example Workflow:**
```
1. Load red PLA spool → Slot 0: status=ready, material=PLA, color=RGB(255,0,0), temp=210°C
2. Runout detected while printing → Slot 0: status=empty (color/material/temp preserved)
3. Insert new spool:
   a) IF RFID present → All fields updated from RFID tag
   b) IF NO RFID → Restores to ready with RGB(255,0,0), PLA, 210°C
4. Endless spool can now match based on preserved metadata
```

## 🔗 Connection Supervision

Monitors ACE connection stability and automatically pauses prints if connection becomes unstable.

### How It Works

1. **Reconnect Tracking** → Each connection loss and each failed connection attempt is timestamped
2. **Health Monitoring** → Connection status checked every 2 seconds (low overhead)
3. **Instability Detection** → If 4+ reconnects occur within 3 minutes, connection is flagged as unstable
4. **During Print** → If the unstable ACE feeds the loaded tool, the print is paused and a dialog asks the user to fix the issue. The pause is queued (`_ACE_CONNECTION_PAUSE`) behind the G-code command running at the time and dropped if the print is no longer printing by then (a cancel in progress finishes first). A paused print only gets the dialog
5. **Otherwise** → Informational dialog shown (no pause): when idle, or when the print runs on another unit's tool or a printer tool changer's own tool
6. **Recovery** → Dialog auto-closes when connection stabilizes (connected for 30+ seconds)

### Retry Backoff

Failed connection attempts use exponential backoff to avoid log spam:
- **Pattern**: 5s → 7.5s → 11.25s → 16.9s → 25.3s → 5s (factor 1.5, cyclic; it starts over instead of reaching 30s; the log rounds to whole seconds)
- Once the ACE's USB location is known the floor is 1s instead of 5s
- Backoff resets to the floor after a successful connection

### Configuration

Connection supervision is **enabled by default** and checks every 2 seconds. To disable:

```ini
[ace]
ace_connection_supervision: False
```
### Feed Assist Restoration

When ACE reconnects (after power cycle or USB disconnect), feed assist is automatically restored if it was previously enabled. The restoration is **deferred until after the first successful heartbeat** to ensure the connection is stable before sending commands. This prevents "No response" errors during initial connection negotiation.

```gcode
# Log sequence during reconnection:
# ACE[0]: Connected - will restore feed assist on slot 2 after heartbeat
# ... (heartbeat succeeds) ...
# ACE[0]: Restoring feed assist on slot 2
# ACE[0]: Feed assist restored on slot 2
```

Feed assist also pauses while the printer is idle. When Klipper's `[idle_timeout]` fires, the loaded tool's assist is stopped, so the ACE motor does not keep pushing a standing filament. The next toolhead activity (`idle_timeout` back to Printing) re-enables it, provided the same tool is still loaded; a tool change in between arms the new tool's assist itself. To keep the assist running while idle, set `feed_assist_off_when_idle: False` in `[ace]`.

To disable automatic feed assist restoration:

```ini
[ace]
feed_assist_active_after_ace_connect: False
```

### Emergency Stop / Klipper Shutdown

A Klipper shutdown (`M112`, the emergency stop button of Mainsail/Fluidd/KlipperScreen, or a fatal MCU error) halts every Klipper MCU, but the ACE is a separate USB device and is not halted by it. On `klippy:shutdown` the driver therefore asks every connected ACE to stop:

- the active **feed assist** (and forgets it, so it is **not** restored on the reconnect that follows `FIRMWARE_RESTART` — the next tool selection re-enables it as usual);
- any **feed or retract** the ACE reports as running;
- the **dryer**, only if `stop_dryer_on_shutdown: True`.

The stop requests are queued with high priority without waiting for the ACE (G-code is not available in shutdown state). The log shows e.g. `ACE[0]: Shutdown - stopping feed assist on slot 0`.

```ini
[ace]
stop_ace_on_shutdown: True      # default; False = previous behaviour (ACE keeps running)
stop_dryer_on_shutdown: False   # default; True = also stop a running dryer
```

### Status Command

```gcode
ACE_GET_CONNECTION_STATUS

# Example output (per instance: state, port, then three supervision layers):
# === ACE Connection Status ===
# ACE[0]: Connected (stable) (port=/dev/ttyACM0, usb=1-1.2)
#   ├─ Layer 1 - Serial Health: healthy (enabled) - 0/15 timeouts, 0/15 unsolicited (last 30s)
#   ├─ Layer 2 - Backoff: current=1.0s (reset on next failure), 0 failures (last 180s)
#   └─ Layer 3 - Manager: stable
```
### Troubleshooting Connection Issues

If you see the connection issue dialog during a print, follow these steps:

1. **Check Physical Connections**
   - Verify USB cable is securely connected to both ACE and Raspberry Pi
   - Try a different USB port if available
   - Check if USB cable is damaged or too long (use high-quality cable ≤ 1m)

2. **Power Cycle ACE Unit**
   - Turn off ACE power switch
   - Wait 10 seconds
   - Turn ACE power back on
   - Wait for ACE to fully boot (LEDs stabilize)

3. **Verify Connection Status**
   ```gcode
   ACE_GET_CONNECTION_STATUS
   
   # Look for "Connected (stable)" - this means good to continue:
   # ACE[0]: Connected (stable) (port=..., usb=...)
   
   # If you see "stabilizing" or reconnects, wait 30 seconds and check again:
   # ACE[0]: Connected (stabilizing, 23s) (port=..., usb=...)  ← WAIT
   #   └─ Layer 3 - Manager: stabilizing (23s/30s)
   ```

4. **When to Resume**
   - ✅ **Safe to resume**: `Connected (stable)` with 0 reconnects
   - ⚠️ **Wait**: `Connected (stabilizing, XXs)` - check again after 30 seconds
   - ❌ **Not ready**: `Disconnected` or high reconnect count - repeat steps 1-2

5. **Repeat if Necessary**
   - Try steps 1-4 multiple times (2-3 attempts) before canceling print
   - Connection may stabilize after a few minutes
   - If problem persists after 3 attempts, consider canceling the print and investigating

6. **Resume or Cancel**
   - Once connection shows `stable`, dismiss the dialog and run: `RESUME`
   - If unable to stabilize after multiple attempts: `CANCEL_PRINT`

**Tip**: Keep the console/Mainsail terminal open to monitor connection status messages in real-time.
### Persistent USB Issues?

If you're experiencing **repeated USB disconnections** that you didn't have before enabling connection supervision:

1. **Disable Connection Supervision**
   ```ini
   [ace]
   ace_connection_supervision: False
   ```
   Then restart Klipper: `sudo systemctl restart klipper`

2. **Check current usage**
   - Ensure Raspberry Pi power supply provides sufficient current (3A+ recommended)
   - Check if other USB devices are drawing significant power

3. **USB Cable Quality**
   - Use high-quality USB cables (≤ 1m length)
   - Avoid USB hubs with poor power delivery
   - Try different USB ports on the Raspberry Pi

## 🔄 Endless Spool Feature

Automatically switches to a matching spool when filament runs out, enabling continuous multi-day prints.

📖 **For complete endless spool documentation, see [ARCHITECTURE.md - EndlessSpool Section](ARCHITECTURE.md#3-endless-spool-endless_spoolpy)**

### How It Works

1. **Runout Detected** → Toolhead sensor detects filament absence
2. **Material Matching** → Searches all slots for a compatible replacement
  - **Match Mode "exact"**: Material **and** color must match
  - **Match Mode "material"**: Material must match, color is ignored
  - **Match Mode "next"**: First **ready** spool in round-robin order, ignoring material/color
3. **Automatic Swap** → Marks old slot empty, changes to matching tool
4. **Resume Print** → Continues printing without user intervention (or pauses if no match)

### Enable/Disable

```gcode
# Enable endless spool (global setting)
ACE_ENABLE_ENDLESS_SPOOL

# Disable endless spool
ACE_DISABLE_ENDLESS_SPOOL

# Check status
ACE_ENDLESS_SPOOL_STATUS

# Set search mode (global)
ACE_SET_ENDLESS_SPOOL_MODE MODE=exact      # Match material AND color (default)
ACE_SET_ENDLESS_SPOOL_MODE MODE=material   # Match material only
ACE_SET_ENDLESS_SPOOL_MODE MODE=next       # Take the next ready slot (ignores material/color)

# Query current mode
ACE_GET_ENDLESS_SPOOL_MODE
```

Panels and Moonraker clients can read the spool a runout would switch to
from the `ace_state` printer object: `endless_spool_next_tool` (-1 when
endless spool is off, nothing matches or a toolchange is running).

```bash
curl 'http://<printer>:7125/printer/objects/query?ace_state=endless_spool_next_tool'
```

### Match Mode Examples

**Exact Mode** (Match Material AND RGB Color):
- T0 runs out: material=PLA, color=RGB(255,0,0)
- Searches for: material=PLA **AND** RGB(255,0,0)
- ✅ Matches: T4 with PLA RGB(255,0,0)
- ❌ Skips: T1 with PLA RGB(0,0,255) - color doesn't match
- ❌ Skips: T2 with PETG RGB(255,0,0) - material doesn't match

**Material Mode** (Match Material Only, Ignore RGB):
- T0 runs out: material=PLA, color=RGB(255,0,0)
- Searches for: material=PLA (any RGB color)
- ✅ Matches: T1 with PLA RGB(0,0,255) - color ignored
- ✅ Matches: T4 with PLA RGB(255,255,0) - color ignored
- ❌ Skips: T2 with PETG - material doesn't match

**Next Mode** (Take Next Ready, Ignore Material and RGB):
- T0 runs out
- Searches for: Next `ready` slot in round-robin order (T1→T2→...→T15→T0)
- ✅ Matches: First ready slot found, regardless of material/color
- ❌ Skips: Empty slots (`status=empty`)

### Behavior

- **Match Found**: Automatic tool change, print continues
- **No Match**: Print pauses, user notification with RESUME/CANCEL buttons
- **Search Order**: Starts at the next tool index and wraps around; `next` mode still requires slot status `ready`.
- **Swap Attempts**: Up to 3 candidates; a failed load is unloaded and the next match is tried

### Requirements

- **Exact Mode**: Requires both material name and RGB color values in inventory
- **Material Mode**: Requires material name (RGB ignored)
- **Next Mode**: Only requires `status=ready` (material/RGB ignored)
- Material matching is **case-insensitive** and **whitespace-trimmed**
- RGB color matching uses exact integer comparison (R, G, B must all match)
- Only slots with `status=ready` are considered for swapping in all modes
- Empty slots (`status=empty`) are always skipped, even if metadata is preserved

### ⚠️ Safety: Unknown Material Handling

**Unknown materials will NEVER match each other for safety:**
- Non-RFID spools default to material="Unknown"
- Even if two slots both say "Unknown", they will **NOT** match
- **Reason**: "Unknown" means we don't know the actual material - they could be PLA, PETG, ABS, TPU, etc.
- Automatic swapping between unknown materials could cause:
  - ❌ Wrong temperature (PLA→PETG = 210°C→240°C mismatch)
  - ❌ Incompatible materials mixing in hotend
  - ❌ Print failure or nozzle clogs

**Solution**: Always label non-RFID spools with proper material names using `ACE_SET_SLOT`:
```gcode
# Set material explicitly for non-RFID spools
ACE_SET_SLOT T=0 MATERIAL="PLA" COLOR=RED TEMP=210
ACE_SET_SLOT T=4 MATERIAL="PLA" COLOR=BLUE TEMP=210

# Now endless spool can safely match PLA→PLA
```

**Tip**: Use `ACE_QUERY_SLOTS` to verify all spools have proper material labels before starting prints that rely on endless spool.

### Persistent Storage

All inventory and state is automatically saved to `saved_variables.cfg`:
- Slot metadata (material, color, temp, status)
- Current tool index (`ace_current_index`)
- In-flight toolchange target (`ace_target_index`, -1 when none)
- Filament position (splitter, bowden, toolhead, nozzle)
- Endless spool enabled state
- Match mode configuration

📖 **See [ARCHITECTURE.md - Runout Detection Flow](ARCHITECTURE.md#runout-detection-flow) for detailed sequence diagram**

## ⚠️ Error Recovery & Toolchange Failure Handling

ACE Pro includes error handling for toolchange failures with interactive recovery dialogs.

### Toolchange Failure Dialog

When a tool change fails (e.g., filament loading issue, sensor timeout, path blocked), ACE automatically:

1. **Pauses the print** (if printing)
2. **Shows an interactive dialog** with the error details
3. **Provides recovery options:**
   - **Retry T<n>** - Retry the failed toolchange
   - **Extrude 100mm** - Manually push filament through (useful for clearing blockages)
   - **Retract 100mm** - Manually pull filament back (useful for clearing jams)
   - **Resume** (during print) - Continue printing once tool is loaded
   - **Cancel Print** (during print) - Abort the print job
   - **Continue** (not printing) - Dismiss dialog and continue

Behind a printer-side tool changer that owns `T<n>` (`register_tool_macros:
False`, Kobra X) the failure is reported to it as an error instead; it holds
the print and offers its own retry.

**If not printing:** Extruder heater is automatically turned off for safety.
If printing, the idle time of the printer in PAUSE mode (before shutting down) is extended to a couple of hours to survive overnight pauses.
Heatbed is left ON, but nozzle temp is reduced in PAUSE mode, so resuming / retry toolchange can take few minutes until the nozzle reaches print temperature again.
### Recommended Recovery Procedure

When a toolchange fails:

1. **Check the filament path is clear:**
   - Use `ACE_DEBUG_SENSORS` to verify sensor states
   - Ensure toolhead sensor shows CLEAR (no filament blocking)
   - Check RDM sensor is also CLEAR (if available)
   - Look for physical obstructions (tangled filament, jam at splitter, etc.)

2. **Clear any obstructions:**
   - If path is blocked, use **"Retract 100mm"** button to pull back filament
   - Manually remove any tangled or jammed filament
   - Check that splitter/bowden tube is not clogged

3. **Retry the toolchange:**
   - Press **"Retry T<n>"** button to reattempt loading the tool
   - May need multiple retry attempts depending on issue
   - Each retry will re-run the full load sequence

4. **Verify filament extrusion:**
   - Once tool loads successfully, filament should come out of the hotend by priming operation. You can also use **"Extrude 100mm"** to verify filament is flowing
   - Check that filament is actually coming out of the nozzle
   - Ensure consistent extrusion before resuming print

5. **Resume print:**
   - Only press **"Resume"** when you've confirmed:
     - Tool is fully loaded to nozzle
     - Filament is extruding properly
     - No obstructions remain in path
   - Print will continue from pause point

### Unconfirmed Toolchange Recovery

`ace_target_index` holds the tool of an in-flight or failed toolchange attempt
(-1 = none), separate from `ace_current_index` (last confirmed loaded tool).

- `ACE_GET_CURRENT_INDEX` reports both indices.
- KlipperScreen shows `"ACE: Toolchange to T<n> unconfirmed"` when set.
- RESUME reloads `ace_target_index` instead of `ace_current_index` when they differ.
- `ACE_DEBUG_SET_TARGET_INDEX TOOL=<n>` (or `TOOL=-1`) sets it manually.


## 🧪 Testing

### Debug Commands

```gcode
ACE_DEBUG_SENSORS                   # Print all sensor states (toolhead, RDM, path-free)
ACE_DEBUG_STATE                     # Print manager state (tool mapping, filament position)
ACE_GET_STATUS INSTANCE=0           # Query ACE hardware status (compact JSON)
ACE_GET_STATUS INSTANCE=0 VERBOSE=1 # Query ACE hardware (detailed, all fields)
ACE_QUERY_SLOTS                     # Check inventory (all instances)
ACE_QUERY_SLOTS INSTANCE=0          # Check inventory (instance 0 only)
ACE_SHOW_INSTANCE_CONFIG            # Display resolved configuration
```

### Sensor Validation

For testing sensor functionality — do not use if you don't know what you are doing:

```gcode
# Manual sensor state injection (for testing)
ACE_DEBUG_INJECT_SENSOR_STATE TOOLHEAD=0         # Toolhead sensor reads empty (runout)
ACE_DEBUG_INJECT_SENSOR_STATE TOOLHEAD=1 RDM=1   # Both sensors read filament present
ACE_DEBUG_INJECT_SENSOR_STATE RESET=1             # Use real sensors again
```


## 🖥️ KlipperScreen Integration (Optional)

KlipperScreen ships with a dedicated ACE Pro panel. The panel stays usable on small touch screens and mirrors the driver features:
- **Endless spool + match mode**: Toggle endless spool for all instances and pick match mode (exact/material/next). Match mode selection is disabled while endless spool is off.
- **Instance cycling**: A shuffle button cycles ACE instances and shows the active one (e.g., "ACE 1 (2 of 3)").
- **Refresh & utilities**: A refresh button pulls inventory + active tool; a Utilities button opens feed/retract controls.
- **Slots UI**: Gear button runs load/unload; tapping a slot opens config. RFID-tagged slots display “(RFID)”. If RFID sync is enabled and a slot has an RFID tag, material/color editing is locked. Saving requires a material and temperature; whether a slot is empty is the ACE's to report, not a material to pick. The Load and Unload dialogs also offer **Force Unload** (`ACE_SMART_UNLOAD TOOL=<n>`), for a filament the driver lost track of. Slot taps wait for the first status reply, which carries the printer's tool numbering. Material picks auto-fill a default temperature; color picker offers sliders and presets.
- **Utilities panel**: Tool selector disables empty slots. Actions include feed/retract with keypad amount, stop feed/retract, smart load all, smart unload (optional tool), full unload (selected tool), feed-assist on/off, RFID sync on/off, and ACE reconnect.
- **Small screens**: Landscape screens narrower than the full control row (480x320) get the same controls with shorter labels.
- **Dryer control**: Per-instance controls with temp slider (25–55°C, default 45°C) and duration slider (30–480 min, default 240). Buttons: start/stop per instance, toggle current instance, start all dryers, stop all dryers.

### Panel Screenshots

**Main ACE Pro Panel**

![KlipperScreen Main Panel](/img/ks_main_ace_pro.png)

The main panel shows all configured tools with their colors, materials, and temperatures. Toggle endless spool and match mode directly from the interface.

**Tool Configuration**

![Spool Configuration](/img/ks_spool_config.png)

Configure each tool slot by setting material, color, and printing temperature.

**Material Selection**

![Material Selection](/img/ks_material_selection.png)

Choose from predefined materials (PLA, PETG, ABS, etc.)

**Color Picker**

![Color Picker](/img/ks_color_picker.png)

RGB color picker with preset color buttons for quick selection. Color is used for endless spool matching.

**Spool Load/Unload Operations**

![Spool Load/Unload](/img/ks_spool_load_unload.png)

Manual operations including Smart Unload, Smart Load All, Full Unload, and Feed Assist control.

**Dryer Control**

![Dryer Control](/img/ks_dryer.png)

Set target temperature and duration for the ACE Pro's built-in filament dryer. Control individual ACE units or start all dryers simultaneously.

### Prerequisites

- **KlipperScreen** must be installed and running
- This panel is **optional** — ACE Pro functions via klipper console commands regardless

### Installation

1. **Verify KlipperScreen is installed:**
   ```bash
   # Check if KlipperScreen directory exists
   ls -la ~/KlipperScreen/panels/
   ```

2. **Link the ACE Pro panel into KlipperScreen:**
   ```bash
   # Create symlink to the panel file
   ln -sf ~/ACEPRO/KlipperScreen/acepro.py ~/KlipperScreen/panels/acepro.py
   ```

3. **Add the panel to KlipperScreen menus (idle + printing):**
   ```ini
   [menu __main acepro]
   name: ACE Pro
   icon: settings
   panel: acepro

   [menu __print acepro]
   name: ACE Pro
   icon: settings
   panel: acepro
   ```
   Add these to `~/printer_data/config/KlipperScreen.conf`. The `__print` entry keeps the panel visible during a job.
   Also set `font_size = small` in its `[main]` section, and apply the matching `patches/ace_global_subscription*.patch` to `~/KlipperScreen` (`patch -p1`) so KlipperScreen subscribes to the ACE objects.

4. **Restart KlipperScreen service:**
   ```bash
   # Restart the KlipperScreen service
   sudo systemctl restart KlipperScreen
   
   # Or if using supervisor (check your setup)
   sudo supervisorctl restart klipperscreen
   ```

5. **Verify installation:**
   - Open KlipperScreen
   - Look for "ACE Pro" panel in the menu
   - Panel should appear with inventory slots and controls

### Panel Features

**Inventory Management:**
- View all loaded materials and colors
- Set material/color/temperature for each slot
- Persist inventory to `saved_variables.cfg`

**Tool Control:**
- Quick tool selection (T0-T15)
- View current active tool
- Manual feed/retract operations

**Endless Spool:**
- Toggle endless spool on/off
- Set match mode (exact material+color, material only, or next ready)
- View current endless spool status

**Dryer Control:**
- Start/stop filament dryer
- Set temperature and duration

## 🔌 Hardware Setup

### Sensor Installation (Required)

1. **Toolhead Sensor**: Before hotend entry (runout detection)
2. **RDM Sensor** (optional): At splitter/return module (path validation, unload verification)
3. **Wiring**: Connect to configured pins with proper pullup/pulldown

### USB Connection

- Connect ACE Pro unit(s) to host computer via USB
- Driver auto-detects by USB topology (consistent ordering)
- For multiple units: daisy-chain via ACE rear USB ports

### Splitter Configuration

Use an N-in-1 splitter matching your total tool count:
- 1 ACE (4 tools) → 4-in-1 splitter
- 2 ACE (8 tools) → 8-in-1 splitter
- 3 ACE (12 tools) → 12-in-1 splitter




## 📜 Credits

This project builds upon excellent prior work:

- **[ACEPROSV08](https://github.com/szkrisz/ACEPROSV08)** - ACEPRO SV08 driver implementation (szkrisz)
- **[ACEResearch](https://github.com/printers-for-people/ACEResearch)** - Original ACE Pro research
- **[DuckACE](https://github.com/utkabobr/DuckACE)** - Base driver implementation

Special thanks to the Klipper community and all contributors!

## 📄 License

This project is licensed under the same terms as the original projects it's based on.

---
