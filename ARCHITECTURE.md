# ACE Pro Architecture Overview

## System Overview

The ACE Pro is a multi-material filament management system for Klipper-based 3D printers. This implementation supports both ACE Pro (Gen1, JSON protocol) and ACE 2 Pro (Gen2, protobuf protocol) units, including mixed configurations.

## Module Index

```
extras/ace/
├── __init__.py             # Module initialization
├── manager.py              # AceManager — orchestrates all instances, shared transport,
│                           #   ACE2 bus discovery, sensor management, tool changes
├── instance.py             # AceInstance — per-unit state, feed/retract, inventory, RFID
├── protocol.py             # Protocol base — AceProtocolAdapter abstract class,
│                           #   command specs (AceCommandSpec/AceTransportSpec),
│                           #   resolve_protocol_name(), shared request builders
├── protocol_ace1.py        # AceJsonProtocolAdapter — JSON frame codec for ACE1 units
├── protocol_ace2.py        # AceProtoProtocolAdapter — protobuf frame codec for ACE2,
│                           #   ACE2_COMMAND_CATALOG (name/code/tier/message types), response decoders
├── ace2_bus.py             # ACE2 shared-bus session — UID discovery, device-id binding,
│                           #   deterministic assignment planning
├── ace2_ota.py             # ACE2 firmware update: image checks, chunk plan,
│                           #   transport-free IAP state machine (Ace2FirmwareUpdater)
├── serial_manager.py       # Serial transport — connect/reconnect, frame I/O, sliding-
│                           #   window request queue, heartbeat, CRC, timeout tracking
├── endless_spool.py        # Automatic filament switching on runout
├── runout_monitor.py       # Filament runout & tangle detection during printing
├── monitor_events.py       # Runout/tangle/dry-resume handling queued as a G-code command
├── connection_pause.py     # Connection-issue pause queued as a G-code command
├── commands.py             # G-code command handlers (transport-agnostic)
├── config.py               # Configuration constants, tool mapping, per-instance overrides
├── persistent_state.py     # Deferred-flush saved_variables wrapper
├── moonraker_lane_sync.py  # OrcaSlicer lane_data sync via Moonraker DB
├── idle_assist.py          # Feed assist off on idle_timeout:idle, back on printing
├── intake_gated.py         # toolhead_strategy intake_gated load/unload transfer
├── rollback_assist.py      # ACE2 follows an extruder-only retract (rollback assist)
├── tool_base.py            # Printer-side tool changer queries: tool base, RDM in path
├── print_tools.py          # Tools a G-code file uses (slicer summary, else T lines) vs usable ACE slots
└── version.py              # Driver git version for klippy.log

extras/temperature_ace.py   # sensor_type: temperature_ace - ACE device temperature as a temperature_sensor
extras/virtual_pins.py      # [virtual_pins] (third-party): virtual_pin: chip behind the ACE_Pro / TANGLE_DETECTION output pins
ace_status_integration/     # Moonraker component (/server/ace/status, /slots, /command)
                            #   and the ace.html web dashboard, served by the UI's web server
```

## High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         Klipper Printer                         │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │                      AceManager                            │ │
│  │  - Coordinates multiple ACE instances                      │ │
│  │  - Manages global filament position state                  │ │
│  │  - Handles runout detection & monitoring                   │ │
│  │  │  Sensors: toolhead_sensor, return_module                │ │
│  │  - Orchestrates tool changes (T0-Tn)                       │ │
│  └──┬────────────────────────────────────────────┬────────────┘ │
│     │                                            │              │
│     ▼                                            ▼              │
│  ┌──────────────────────┐            ┌──────────────────────┐   │
│  │   AceInstance[0]     │            │   AceInstance[1]     │   │
│  │   Tools: T0-T3       │            │   Tools: T4-T7       │   │
│  │   ┌────────────────┐ │            │   ┌────────────────┐ │   │
│  │   │ Slot 0: PLA    │ │            │   │ Slot 0: PETG   │ │   │
│  │   │ Slot 1: ABS    │ │            │   │ Slot 1: PLA    │ │   │
│  │   │ Slot 2: PETG   │ │            │   │ Slot 2: PLA    │ │   │
│  │   │ Slot 3: Empty  │ │            │   │ Slot 3: Nylon  │ │   │
│  │   └────────────────┘ │            │   └────────────────┘ │   │
│  │ ACE1: /dev/ttyACM0   |            │ ACE1: /dev/ttyACM1   │   │
│  │ (or ACE2 shared bus) |            │ (or ACE2 shared bus) │   │
│  └──────────────────────┘            └──────────────────────┘   │
│                                                                 │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │              EndlessSpool Handler                         │  │
│  │  - Material/color (or "next") matching for runout swaps   │  │
│  │  - Executes automatic tool swap when triggered            │  │
│  │  - No sensor polling (RunoutMonitor handles detection)    │  │
│  └───────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

## Core Components

### 1. AceManager (`manager.py`)

**Primary Responsibilities:**
- One AceManager orchestrates all ACE instances
- **Tool Mapping**: Maps global tool indices (T0-T<n>) to instance/slot pairs
  - Instance 0: T0-T3 (slots 0-3)
  - Instance 1: T4-T7 (slots 0-3)
  - Instance 2: T8-T11 (slots 0-3)
  - Instance 3: T12-T15 (slots 0-3)
  - Instance N: ...
  - All shifted by the tool base when a printer-side tool changer puts its
    own tools first (see "Tool numbering behind a printer-side tool changer")
- **Global State Management**:
  - `ace_filament_pos`: Tracks filament position ("bowden", "splitter", "toolhead", "nozzle")
- `ace_current_index`: Currently active tool (-1 = none) — last **CONFIRMED** physically loaded tool
- `ace_target_index`: In-flight/unconfirmed toolchange target (-1 = none) — see
  "In-Flight Toolchange Tracking" below
- `ace_endless_spool_enabled`: Endless spool active/inactive
- `ace_global_enabled`: ACE system master enable
- `ace_parked_tools`: Tools parked at the toolhead intake (Parking under "Toolhead transfer strategies")
- **Sensor Management**: Manages shared sensors (toolhead, optional RDM), supporting both
  `filament_switch_sensor` and `filament_tracker` via `FilamentTrackerAdapter`
- **Smart Operations**: `smart_unload()`, `smart_load()`, and `full_unload_slot()` with sensor-aware fallback
- **Tool Change Orchestration**: `perform_tool_change()` coordinates unload/load across instances
- **Runout Detection**: Creates `RunoutMonitor` to poll sensors (50ms interval) and raise events
- **Heater Safety**: After a standalone unload when not printing/paused, puts the extruder heater
  target back to what it was before the unload heated for its cut (off if it was off).
  During a tool change (`perform_tool_change`), the heater is intentionally **kept on** between unloading
  the old tool and loading the new tool — this avoids a 60-90 s reheat cycle. The POST macro
  (`_ACE_POST_TOOLCHANGE`) is responsible for heater shutdown after load+purge complete.
  The `smart_unload(keep_heater=False)` default preserves the restore-after-unload behavior for all
  standalone callers; `perform_tool_change` passes `keep_heater=True` to all its internal call sites.
- **Cold-Nozzle Recovery Guard**: Before executing a plausibility-mismatch recovery unload
  (which runs before the PRE macro heats the nozzle), `_ensure_hot_for_recovery_unload()` checks
  extruder temperature and heats if necessary. Temperature priority: stuck tool's material temp →
  target tool's inventory temp → `min_extrude_temp` as last resort. No-op when already hot.
  A separate fail-fast guard before the load step raises if no target temperature is available.

**Idle/Startup Failed-Load State Tracking:**
When a tool change fails while the printer is idle or starting up, the error handler resolves
`ace_current_index` based on both `ace_filament_pos` and the live path sensor:

| `ace_filament_pos` after failure | Path sensor | `ace_current_index` set to |
|---|---|---|
| any, load already confirmed (a later step such as the purge failed) | any | `tool_index` (new tool in the nozzle) |
| `"bowden"` (old tool unloaded OK) | **clear** | `-1` (no tool in path) |
| `"bowden"` (old tool unloaded OK) | **blocked** | `tool_index` (new tool stuck in path) |
| `"nozzle"` or `"splitter"` (unload failed) | any | `fallback_tool` (old tool still in path) |

This prevents silent loss of the stuck-tool identity, which previously caused the
next tool change to hit the plausibility block and cycle blindly through parked slots.
During a print, the existing print-recovery branch already records the requested tool correctly.

**Failure reported to a printer-side tool changer:**
`ACE_CHANGE_TOOL` reports every failed change as a G-code error, so its
caller sees it: the wrapper converts whatever escapes, as an exception that
is not a G-code error shuts Klipper down, and `safe_gcode_command`, which
wraps every registered ACE command, lets G-code errors through and catches
only the rest. With `register_tool_macros: False`
(`manager.tool_changer_owns_tools`) a failure mid-print also raises, after
the state decision above and without `PAUSE` or the Retry prompt: the tool
changer holds the print and offers its own retry, and records the tool only
when the call succeeded. A change asked for while ACE support is disabled
raises there too instead of being ignored. So does a failed unload or
park (`TOOL=-1`), with the tool left recorded so the next change retries
it. Rejected: the tool changer
checking `ace_current_index` after every call - the failure belongs to the
command that failed, and a check per caller is skipped by the next caller.

Proof: `tests/test_change_tool_failure.py`.

**In-Flight Toolchange Tracking (`ace_target_index`):**
Tracks the tool of an in-flight or failed toolchange attempt (-1 = none),
separate from `ace_current_index` (last confirmed loaded tool):

- Set to `target_tool` at the start of `perform_tool_change()`.
- Cleared to `-1` on confirmed success (load confirmed, or unload-only confirmed).
- Left unchanged by `perform_tool_change()` if an exception is raised during the attempt.
- `cmd_ACE_CHANGE_TOOL`'s failure handler clears it when no RESUME will follow
  (idle/startup failure, or a printer-side tool changer that owns the retry);
  it stays set only on the mid-print PAUSE + Retry path.
- `ACE_RESET_ACTIVE_TOOLHEAD` clears it.

Consumers:
- `ACE_GET_CURRENT_INDEX` / `ACE_DEBUG_STATE`: report it alongside `ace_current_index`.
- `ACE_DEBUG_SET_TARGET_INDEX [TOOL=<n>]`: manual override. `ACE_DEBUG_SET_CURRENT_INDEX` also clears it.
- `get_status()`: exposes it as `target_index`.
- KlipperScreen (`acepro.py`): shows `"ACE: Toolchange to T<target> unconfirmed"` when it differs from the loaded slot.
- RESUME macro (`printer_generic_macros.cfg`): reloads `ace_target_index` instead of `_ACE_STATE.active` when they differ.
- `_validate_startup_tool_state()`: skips entirely when this is non`-1`, since
  it (unlike `print_stats`/`pause_resume`) survives a klippy restart and
  signals a pending resume/retry that must not have its fallback tool state
  overwritten.

**Toolchange Guard Decorator:**
```python
@toolchange_in_progress_guard
def perform_tool_change(self, current_tool, target_tool, is_endless_spool=False):
    # Protected method - runout detection blocked during execution
    ...
```
The decorator uses a **depth counter** (`_toolchange_depth`) to support nested toolchange calls. `toolchange_in_progress` remains `True` until the outermost call returns. The counter ensures the flag is safely cleared via `finally` even if an exception is raised at any nesting level.

**Key Methods:**
```python
# Core Operations
smart_unload(tool_index, prepare_toolhead=True, keep_heater=False, cycle_on_blocked=False)
                                            # Intelligent unload with fallback strategies
                                            # @toolchange_in_progress_guard (blocks runout)
                                            # keep_heater=False (default): restores the heater
                                            #   target after unload (standalone unload behavior)
                                            # keep_heater=True: heater stays on (used by
                                            #   perform_tool_change; POST macro handles shutdown)
                                            # cycle_on_blocked=True (ACE_SMART_UNLOAD without
                                            #   TOOL=): a known-tool unload that leaves the path
                                            #   blocked escalates to cycling all slots
smart_load()                                # Load all non-empty slots to RDM sensor
full_unload_slot(tool_index)                # Full retract until slot empty (active/non-active aware)
perform_tool_change(current, target)        # Complete tool change sequence
execute_coordinated_retraction(...)         # Synchronized ACE + extruder retraction
_restore_heater_if_idle()                   # Outside print jobs: M104 back to the target from
                                            #   before the unload/park heated (0 if it was off)
check_tool(tool_index)                      # ACE_CHECK_TOOL: one spool to toolhead sensor and back
reconcile_stale_current_index(tool, reason) # Clear ace_current_index when its own slot reports empty
redetect_transports(...)                    # ACE_REDETECT + automatic pass: adopt an instance stuck
                                            #   on ace1_json onto a shared ACE2 bus (discovery-gated)
cleanup_stale_persistent_vars(gcmd)         # ACE_CLEANUP_STALE_VARS: list / CONFIRM=1 delete
is_feed_assist_active()                     # Any instance has feed assist on
get_rdm_encoder_pulse()                     # RDM filament_tracker encoder count, or None
_handle_shutdown()                          # klippy:shutdown: PersistentState.flush_direct()

# Startup Validation
_validate_startup_tool_state()              # Clear stale persisted tool state if sensors show clear.
                                            # Runs from _handle_ready via reactor.register_callback
                                            #   (own greenlet, non-blocking to other klippy:ready
                                            #   handlers). Skips if ace_target_index != -1
                                            #   (unconfirmed toolchange pending resume/retry) or
                                            #   toolchange_in_progress (e.g. KlipperPLR recovery).

# Sensor Management
get_switch_state(sensor_name)               # Query sensor state (debounced)
get_instant_switch_state(sensor_name)       # Query sensor state without debounce (instant read)
is_filament_path_free()                     # Check if bowden path is clear (toolhead + RDM, debounced)
is_filament_path_free_instant()             # Check if bowden path is clear (instant, no debounce)
has_rdm_sensor()                            # Check if RDM sensor is configured

# Toolhead Preparation
_ensure_hot_for_recovery_unload(current_tool, target_temp)
                                            # Heat extruder before a plausibility-mismatch
                                            #   recovery unload (runs before PRE macro).
                                            # Priority: stuck-tool material temp → target temp
                                            #   → min_extrude_temp fallback. No-op if already hot.
prepare_toolhead_for_filament_retraction(tool_index)  # Heat and prepare for unload
check_and_wait_for_spool_ready(tool)        # Wait for spool motor stability (with timeout)

# State Management
set_and_save_variable(varname, value)       # Set and persist variable (obeys persistence_mode)
update_ace_support_active_state()           # Sync ACE enable/disable state from output pin

# Runout Handling (via RunoutMonitor)
runout_monitor.start_monitoring()           # Begin sensor polling
runout_monitor.stop_monitoring()            # Stop sensor polling
set_runout_detection_active(active)         # Enable/disable detection

# Connection Health Monitoring
_check_connection_health(eventtime)         # Check all instances for stable connections;
                                            #   also runs the fast disconnect pause
_check_fast_disconnect_pause(eventtime)     # Pause quickly when the ACTIVE tool's instance
                                            #   is continuously disconnected mid-print past
                                            #   disconnect_pause_timeout (protocol-aware:
                                            #   ACE1 30s, ACE2 5s). Scoped to the active
                                            #   tool; fires once per outage; re-arms on
                                            #   reconnect. The instability-count path
                                            #   (4 reconnects/180s) runs separately and covers
                                            #   flaky-cable alerting for all instances.
_resolve_disconnect_pause_timeout(instance) # Config value if >= 0, else protocol default
_handle_connection_issue(instances, time)   # Pause print (if printing, queued as
                                            #   _ACE_CONNECTION_PAUSE, connection_pause.py)
                                            #   and show dialog
_show_connection_issue_dialog(instances, is_printing)  # Mainsail dialog with details
_close_connection_dialog()                  # Close dialog when connection restored

# Resume Safety Net
verify_feed_assist_for_tool(tool_index)     # Ensure feed assist is active on the loaded
                                            #   tool's slot; re-enable if lost (called by
                                            #   RunoutMonitor on paused → printing)

# Load Guard
ensure_tool_slot_loaded(tool_index)         # Raise before homing/heating/feeding when the
                                            #   target slot reports empty (device state
                                            #   first, inventory fallback). ACE2 firmware
                                            #   ACKs feeds on empty slots and spins for
                                            #   minutes until the sensor timeout; ACE1
                                            #   fails fast. Checked at command entry
                                            #   (before G28) and again in
                                            #   perform_tool_change (endless spool,
                                            #   direct callers). Failure routes into the
                                            #   existing handling: pause + Retry prompt
                                            #   mid-print, macro abort at startup.
```

### 2. AceInstance (`instance.py`)

**Primary Responsibilities:**
- **Single Physical Unit**: Manages one ACE Pro hardware unit (4 slots)
- **Local Operations**: Feed, retract, feed assist for its 4 slots
- **Serial Communication**: Via AceSerialManager (request/response protocol)
- **Inventory Tracking**: Per-slot metadata (material, color, temp, status)
- **Toolhead Integration**: Extruder moves, filament feeding to nozzle

**Key Attributes:**
```python
instance_num: int                   # 0, 1, 2, 3...
tool_offset: int                    # First tool: base + 0, 4, 8, 12...
SLOT_COUNT = 4                      # Fixed per ACE unit
inventory: List[Dict]               # Per-slot: material, color, temp, status
serial_mgr: AceSerialManager        # Communication handler

# Defaults for non-RFID spools (applied when slot becomes ready with no metadata)
DEFAULT_MATERIAL = "Unknown"       # Won't match in endless spool exact/material modes
DEFAULT_COLOR = [0, 0, 0]           # Black - default empty slot color
DEFAULT_TEMP = 0                    # Unknown temp until RFID/manual metadata is available
```

**Key Methods:**
```python
# Feed/Retract Operations
_feed(slot, length, speed, callback)         # Feed filament from slot (async)
_retract(slot, length, speed, on_retract_started, on_wait_for_ready,
         early_stop_callback)
                                             # Retract filament to slot with callbacks
_stop_feed(slot)                             # Stop active feed operation
_stop_retract(slot)                          # Stop active retract operation
feed_filament_with_wait_for_response(slot, length, speed)
                                             # Feed and block until the ACE answers

# Toolhead Operations
_feed_filament_into_toolhead(tool)           # Load filament to nozzle (multi-stage)
_feed_filament_to_verification_sensor(slot, target_sensor, feed_length)
                                             # Feed to RDM/toolhead sensor only
_smart_unload_slot(slot, length)             # Unload with sensor validation and retry
rmd_triggered_unload_slot(...)               # RDM-triggered unload with callback-driven early stop + overshoot

# Feed Assist
_enable_feed_assist(slot)                    # Recorded once the ACE accepts; raises otherwise
                                             # Contains protocol-aware post-send wait_ready():
                                             # runs on ACE1 (stays ready); skipped on ACE2
                                             # (transitions to busy — see Protocol Layer)
_disable_feed_assist(slot)                   # Disable auto-push: _send_feed_assist_stop()
                                             #   then _await_feed_assist_stopped()
_send_feed_assist_stop(slot)                 # Send STOP; protocol-aware pre-send wait_ready():
                                             # runs on ACE1 (busy = transient); skipped on ACE2
                                             # (busy IS the feed-assist state → deadlock if waited)
_await_feed_assist_stopped()                 # Settle delay, then wait_ready() on ACE1 only
_ensure_feed_assist_off_for_motion(slot, action)
                                             # Every feed/retract primitive: disable assist on
                                             #   any slot first (ACE2 ignores motion while busy)
_update_feed_assist(slot)                    # Update active feed assist slot
_get_current_feed_assist_index()             # Query current feed assist slot
_on_ace_connect()                            # Mark feed assist for deferred restoration
_maybe_restore_pending_feed_assist()         # Restore after first successful heartbeat

# Sensor Monitoring
_make_sensor_trigger_monitor(sensor_type)    # Create sensor state change monitor
                                             # Returns: monitor function with timing data

# Serial Communication
send_request(request, callback)              # Queue normal request
send_high_prio_request(request, callback)    # Queue priority request
wait_ready(on_wait_cycle)                    # Block until ACE is ready (with optional callback)
is_ready()                                   # Check if ACE is ready (non-blocking)

# Property Accessors
@property
manager                                      # Get AceManager for this instance (via registry)

# Status & Inventory
get_status(eventtime)                        # Get ACE hardware status (copy)
reset_persistent_inventory()                 # Clear all slot metadata
reset_feed_assist_state()                    # Reset feed assist to disabled

# Utility
_change_retract_speed(slot, speed)           # Dynamically adjust retract speed
_change_feed_speed(slot, speed)              # Dynamically adjust feed speed
_wait_for_condition(condition_fn, timeout)   # Generic blocking wait helper
dwell(delay, verbose)                        # Reactor-based sleep with timing info
_extruder_move(length, speed, wait)          # Extruder motion via toolhead
```

**Sensor Trigger Monitor (Advanced Feature):**
The `_make_sensor_trigger_monitor()` creates a closure-based monitor for tracking sensor state changes during operations:

```python
monitor = instance._make_sensor_trigger_monitor(SENSOR_TOOLHEAD)

# Use in retract operation
instance._retract(slot, length, speed, on_wait_for_ready=monitor)

# Query results
timing = monitor.get_timing()        # Time to sensor trigger (seconds)
count = monitor.get_call_count()     # Number of sensor polls
state = monitor.state_data           # Raw state data
```

This enables precise timing measurements for:
- Retraction efficiency analysis
- Detecting stuck filament (late sensor triggers)
- Optimizing movement speeds
- Diagnosing mechanical issues

**Feed Assist While Idle** (`idle_assist.py`): `idle_timeout:idle` stops
the loaded tool's assist through `disable_feed_assist_for_tool`, which also
clears the remembered slot, so neither recovery layer below re-arms it.
The first `idle_timeout:printing` afterwards restores it through
`verify_feed_assist_for_tool`, only while the same tool is loaded. Both run
as reactor callbacks: the events arrive in a timer or a toolhead sync, and
stop/start wait on the ACE. Skipped during a toolchange, which owns assist.
Proof: `tests/test_idle_assist.py`.

**Feed Assist Loss Recovery (two layers):**
ACE1 has a single gear assembly per unit — preloading a freshly inserted
spool physically disables feed assist on the printing slot. ACE2 drives
slots independently and keeps feed assist running while preloading another
slot (assist pulses continue through a full preload), so it never needs
the slot-load restore — its layer 2 covers other loss causes.
Tangle detection is blind in that state (no pumping → no
`cont_assist_time` signal), so recovery must be driven by the driver:
1. **Slot-ready restore** (ACE1 only, `_status_update_callback`):
   any other slot transitioning INTO `ready` marks a finished (pre)load
   cycle and queues a restore of the remembered assist slot. The assisted
   slot itself is excluded: enabling assist makes ACE1 report it
   `shifting` for about a second, and its return to `ready` is that
   enable (`test_the_assisted_slots_own_gear_shift_queues_no_restore`).
   Triggers on any `* → ready` transition: the 1 Hz heartbeat almost always samples the
   intermediate `preload`/`identifying` states, so the previous
   `empty → ready`-only condition virtually never matched. The restore
   goes through the retrying pending-restore queue rather than a direct
   enable: slots report `ready` before the preload truly finishes, and
   ACE1 units can watchdog-reset their USB during preload (Errno 5 write
   errors) — the queue retries per heartbeat and survives a reconnect in
   between. ACE1-family only (`feed_assist_causes_busy() ==
   False`): on ACE2 a surviving assist keeps the device `busy` by design,
   so a queued restore would burn its whole retry budget against
   `wait_ready` — layer 2 owns ACE2 and queues only when the device is
   provably `ready`.
2. **Device-state reconciliation** (ACE2 only,
   `_reconcile_feed_assist_state` on every heartbeat): ACE2 stays `busy`
   the whole time assist is active, so a `ready` work status while the
   driver believes assist is on means the firmware dropped it — after two
   consecutive contradicting heartbeats the restore is queued. Catches
   any silent ACE2 assist loss regardless of cause. ACE1 has no
   equivalent signal (work status stays `ready` during assist) and relies
   on layer 1.

**Feed Fail-Fast on Firmware Slot Errors:**
All load-feed sensor waits (`_feed_to_toolhead_with_extruder_assist`,
`_feed_filament_to_verification_sensor` incl. its incremental loop) poll
`_get_slot_feed_error()` and abort immediately when the slot enters the
firmware error state (`gear_err`; ACE2 details the fault via
`status_detail`: feed/rollback/assist/preload/stuck/tangled/motor error).
ACE2 firmware aborts a blocked feed by itself after ~18 s while the old
code waited blind through the sensor timeout plus 60 s of extruder-assist
grinding — which can chew filament and leave broken
fragments in the toolhead. A `FEED_ERROR_GRACE_S` (2 s) window after feed
start ignores stale errors from a previous attempt (the 1 Hz heartbeat may
not have refreshed yet; the feed command clears the error device-side).
The extruder-assist phase is skipped entirely when a verdict is present.

**Retract Early-Stop Behavior:**
- `_retract()` supports two early-stop paths:
  - Slot reports empty (`_is_slot_empty`) → retract is stopped immediately
  - Optional `early_stop_callback` returns a stop reason (for sensor-driven stop conditions)
- `_last_retract_early_stopped` is set when retract exits via one of those early-stop paths.
  `full_unload_slot()` uses this to distinguish "slot definitely emptied" from "full-length retract finished"
  when deciding success/failure.
- **Case-3 slot cycling** (`_cycle_slots_with_sensor_check`) uses `early_stop_callback` to poll the
  RDM sensor *during* the retraction — not after. The callback applies the overshoot delay inline
  when the sensor clears. Per-slot test length is capped to `full_unload − sensor_to_parking + overshoot`
  to avoid pulling a wrong slot's filament past the ACE entry sensor.
- **Case-2 slot cycling** (toolhead sensor) is two-stage per slot: the coordinated
  extruder+ACE retract of `toolhead_retraction_length` only moves the tip from the cutter to just
  past the extruder gears (that is the length's design purpose — release the filament so the ACE
  can pull), which is *below* the toolhead sensor, so even the correct slot still reads TRIGGERED
  afterward. Stage two continues with an ACE-only retraction polling the toolhead sensor live
  (same callback machinery as Case 3), capped at
  `extruder_feeding_length + toolhead_full_purge_length − toolhead_retraction_length` — the sensor
  sits that much filament path above the primed tip. Only the loaded slot's ACE can move the
  filament once the extruder has released it, so the continuation is what actually discriminates
  slots. A wrong slot merely drags its own parked filament back by the bounded cap.
- **Case-2 → Case-3 escalation**: when toolhead-sensor cycling fails to identify any slot and the
  RDM sensor also sees filament, `_identify_and_unload_by_cycling` escalates to RDM-monitored
  cycling instead of failing (which would cancel the print). The RDM path needs no
  toolhead-sensor movement and pulls with the ACE only, so it recovers cases the toolhead test
  cannot (e.g. sensor stuck, or filament released from the extruder but parked below the sensor).

### 3. EndlessSpool (`endless_spool.py`)

**Primary Responsibilities:**
- **Material Matching**: Find matches across all slots
- **Match Modes**: 
   - `"exact"` (default): Match material AND color
   - `"material"`: Match material only, ignore color
   - `"next"`: Take the first ready spool, ignoring material/color
- **Automatic Swap**: Execute tool change on runout (pause → swap → resume)
- **Intelligent Fallback**: Retry with next match if feed fails
- **User Prompts**: Show interactive Mainsail prompts on failures

**Architecture Note:**
Runout detection and pausing are handled by `RunoutMonitor`. 
EndlessSpool focuses purely on:
1. Finding matches (based on match mode)
2. Executing swaps (tool changes)
3. Handling swap failures with user feedback

**Key Methods:**
```python
get_match_mode()                    # Get match mode ("exact", "material", "next") from saved_variables

find_exact_match(current_tool)      # Search for a match across all slots (mode-aware search)

predict_next_tool(current_tool)     # The same search without logging, for status polls:
                                    #   ace_state endless_spool_next_tool

execute_swap(from_tool, to_tool)    # Execute automatic tool swap with fallback
                                                      # Called while already paused (RunoutMonitor
                                                      #   paused). Per attempt:
                                                      # - Mark old slot empty (inventory status only;
                                                      #   other fields untouched)
                                                      # - perform_tool_change(is_endless_spool=True):
                                                      #   skips unload, 1.5x purge on the new tool
                                                      # - RESUME PURGE=0
                                                      # Max attempts: 3; a failed candidate is
                                                      #   smart-unloaded and the next match searched

_show_swap_failed_prompt(...)       # User prompt on failed swap

get_status()                        # Return endless spool status dict (currently empty)
```

**Match Mode Behavior:**
```
Mode     | Material | Color/RGB | Example
─────────┼──────────┼───────────┼────────────────────────
"exact"  | Must     | Must      | PLA + RGB(255,0,0) → match only identical red PLA
"material"| Must    | Any       | PLA + any RGB → match any PLA regardless of color
"next"   | Any      | Any       | First ready spool, ignore material and RGB
```

**⚠️ Safety: Unknown Material Handling:**
- **Unknown materials will NEVER match each other**
- Non-RFID spools without manual labels default to `material="Unknown"`
- Even if two slots both have `material="Unknown"`, they will NOT match
- **Rationale**: "Unknown" means we don't know the actual material type
  - Could be PLA (210°C), PETG (240°C), ABS (250°C), TPU (230°C), etc.
  - Automatic swapping risks: wrong temperature, incompatible materials, print failure
- **Solution**: Always label non-RFID spools explicitly using `ACE_SET_SLOT`
- **Example**: 
  ```gcode
  ACE_SET_SLOT T=0 MATERIAL="PLA" COLOR=RED TEMP=210
  ACE_SET_SLOT T=4 MATERIAL="PLA" COLOR=BLUE TEMP=210
  # Now "PLA" → "PLA" can safely match
  ```

**Color Matching Details:**
- In "exact" mode: RGB values must match exactly (e.g., R=255,G=0,B=0)
- In "material" mode: RGB ignored, only material name compared
- In "next" mode: Both material and RGB ignored
- RGB preserved during slot empty transitions for auto-restore
- RFID-tagged spools auto-update RGB when inserted

**Swap Failure Retry Logic:**
```
1. Try to feed from candidate_tool
2. On failure → Smart unload failed tool
3. Find next matching spool
4. Retry swap with new candidate
5. Max 3 attempts before giving up
6. Show prompt for user intervention
```

### 4. RunoutMonitor (`runout_monitor.py`)

**Primary Responsibilities:**
- **Filament Runout Detection**: Monitor toolhead sensor during printing
- **State Change Detection**: Detect sensor present → absent transitions
- **Print State Tracking**: Know when printing is active (vs idle/paused)
- **Runout Coordination**: Trigger endless spool or show prompts
- **Print Start Baseline**: Re-initialize sensor baseline when print starts
- **Optional Tangle Detection**: watch `cont_assist_time` heartbeat field for sustained pumping against resistance (ACE1 + ACE2; requires active feed assist)
- **Resume Feed-Assist Verification**: on paused → printing, re-enable feed assist on the loaded tool if it was silently lost (ACE power cycle / klippy restart)

**Architecture:**
The monitor's timer runs no G-code for an event: on a runout, a tangle or a
resume without filament it stops the print file (`send_pause_command`) and
queues `_ACE_MONITOR_EVENT EVENT=runout|tangle|dry_resume TOOL=n`
(`monitor_events.py`), which runs once the G-code command executing then has
ended, and only while the print is printing or paused: a timer that runs
G-code inline (`run_script_from_command`) interleaves it with the command
running at the time (a CANCEL_PRINT, a tool change). Proof:
`tests/test_monitor_events.py`.

On a confirmed runout the queued command runs `_handle_runout_detected`:
- Pauses the print and disables the runout tool's feed assist
  (`disable_feed_assist_for_tool`)
- With an intake transfer: `manager.park_after_runout()`; a slot that still
  reads filament blocks endless spool
- Always shows the runout prompt
- Calls `EndlessSpool.find_exact_match()`; on a match closes the prompt and
  calls `EndlessSpool.execute_swap()`, otherwise stays paused

**Key Methods:**
```python
start_monitoring()                  # Start runout detection monitor loop
                                    # Registers with reactor for periodic polling (50ms)

stop_monitoring()                   # Stop runout monitoring
                                    # Unregisters timer, stops polling

set_detection_active(active: bool)  # Enable/disable runout detection
                                    # Can disable during maintenance
                                    # Returns: new active state

_monitor_runout(eventtime)          # Main monitoring loop (50ms interval)
                                    # Responsibilities:
                                    # - Get current print state (idle, paused, printing, etc.)
                                    # - Get current tool index from saved_variables
                                    # - Get toolhead sensor state from manager
                                    # - Detect state changes (present → absent)
                                    # - Guard: skip if toolchange in progress
                                    # - Guard: skip if detection disabled
                                    # - Detect print start, re-initialize baseline
                                    # - On runout: queue it (_queue_event)
                                    # Returns: next callback time (eventtime + interval)

_show_runout_prompt(tool_index, instance_num, local_slot, material, color)
                                    # Show Mainsail prompt for runout
                                    # Displays: tool, instance, slot, material, color
                                    # Buttons: Retry T<n>, Extrude 100mm, Retract 100mm;
                                    #   footer: Resume, Cancel Print

_handle_runout_detected(tool_index) # Process detected runout
                                    # 1. Set runout_handling_in_progress flag
                                    # 2. Pause print, disable the tool's feed assist
                                    # 3. Intake transfer: park_after_runout()
                                    # 4. Show runout prompt
                                    # 5. Endless spool disabled/no match: stay paused
                                    #    Match: close prompt, execute_swap()
                                    # 6. Clear handling flag

_pause_for_runout()                 # Execute PAUSE command via gcode

_check_resume_without_filament(tool_index, sensor_present)
                                    # Pause once when a print resumes with a loaded
                                    #   tool but nothing at the toolhead sensor
```

**State Tracking:**
```python
prev_toolhead_sensor_state          # Last known sensor state (for transition detection)
last_printing_active                # Was printing active last cycle?
last_print_state                    # Last raw print state ("idle", "printing", "paused")
runout_detection_active             # Is runout detection enabled?
runout_handling_in_progress         # Are we handling a runout now?
monitor_debug_counter               # For periodic debug logging (~15 min interval)
runout_debounce_count               # Consecutive absent readings required (config, default 1)
_runout_false_count                 # Current consecutive absent reading counter
```

**Runout Detection Logic:**
```
Print State Check
├─ Not printing? → Skip detection
├─ Toolchange in progress? → Skip detection (guard)
├─ Detection disabled? → Skip (guard)
└─ Printing? Continue...

Sensor State Check
├─ First cycle (print just started)?
│  └─ Initialize baseline (record current sensor state)
├─ Sensor state same as previous?
│  └─ No transition detected → Skip
└─ Sensor state CHANGED?
   ├─ Is new state = TRIGGERED (filament present)?
   │  └─ Reset debounce counter → Reset baseline → Skip
   └─ Is new state = CLEAR (filament absent)?
      ├─ Increment debounce counter (_runout_false_count)
      ├─ Counter < runout_debounce_count?
      │  └─ Not yet confirmed → Keep prev as True → Poll again (50ms)
      └─ Counter >= runout_debounce_count?
         └─ CONFIRMED RUNOUT! Reset counter → queue _ACE_MONITOR_EVENT EVENT=runout
```

**Debounce:**
The sensor reads raw (undebounced) `filament_present` from Klipper. To filter
transient glitches, `runout_debounce_count` consecutive absent readings are
required before confirming a runout (default 1 = no debounce; e.g. 3 would give
~150ms at the 50ms poll interval). The counter resets to 0 whenever the sensor
reads present again, or on any baseline reset (pause, stop, no active tool).

**Print Start Detection:**
- Detects: `is_printing=True` and `was_printing_active=False`
- Action: Re-initialize sensor baseline to current state
- Purpose: Prevent false runout detection if print starts with wrong baseline

**Tangle Detection (optional, ACE1 and ACE2):**
- Enabled via `[ace] tangle_detection` with threshold `tangle_pump_time` (default 5.0 s, clamped to a 3.0 s minimum), verdict window `tangle_verify_time` (default 7.0 s, 0 = pause immediately at the threshold) and hard ceiling `tangle_pump_time_hard` (default 8.0 s, clamped to 6.5 minimum)
- Watches the ACE-reported `cont_assist_time` heartbeat field; a threshold crossing (ACE pumping continuously) requires two *distinct* growing heartbeat samples: the first growing reading only arms the detector, an unchanged value (re-read of the same 1 Hz sample by the 50 ms loop) never counts, and a value drop disarms. Re-enabling detection mid-print — via command **or** a direct dashboard pin flip — clears phase state, so a stale sample from before the toggle can never trigger.
- **Only the current tool's instance is monitored** (its assist on its slot). Under the single-assist invariant any other instance's assist is stale state — a first-match scan could watch a stale outgoing ACE after an endless-spool swap and go blind to a tangle on the loaded tool. Without a resolvable tool the first pumping instance is used (manual assist).
- **Runout vs tangle verdict**: a spool running out AT the ACE produces the same continuous-pumping signature as a tangle ("nothing left to push" vs "can't push") — the slot presence state disambiguates, with generation-specific timing:
  - **ACE2** reports the slot `empty` immediately at sensor-clear, ~100 s *before* its starved assist starts cycling (pump ramps that self-reset at ~3.9 s, forever — just below the 5.0 s default threshold, which is why the threshold floor is 3.0). An **empty-slot gate** suppresses the detector entirely while the pumping slot reports empty, covering the whole tail transit. Because its slot state is sensor-live, a **threshold crossing with a non-empty slot pauses immediately** on ACE2 (~5 s after tangle onset) — no verdict window.
  - **ACE1** keeps reporting `ready` until its starved assist gives up (continuous pump ~5 s → `unwinding`, which resets the counter → `empty`), so its empty report arrives ~4 s *after* the threshold crossing — firmware-fixed timing, print-speed independent. A threshold crossing therefore arms a **verdict window** (`tangle_verify_time`) instead of pausing: slot goes empty within it → runout, no pause, print continues on the remaining filament until the toolhead sensor triggers normal runout/endless-spool handling; a fresh sample at/above the **hard ceiling** `tangle_pump_time_hard` → confirmed tangle, pause now (~8 s after onset — starved pumping is firmware-capped at ~5-6 s, so only a real blockage reaches the ceiling); window expiry with the slot still non-empty → confirmed tangle, pause + prompt. There is deliberately **no counter-drop exit** from the window: ACE1's give-up unwind and ACE2's starved retry cycle both reset the counter mid-runout, and real-tangle ramps can dip — a drop proves nothing.
- **ACE2 is covered on purpose** ACE2 firmware only self-detects blocked *commanded* feeds (slot → `gear_err`, fast-flashing LED, error persists until the next command to that slot). During **feed assist** — the mid-print case — it pumps against a tangle indefinitely and never errors. ACE2 reports `cont_assist_time` in milliseconds; the protocol decoder normalizes to seconds so the detector is unit-agnostic.
- **Precondition — feed assist must be active**: the detector only monitors the instance whose feed assist is currently enabled. With feed assist off, `cont_assist_time` is not driven and tangle detection is effectively inactive.
- **Coupled to runout monitoring**: the check runs inside the `RunoutMonitor` loop, so it is suspended whenever runout detection is (detection disabled, toolchange in progress, print paused/stopped, runout handling in progress). Any of those resets clear the verdict window too.
- Live toggle via `ACE_TANGLE_DETECTION ENABLE=0/1`, or expose a Mainsail/Fluidd slider by uncommenting `[output_pin TANGLE_DETECTION]` in the printer config example. When the pin is configured it is authoritative — both the command and the in-prompt "Disable Detection & Resume" button flip the pin so the dashboard never drifts out of sync with the runtime state.

**Resume Feed-Assist Verification:**
On every paused → printing transition with a loaded tool, `RunoutMonitor`
schedules `manager.verify_feed_assist_for_tool()` (in its own reactor
greenlet — it blocks on `wait_ready`). If feed assist is not active on the
loaded tool's slot, it is re-enabled. Safety net for feed assist silently
lost to an ACE power cycle, a klippy restart (see instance restore below),
or a busy-skipped reconnect restore — without it a resumed print extrudes
nothing (immediately on ACE2, which clamps the filament when not feeding).

### 5. AceSerialManager (`serial_manager.py`)

**Primary Responsibilities:**
- **Serial Communication**: Connect/disconnect to ACE Pro hardware
- **Request/Response Queue**: Sliding window protocol (4 concurrent requests)
- **CRC Validation**: Frame integrity checking
- **Port Detection**: Automatic USB port discovery by topology
- **Heartbeat**: Periodic status updates (1 Hz)

For ACE1 this is still effectively one serial port per physical unit. For ACE2,
that assumption is no longer sufficient because multiple ACE2 units may share a
single USB-to-RS485 adapter and must first be discovered and addressed on the
bus.

**Protocol:**
- Binary frames with CRC-16
- Request ID tracking for callback dispatch (never resets on reconnect)
- High-priority queue for time-sensitive operations
- 5-second timeout with elapsed time logging
- Unsolicited messages logged with response ID and current request ID
- Protocol-specific request construction now lives in `extras/ace/protocol.py`
   so manager, instance, and command code stay focused on behavior rather than
   wire format details
- The protocol layer now also owns debug request construction and the
   proto-derived ACE2 command catalog

**Request ID Behavior:**
- IDs start at 1 and wrap from 0xFFFF back to 1
- IDs never reset on reconnect to prevent collisions with pending responses
- Callbacks registered per ID, dispatched on response arrival

**Timeout Handling:**
- Default timeout: 5.0 seconds (configurable via `timeout_s`)
- On timeout: Log "Request ID={rid} TIMEOUT after {elapsed:.1f}s"
- Callback invoked with `response=None` to signal failure
- In-flight request removed from tracking

**Late Replies and Polls:**
- A request whose callback was dropped while on the wire (timeout, write
  error, `clear_queues`) is remembered for `LATE_REPLY_WINDOW_S` (30 s);
  request ids are never reused, so its reply is recognised as late
- Late status reply: klippy.log only. Late reply to a command: console
  warning, since the ACE carried out what the caller saw fail
- Late replies are not unsolicited and do not count toward comm supervision
- `send_poll_request(key, ...)`: at most one open status poll per poller
  (transport heartbeat, or one key per shared-bus instance); proof:
  `tests/test_serial_late_replies.py`

**Unsolicited Message Handling:**
- Responses without matching callback, not a duplicate, not claimed by the
  unsolicited callback and not late are logged as "UNSOLICITED"
- Log format: "UNSOLICITED (ID={response_id}, current_id={self._request_id}): {json}"
- Since abandoned ids are handled as late replies, a remaining UNSOLICITED
  id was never sent in this process or was abandoned more than
  `LATE_REPLY_WINDOW_S` ago

**Port Open/Close:**
- termios HUPCL is cleared after open and before close, so closing the port
  does not drop DTR (the ACE was seen to reset on that edge)

**Duplicate Response Handling (ACE2 identity collision):**
- Request ids answered in the last 30 s are remembered
  (`RECENT_DISPATCH_WINDOW`); a second reply for one of them is a
  **duplicate** - on a shared bus that means two units answered the same
  `device_id` (identity collision, e.g. a surplus unit with a stale id)
- Duplicates are dropped **before** unsolicited routing: their payload could
  come from either unit, so replaying them would corrupt status/inventory
  (field symptom: slot-state flip-flop + RFID churn every heartbeat)
- Logged as `DUPLICATE response (ID=..., command=...)` plus a rate-limited
  warning pointing at an `ace_count` / physical-unit mismatch; counted
  toward Layer-1 comm supervision (see CONNECTION_SUPERVISION.md)
- A late reply for a request that timed out (never dispatched) is NOT a
  duplicate; it is handled as a late reply (see above)
- `DISCOVER_DEVICE` replies are exempt: discovery is a broadcast, so a
  second reply with the same request id is the race loser's answer -
  expected discovery data that must reach the shared-bus demultiplexer
  (which records it as a present unit), never a collision signal

**Status Debug Logging on Shared Buses:**
- With `status_debug_logging`, the serial manager's change-detection tracker
  (`_status_update_callback`) keys its last-known state by the response's
  `device_id` and tags log lines `ACE[n][dev N]:` - the interleaved 1 Hz
  status streams of multiple ACE2 units on one bus would otherwise
  false-flip against a single flat state (logging a bogus
  `SLOT CHANGE ready <-> empty` on every heartbeat when two healthy units
  have different slot occupancy). Untagged (ACE1) responses keep the flat
  per-serial-manager state.
- The `GET_STATUS raw_fields` dump is change-gated per device as well. This
  is not cosmetic: at heartbeat rate the untracked flip-flop plus per-response
  raw dumps produced ~10 `respond_info` lines/s, which saturated klippy's
  gcode response pipe (field-observed `BlockingIOError [Errno 11]` in
  `gcode._respond_raw`).

**Protocol Configuration:**
```python
DEFAULT_TIMEOUT_S = 5.0                 # Request timeout
                                         # ACE devices can take several seconds to respond
                                         # Timeout logged with elapsed time
WINDOW_SIZE = 4                          # Max concurrent in-flight requests
QUEUE_MAXSIZE = 1024                     # Request queue size
```

Each instance resolves its own active `protocol` and `baud` before startup
connection. Explicit config overrides still win, while `protocol=auto` uses
visible serial-port signatures to prefer dedicated ACE1 ports for lower
instance numbers and then falls back to ACE2 shared-bus transport when a
"USB Single Serial" adapter is present. If one port description is blank, manager
falls back to other visible metadata such as product/interface/hwid before
giving up on detection. This keeps default baud selection protocol-aware in
mixed ACE1/ACE2 chains without forcing per-instance overrides.

For ACE2, protocol selection and baud selection are still not enough on their
own. The transport layer also needs a bus-level discovery and addressing phase
using `DISCOVER_DEVICE` and `ASSIGN_DEVICE_ID`, plus stable mapping from
discovered ACE2 identities to configured logical instances. That work belongs
below `AceInstance`: ACE filament logic should still operate on logical devices,
while the transport layer handles whether those logical devices are reached via
dedicated USB ports (ACE1) or shared RS-485 bus addresses (ACE2).

The current refactor now also moves port-selection policy behind the protocol
seam. `AceSerialManager` no longer hardcodes "ACE by per-instance USB index" as
its only model; instead, the protocol provides transport rules such as port
description matching, whether the transport is shared-bus, and whether USB
topology validation should apply. ACE1 still uses USB-topology validation,
while ACE2 transports route multiple logical instances through one
adapter and skip ACE1-style topology assumptions.

`AceSerialManager` also no longer owns the ACE1 JSON wire codec directly.
Outbound frame encoding and inbound response extraction now route through the
active protocol adapter. For ACE1, that keeps the existing `0xFF 0xAA` +
length + JSON payload + CRC + `0xFE` framing unchanged while removing the last
hardcoded JSON serialization/parsing path from the serial manager itself.
That seam is the prerequisite for letting ACE2 supply a different framed codec
without re-teaching `AceSerialManager` about protobuf message shapes.

The ACE2 layer on top of that seam consists of:
- an ACE2 protocol adapter that models command-based requests such as
   `DISCOVER_DEVICE`, `ASSIGN_DEVICE_ID`, `GET_INFO`, and `GET_STATUS`
- an ACE2 shared-bus session object that tracks discovered UID triplets,
   binds them to logical instance numbers, and plans deterministic device-id
   assignments

That ACE2 adapter is now selectable explicitly via `protocol=ace2_proto` and
it normalizes decoded `GET_STATUS`, `GET_INFO`, RFID, and generic response-code
payloads into the response shape that existing `AceInstance` callbacks already
consume (`code`, `msg`, and `result`). This keeps protobuf field naming and
enum decoding in the protocol layer instead of leaking those details into
instance-level filament logic.

`AceManager` now also owns shared ACE2 transport contexts. When a protocol's
transport spec reports `shared_bus=True`, the manager reuses one
`AceSerialManager` and one `Ace2BusSession` for all logical instances on that
physical RS-485 transport, and startup/shutdown only connect or disconnect that
physical transport once.

That startup flow now also performs manager-owned ACE2 discovery and address
assignment on shared transports. After connect, the manager issues
`DISCOVER_DEVICE` requests on the shared bus, records discovered UID triplets
into `Ace2BusSession`, binds them deterministically to logical instance numbers,
and then sends `ASSIGN_DEVICE_ID` requests in that planned order. This keeps
discovery/address assignment below `AceInstance`, where it belongs.

`DISCOVER_DEVICE` is a broadcast: every unit on the bus answers every
request, but only the first reply reaches the solicited callback. The
race-losing replies (no `device_id`, so unroutable) are captured by the
manager's unsolicited handler and recorded into `Ace2BusSession` as present
units. Discovery therefore evaluates *everything the bus session saw this
cycle*, not only callback-delivered replies - without this, a multi-unit bus
systematically undercounts (the same unit tends to win every race) and the
unseen unit keeps a stale device id, answering as a ghost on another unit's
identity (duplicate replies, slot flip-flop, RS-485 collisions, endless
reconnects - the 2xACE2 field failure).

If **more** units answer discovery than `ace_count` declares, a loud warning
names all UIDs and asks the user to update `ace_count`. The surplus unit
still gets a distinct spare device id from the assignment plan so it stops
colliding on the wire, but it stays unused. (The reverse case - more
*instances* than units - is handled by the over-subscription self-heal,
Direction B, below.)

Those logical-instance bindings are now also persisted through `PersistentState`.
On a fresh startup or reconnect, `AceManager` clears stale runtime discovery
state, restores saved UID-to-instance bindings for that shared bus group, then
applies discovery results on top. This means ACE2 daisy-chain discovery order
can change without shuffling which logical ACE instance each physical unit maps
to.

The ACE2 adapter includes wire-codec helpers for framed request
serialization and framed response extraction.
Live solicited ACE2 runtime requests now reuse the persisted device-id binding
for each logical instance, so normal callback-driven request/response traffic
can target the bound physical unit on one shared bus without changing the
existing `AceInstance` response contract. Shared-bus heartbeat polling now runs
as targeted per-instance `GET_STATUS` requests after manager-owned discovery and
device-id assignment complete, including after reconnect. Unsolicited ACE2
`GET_STATUS` traffic is now demultiplexed by shared-bus `device_id` back to the
bound logical instance.  The unsolicited policy is now complete: passive
`GET_STATUS` and `GET_INFO` responses update runtime state, pending-slot
`GET_FILAMENT_INFO` replays use a conditional rule, all non-debug generic ACK
replies are catalog-driven suppressed, and remaining diagnostic/debug responses
with unique response types (e.g. `IAP_VERSION`, `GET_TEMP`) are intentionally
not suppressed so they count against supervision thresholds as genuinely
unexpected traffic.  Shared-bus `GET_INFO` now follows same rule: raw
connect-time probing no longer sends an untargeted info request, and manager-
owned shared-bus runtime startup refreshes device info only after device-id
assignment via targeted per-instance `GET_INFO`, with late unmatched `GET_INFO`
responses routed back through the same `device_id` demultiplexing path.
Shared-bus `GET_FILAMENT_INFO` replies use a narrower rule: manager first
routes by `device_id`, then the owning logical instance replays the reply only
if that slot still has an in-flight RFID query, so stale post-timeout RFID
responses still fall back to generic unsolicited handling instead of mutating
inventory late.
Late shared-bus generic ACK replies for bound ACE2 non-debug commands are
handled differently again: active protocol adapter uses proto-derived command
catalog to recognize and suppress them from unsolicited supervision, but they
are not replayed into higher-level instance callbacks because those callbacks
may already have timed out or committed fallback behavior.
That bound-response policy is now owned by the active protocol adapter rather
than hardcoded in `AceManager`, so manager only resolves `device_id` to one
logical instance and lets protocol decide whether that response should update
runtime state, replay one pending callback shape, or be suppressed as a late
generic ACK.

All outbound instance requests now consistently route through `_prepare_request`
which attaches the persisted `target_device_id` for shared-bus transports. This
includes the retract path which previously bypassed request preparation when
calling the serial manager directly.

Shared-bus manager requests now use a real monotonic timeout instead of the
reactor clock for their wait loop. This avoids deadlocks in test and startup
paths where the reactor's mocked monotonic clock may not advance while waiting
for a callback.

**Key Methods:**
```python
# Connection Management
connect(port, baud)                      # Establish serial connection
                                         # Flushes I/O buffers on connect
connect_to_ace(baud, delay)              # Connect with delayed initialization
auto_connect(instance, baud)             # Auto-detect and connect to ACE by instance
reconnect(delay)                         # Reconnect after disconnect
disconnect()                             # Close serial connection
is_connected()                           # Check connection status

# Port Detection
find_com_port(device_name, instance)     # Auto-detect ACE port by USB topology

# Request Management
send_request(request, callback)          # Queue normal request
send_high_prio_request(req, cb)          # Queue priority request (skip queue)
has_pending_requests()                   # Check if requests are queued
get_pending_request()                    # Get next request from queue
clear_queues()                           # Clear all pending requests

# Heartbeat & Status
set_heartbeat_callback(callback)         # Register status update callback
set_on_connect_callback(callback)        # Register callback for successful (re)connection
start_heartbeat()                        # Start periodic status requests (1Hz)
stop_heartbeat()                         # Stop heartbeat
_send_heartbeat_request()                # Internal heartbeat implementation

# Connection Stability
is_connection_stable()                   # Check if connected and not in reconnect loop
get_connection_status()                  # Get detailed status dict:
                                         #   connected: bool - currently connected
                                         #   stable: bool - connected 30s+ and <4 reconnects in 180s
                                         #   recent_reconnects: int - reconnects in last 180s
                                         #   time_connected: float - seconds since last connect

# Connection stability ensures robust operation:
# - Feed assist restoration deferred until first successful heartbeat
# - This prevents send failures during initial connection negotiation
# - Reconnect timestamps record every connection loss (reconnect()) and failed attempt

# Stability Constants (in __init__):
#   INSTABILITY_WINDOW = 180.0           # Look at reconnects in last 3 minutes
#   INSTABILITY_THRESHOLD = 4            # 4+ reconnects in window = unstable
#   STABILITY_GRACE_PERIOD = 30.0        # Must stay connected 30s to be "stable"
#   COUNTER_RESET_PERIOD = 180.0         # Reset reconnect counter after 3 min stable
#   RECONNECT_BACKOFF_MIN = 5.0          # Initial retry delay (USB location not yet known)
#   LOCATION_KNOWN_RECONNECT_BACKOFF_MIN = 1.0  # Initial retry delay once the location is known
#   RECONNECT_BACKOFF_MAX = 30.0         # A step reaching it resets to the minimum (cyclic)
#   RECONNECT_BACKOFF_FACTOR = 1.5       # Multiply delay on each failure
#   COMM_SUPERVISION_WINDOW = 30.0       # Comm supervision: timeouts AND unsolicited
#   COMM_TIMEOUT_THRESHOLD = 15          #   in the window, each at its threshold,
#   COMM_UNSOLICITED_THRESHOLD = 15      #   mean out-of-sync communication
#   SUPERVISION_CHECK_INTERVAL = 5.0     # How often supervision is evaluated
#   TX_STALL_LIMIT_S = 2.0 (class)       # Connected port taking no output this long -> reconnect

# Protocol & Frame Handling
_calc_crc(buffer)                        # Calculate CRC-16 for frame
_send_frame(request)                     # Send binary frame with CRC
_reader(eventtime)                       # Timer callback: read frames, parse, dispatch
                                         # Logs unsolicited messages with response ID and current_id
_writer(eventtime)                       # Timer callback: send requests, handle timeouts
                                         # Timeout logging: "Request ID={rid} TIMEOUT after {elapsed:.1f}s"
dispatch_response(response)              # Route response to callback
                                         # Returns (callback, was_solicited) tuple

# ACE Enable/Disable Support
enable_ace_pro(baud)                     # Enable reconnection attempts at baud
disable_ace_pro()                        # Disable reconnection attempts
is_ace_pro_enabled()                     # Check if ACE Pro is enabled
```

### 6. Protocol Layer (`protocol.py`, `protocol_ace1.py`, `protocol_ace2.py`)

**Primary Responsibilities:**
- **Protocol Seam**: Three-file split — `protocol.py` holds the base `AceProtocolAdapter` class, command spec dataclasses (`AceCommandSpec`, `AceTransportSpec`), shared request builders, and `resolve_protocol_name()` for auto-detection; `protocol_ace1.py` holds `AceJsonProtocolAdapter`; `protocol_ace2.py` holds `AceProtoProtocolAdapter` and `ACE2_COMMAND_CATALOG`.
- **Dual Protocol Support**: `AceJsonProtocolAdapter` (ACE1) and
  `AceProtoProtocolAdapter` (ACE2) implement the same `AceProtocolAdapter` interface
- **Command Catalog**: `ACE2_COMMAND_CATALOG` holds `AceCommandSpec`
  entries (`name`, `code`, `tier`, `request_type`, `response_type`)
- **Request Builders**: `build_feed_filament_request()`, `build_get_status_request()`,
  `build_stop_drying_request()`, etc. — callers never touch raw wire bytes
- **Response Normalization**: `_decode_response_payload()` converts raw protobuf
  fields into the `{"code", "msg", "result"}` contract that `AceInstance`
  callbacks already consume
- **Transport Rules**: `AceTransportSpec` describes per-protocol port matching,
  shared-bus flag, and USB topology policy; default bauds live in
  `DEFAULT_BAUD_BY_PROTOCOL`
- **Wire Codec**: Frame serialization (`serialize_request_frame`) and response
  extraction (`extract_responses`) for both ACE1 (JSON + CRC) and ACE2
  (protobuf + CRC) framing
- **Auto-Detection**: `resolve_protocol_name("auto", instance_num, port_descriptions)`
  prefers ACE1 ports for lower instances, falls back to ACE2 when a shared
  RS-485 adapter is present

**Protocol Capability Flags:**

The base `AceProtocolAdapter` class exposes behavioural capability flags that
`AceInstance` uses to make protocol-aware decisions without embedding
protocol-specific `if/else` branches in filament logic.

| Method | ACE1 | ACE2 | Meaning |
|---|---|---|---|
| `feed_assist_causes_busy()` | `False` | `True` | Whether activating feed assist transitions the device to a non-ready status |
| `supports_firmware_update()` | `False` | `True` | Whether `build_iap_*_request()` exist (ACE2 IAP commands 2-4) |
| `default_disconnect_pause_timeout()` | `30.0` | `5.0` | Fast disconnect pause when `disconnect_pause_timeout` is auto |
| `slow_first_unwind()` | `None` | `(40.0, 4.0)` | Slow pull (mm, mm/s) before the full-speed unload pull |
| `build_start_rollback_assist_request(slot)` | `None` | `FEED_OR_ROLLBACK` mode 3 | Rollback assist around extruder-only retracts |
| `handle_bound_shared_bus_unsolicited(instance, response)` | `False` | routes `GET_STATUS`/`GET_INFO`/RFID, suppresses late ACKs | Unsolicited shared-bus response policy |

**ACE2 firmware update (`ace2_ota.py`):**

`ACE_FIRMWARE_UPDATE` builds an `Ace2FirmwareUpdater` and injects the instance's
`send_high_prio_request`, a reactor `register_callback` wrapper, `respond_info`
and `set_firmware_update_active`; the updater itself touches no reactor or
serial port. The sequence follows the stock Kobra X host (avata_main 2.0.2.2,
`OTA_FILAMENT_HUB_START`):

- `IAP_UPGRADE {1 size, 2 crc, 3 version}`: size and CRC-16/MCRF4XX of the
  unpadded image (`protocol.crc16_mcrf4xx`, the frame CRC too), version
  `"V" + x.y.z` from the file name `ACE2_V<x.y.z>…_<YYYYMMDD>.bin`.
- `IAP_FIRMWARE {1 address, 2 bytes}` per 64-byte chunk at
  `0x08024000 + offset` (the bootloader's staging area; the application runs
  from 0x08008000), last chunk zero-padded.
- `IAP_UPGRADE_FINISH`, empty. A FINISH that is never answered is a warning,
  not an abort (the box may reboot first), as in stock.
- Three attempts per command; a request whose callback never comes is ended
  by a 15 s watchdog. Every reply carries a request token, so late replies,
  duplicate deliveries and stale watchdogs are ignored.
- The instance's shared-bus status poll is suspended for the run
  (`firmware_update_active`) and always resumed, including on internal errors.
- IAP frames carry the box's assigned device id like every other runtime
  command; the tier `"firmware"` keeps them out of `ACE_DEBUG`.

Divergences from stock, deliberate: a non-zero reply code counts as a failed
attempt (stock ignores IAP reply payloads); the vector table is checked
before anything is sent; after FINISH the updater waits 5 s and asks
`GET_INFO` up to five times to report `verified` / `unverified` (stock
leaves that to its background poller). Not verified on hardware: whether a
box keeps its bus device id across the reboot into new firmware.
Proof: `tests/test_ace2_ota.py`, including an end-to-end run against a
synthetic box that parses the real frames and rebuilds the staged image.

**ACE2 feed assist and `wait_ready()`:**

On ACE1 the device stays at `status="ready"` while feed assist is active.
`wait_ready()` can be called freely before and after feed assist commands to
confirm the device has finished processing.

On ACE2 the firmware transitions to `status="busy"` (work_state code 2) the
moment a `START_FEED_ASSIST` command is acknowledged.  The device stays in
`busy` until `STOP_FEED_ASSIST` is explicitly sent and acknowledged — it never
self-transitions back to `ready`.  This has two consequences:

1. Any `wait_ready()` call issued *while feed assist is active on ACE2* will
   time out after 60 s because `busy` is the expected stable state, not a
   transient processing state.
2. The pre-send `wait_ready()` inside `_disable_feed_assist` cannot run on
   ACE2: the device is `busy` *because* feed assist is active, so waiting for
   `ready` before sending `STOP_FEED_ASSIST` is a deadlock — the stop command
   is the only thing that ends the busy state.

`AceInstance` guards these three specific `wait_ready()` calls with
`if not self.protocol.feed_assist_causes_busy()`:
- Post-send wait in `_enable_feed_assist` (confirms command processed on ACE1;
  skipped on ACE2 where `busy` already confirms acceptance)
- Pre-send wait in `_disable_feed_assist` (guards concurrent operations on
  ACE1; skipped on ACE2 where it deadlocks)
- Post-`_enable_feed_assist` wait in `_feed_to_toolhead_with_extruder_assist`
  (redundant for ACE1 since `_enable_feed_assist` already did its own wait;
  deadlock on ACE2)

All other `wait_ready()` calls in `AceInstance` are unaffected because they
are only reached when feed assist is not active.

**Protocol Selection Values:**

| Config value | Internal name | Wire format | Default baud | Transport |
|---|---|---|---|---|
| `auto` | auto-detect | depends on available ports | per-protocol | per-protocol |
| `ace1` / `json` | `ace1_json` | JSON over serial | 115200 | dedicated USB per unit |
| `ace2` / `proto` | `ace2_proto` | protobuf over RS-485 | 230400 | shared USB-RS485 bus |

### 7. PersistentState (`persistent_state.py`)

**Primary Responsibilities:**
- **Single access point** for all `saved_variables.cfg` reads and writes
- **Deferred-flush strategy**: `set()` updates RAM and marks dirty; disk write is deferred until `flush()`
- **Configurable persistence**: `set_and_save()` obeys `persistence_mode`
  - `deferred` (default): behaves like `set()` (dirty-only until `flush()`)
  - `immediate`: writes to disk right away (legacy behaviour)
- **Own atomic writer** (`variables_file.py`): the whole file is written to a temporary file, synced and renamed over the old one, so a power cut leaves the old or the new content. Values that Klipper cannot read back are refused

**Design Rationale:**
The write runs on its own thread: a slow SD card can hold an `fsync` for seconds, and
Klipper's reactor must not wait (MCU "Timer too close"). Nothing pauses the reactor,
which Klipper forbids in `klippy:shutdown` handlers. Only `klippy:disconnect` waits
(at most 10 s), after the reactor has ended. One writer serves the whole process, so it
keeps the order of writes across `RESTART`. The idle flush takes the G-code mutex, so it
cannot run while a macro's `SAVE_VARIABLE` is in progress. `SAVE_VARIABLE` is not used because
Klipper rewrites the file in place; it stays in use by macros, so the writer does not
overwrite a file that changed after its text was taken (proof:
`tests/test_variables_file.py`).
Using `set()` in time-critical paths avoids disk load mid-print.
`set_and_save()` defaults to the same deferred behaviour (safer mid-print) unless
`persistence_mode=immediate` is set in config. `flush()` is called at safe moments
(print end, disconnect) to persist all dirty variables.

**Key Methods:**
```python
# Read
get(varname, default=None)      # Read a variable (always fresh from Klipper)
get_all()                       # Return full variables dict (live reference)

# Write — in-memory only (deferred persist)
set(varname, value)             # Update in RAM, mark dirty; disk write deferred to flush()

# Write — in-memory + mode-controlled disk write
set_and_save(varname, value)    # Update RAM and either defer or write immediately based on
                                # persistence_mode (default deferred, immediate if configured)

# Persist dirty variables
flush()                         # Write all dirty variables to disk; clears dirty set
                                # Safe to call when nothing is dirty (no-op)

flush_direct()                  # Rewrite saved_variables.cfg from RAM, bypassing the GCode
                                # queue (usable during shutdown); clears dirty set
remove_keys(varnames)           # Delete variables from RAM and disk (via flush_direct)

# Property
has_pending               # True if any dirty variables await flushing
```

**Usage Pattern:**
```python
state = PersistentState(printer, gcode)

# Read (always fresh)
tool = state.get("ace_current_index", -1)

# In-memory + deferred (time-critical paths: toolchanges, mid-print)
state.set("ace_filament_pos", "bowden")

# In-memory + optional immediate disk (depends on persistence_mode)
state.set_and_save("ace_current_index", 2)

# Persist all deferred writes (e.g. at print end or disconnect)
state.flush()
```

**Where flushed:**
- `_handle_shutdown()` in AceManager: `flush_direct()` on `klippy:shutdown`
- `_handle_disconnect()` in AceManager: on Klipper disconnect (`flush_direct()`
  when already shut down)
- `ACE_FLUSH` gcode command — on user request
- `_flush_if_idle()` timer callback — background idle-time flush
- `_ACE_HANDLE_PRINT_END`, `ACE_FULL_UNLOAD`, `ACE_RESET_PERSISTENT_INVENTORY`,
  `ACE_RESET_SHARED_BUS_BINDINGS`: after their writes
- `ACE_CLEANUP_STALE_VARS CONFIRM=1`: `remove_keys()`

### 8. Configuration (`config.py`)

**Global State & Constants:**
```python
# Filament Position States
FILAMENT_STATE_BOWDEN = "bowden"        # In bowden tube before RDM/4-in-1 splitter (unloaded)
FILAMENT_STATE_SPLITTER = "splitter"    # In RDM, so possible loaded in splitter 
FILAMENT_STATE_TOOLHEAD = "toolhead"    # At toolhead sensor
FILAMENT_STATE_NOZZLE = "nozzle"        # In hotend/nozzle

# Per-slot park state (runtime only, status slots[i]["park_state"])
SLOT_PARK_STATE_UNKNOWN = "unknown"
SLOT_PARK_STATE_PARKED = "parked"
SLOT_PARK_STATE_LOADED = "loaded"

# Sensor Names
SENSOR_TOOLHEAD = 'toolhead_sensor'
SENSOR_RDM = 'return_module'
SENSOR_RUNOUT = 'runout_sensor'         # Toolhead sensor, or the intake on intake_gated

# route_to_tool feeder: who moves the routed filament next
FEEDER_EXTRUDER = "EXTRUDER"
FEEDER_ACE = "ACE"

# ACE slot state machine (AceSlotStateMachineState, codes 0-8):
# empty, ready, feeding, unwinding, shifting, gear_err, preload, identifying, tmc_err

# Slots per ACE unit (fixed)
SLOTS_PER_ACE = 4

# Retry configuration for unload/load operations
UNLOAD_RETRY_ATTEMPTS = 3               # Number of retry attempts for unload
UNLOAD_RETRY_DELAY = 0.5                # Seconds between retry attempts
UNLOAD_INITIAL_LENGTH = 50              # mm for first retract attempt
UNLOAD_SPEED_MULTIPLIERS = [1.0, 0.7, 0.4]  # Speed scale factor per retry attempt

# Max retries for ACE feed/retract operations
MAX_RETRIES = 6

# RFID hardware state codes (from ACE status responses)
RFID_STATE_NO_INFO = 0                  # No RFID tag / information absent
RFID_STATE_FAILED = 1                   # Tag detection failed
RFID_STATE_IDENTIFIED = 2              # Tag identified successfully
RFID_STATE_IDENTIFYING = 3             # Identification currently in progress

RFID_INVENTORY_SYNC_ENABLED = True     # Default: auto-sync RFID data to slot inventory

# Registry (populated at runtime)
ACE_INSTANCES = {}                      # instance_num → AceInstance
INSTANCE_MANAGERS = {}                  # instance_num → AceManager

# Runtime globals for purge override (None = use per-instance config)
GLOBAL_PURGE_LENGTH = None              # Override purge length globally (mm)
GLOBAL_PURGE_SPEED = None               # Override purge speed globally (mm/min)

# Per-instance overridable config parameter names (support "value,inst:override" syntax)
OVERRIDABLE_PARAMS = [
    "feed_speed", "retract_speed", "total_max_feeding_length",
    "toolchange_load_length", "incremental_feeding_length",
    "incremental_feeding_speed", "heartbeat_interval", "max_dryer_temperature",
    "disconnect_pause_timeout",
]
# Per-instance overridable string choices (parse_instance_choice_config)
CHOICE_OVERRIDABLE_PARAMS = ["protocol"]
```

**Helper Functions:**
```python
# Tool Mapping
set_tool_base(base)                                  # first ACE tool (klippy:connect)
get_tool_base()                                      # → current base
get_tool_offset(instance_num)                        # → base + instance_num * 4
get_instance_from_tool(tool_index)                   # T7 → instance 1
get_local_slot(tool_index, instance)                 # T7, instance 1 → slot 3
get_ace_instance_and_slot_for_tool(tool)             # T7 → (instance_obj, slot 3)

# Configuration Parsing
parse_instance_number(name)                          # "ace 2" → 2
parse_instance_config(config_value, instance, param) # "60,1:80" → 80 for instance 1
                                                     # Supports per-instance overrides
parse_instance_choice_config(value, instance, param) # Same for string choices (protocol)
parse_instance_baud_config(value, instance, protocol)# "auto" → protocol default baud
park_pull_length(ace_config, toolhead_paths)         # Full-unload pull length per toolhead_paths
normalize_ace_slot_state(raw_state)                  # Slot state code/string → lowercase name

# Inventory Management
create_empty_inventory_slot()                        # Create empty slot dict
create_inventory(slot_count)                         # Create full inventory array
create_status_dict(slot_count)                       # Create ACE status dict
```

**Key Config Options (read by `read_ace_config()`):**

| Key | Default | Description |
|-----|---------|-------------|
| `ace_count` | 1 | Number of ACE Pro units |
| `protocol` | `auto` | Protocol selection: `auto`, `ace1`/`ace1_json`/`json`, `ace2`/`ace2_proto`/`proto`. Auto prefers ACE1 ports for lower instances, falls back to ACE2 shared bus |
| `baud` | protocol-aware | Serial baud rate. Default 115200 for ACE1, 230400 for ACE2. Per-instance overridable |
| `parkposition_to_toolhead_length` | 1000 | Distance park → nozzle (mm) |
| `parkposition_to_rdm_length` | 150 | Distance park → RDM (mm) |
| `rdm_overshoot_length` | 50.0 | Extra retract distance (mm) after RDM clears in callback-driven unload paths |
| `toolhead_retraction_speed` | 10 | Retraction speed at toolhead (mm/s) |
| `toolhead_retraction_length` | 40 | Retraction length at toolhead (mm) |
| `toolhead_full_purge_length` | 22 | Purge length for full load (mm) |
| `toolhead_slow_loading_speed` | 5 | Slow feed speed near sensor (mm/s) |
| `extruder_feeding_length` | 1 | Extruder shove length (mm) |
| `extruder_feeding_speed` | 5 | Extruder shove speed (mm/s) |
| `default_color_change_purge_length` | 50 | Default purge length for color change (mm) |
| `default_color_change_purge_speed` | 400 | Default purge speed (mm/min) |
| `purge_max_chunk_length` | 300 | Max chunk size per purge command (mm) |
| `pre_cut_retract_length` | 2 | Retract before `CUT_TIP` (mm); 0 where the printer's `CUT_TIP` retracts itself (K3, K3M, KX) |
| `timeout_multiplier` | 2 | Multiplier applied to ACE request timeouts |
| `rfid_inventory_sync_enabled` | True | Auto-sync RFID data to inventory |
| `rfid_temp_mode` | `"average"` | RFID temp calculation: `"average"`, `"min"`, or `"max"` |
| `feed_assist_active_after_ace_connect` | True | Restore feed assist after reconnect |
| `feed_assist_off_when_idle` | True | Klipper's idle timeout stops the loaded tool's feed assist; the next toolhead activity restores it (`idle_assist.py`) |
| `tool_changer` | (none) | Printer object of a printer-side tool changer that numbers the tools (Kobra X: `kx_toolchanger`); see "Tool numbering behind a printer-side tool changer" |
| `register_tool_macros` | True | Register `T<n>` for every ACE slot. False when a printer-side tool changer owns `T<n>` and calls `ACE_CHANGE_TOOL` with printer tool numbers (Kobra X `[kx_toolchanger]`); it also owns the recovery of a failed change, see "Failure reported to a printer-side tool changer" |
| `stop_ace_on_shutdown` | True | On `klippy:shutdown` (M112 / fatal error) stop feed assist and any running feed/retract on every connected ACE, and do not restore feed assist after the restart |
| `stop_dryer_on_shutdown` | False | Also stop a running dryer on `klippy:shutdown` (needs `stop_ace_on_shutdown`) |
| `runout_debounce_count` | 1 | Consecutive absent reads before confirming runout |
| `tangle_detection` | False | Enable ACE-side tangle detection via `cont_assist_time` (ACE1 + ACE2; requires active feed assist). Shipped printer configs set it to True and enable the `[output_pin TANGLE_DETECTION]` dashboard slider (authoritative when present) |
| `tangle_pump_time` | 5.0 | Seconds of continuous ACE pumping before suspecting a tangle (clamped to 3.0 minimum — ACE2's starved-runout assist retry cycles up to ~3.9 s) |
| `tangle_verify_time` | 7.0 | ACE1 verdict window after a threshold crossing: slot reported empty within it → spool runout, no pause; expiry with slot non-empty → tangle pause. ACE2 skips the window (sensor-live slot state pauses at the crossing). 0 = pause immediately at the threshold (false-pauses on ACE1 runouts) |
| `tangle_pump_time_hard` | 8.0 | Continuous-pumping hard ceiling (clamped to 6.5 minimum): starved pumping is firmware-capped below it, so reaching it pauses immediately, bypassing the verify window |
| `ace_connection_supervision` | True | Monitor connections; pause and alert on instability. Also gates the fast disconnect pause |
| `disconnect_pause_timeout` | -1 (auto) | Seconds the ACTIVE tool's instance may be continuously disconnected mid-print before pausing. Auto = protocol default (ACE1 30 s, ACE2 5 s — ACE2 clamps filament when not feeding). 0 disables the fast path; per-instance overridable |
| `moonraker_lane_sync_enabled` | True | Sync slot metadata to Moonraker `lane_data` namespace |
| `moonraker_lane_sync_unknown_material_mode` | `empty` | How to publish placeholder materials: `passthrough`/`empty`/`map` |
| `moonraker_lane_sync_unknown_material_markers` | `???,unknown,n/a,none` | Values treated as “unknown” for mapping/empty |
| `moonraker_lane_sync_unknown_material_map_to` | "" | Target material when mode=`map` |
| `status_debug_logging` | False | Verbose logging of ACE status update callbacks |
| `persistence_mode` | `deferred` | `deferred` makes `set_and_save` deferred; `immediate` writes instantly |
| `purge_multiplier` | 1.0 | Scale factor for all purge operations |
| `toolchange_load_length` | 3000 | Feed length for tool change load (mm) |
| `feed_speed` | 60 | Default feed speed (mm/s); per-instance overridable |
| `retract_speed` | 50 | Default retract speed (mm/s); per-instance overridable |
| `incremental_feeding_length` | 50 | Feed segment length (mm); per-instance overridable |
| `incremental_feeding_speed` | 30 | Feed segment speed (mm/s); per-instance overridable |
| `heartbeat_interval` | 1.0 | Heartbeat polling interval (s); per-instance overridable |
| `max_dryer_temperature` | 60 | Dryer temperature cap (°C); per-instance overridable |
| `total_max_feeding_length` | 2500 | Feed/retract length limit (mm); per-instance overridable |
| `filament_runout_sensor_name_nozzle` | `filament_runout_nozzle` | Toolhead sensor object name |
| `filament_runout_sensor_name_rdm` | None | RDM sensor object name; unset = no RDM |
| `toolhead_strategy` | `sensor_push` | `sensor_push` or `intake_gated` (see "Toolhead transfer strategies") |
| `filament_intake_sensor_name` | None | Intake sensor object for `intake_gated` |
| `toolhead_paths` | `shared` | `shared`, `per_tool`, or a printer object name asked via `tools_share_path()` |
| `toolhead_clear_length` | 20.0 | Full-unload pull (mm) with `per_tool` paths (`park_pull_length`) |
| `intake_feed_speed` | 0 | ACE speed up to the intake sensor (mm/s); 0 = `feed_speed` |
| `intake_clear_length` | 15.0 | `intake_gated` unload: extruder travel without intake count (mm) |
| `runout_reload_length` | 0 | `intake_gated`: extra pull past the sensor on the load after a runout (mm) |
| `toolhead_load_retries` | 0 | Extra attempts when a load does not reach the toolhead sensor |
| `toolchange_homing_axes` | `xyz` | Axes `ACE_CHANGE_TOOL` homes first when unhomed |
| `ace2_feed_check_length` | 110 | ACE2 `SET_FEED_CHECK` check_length, sent at shared-bus setup |
| `ace2_feed_error_length` | 100 | ACE2 `SET_FEED_CHECK` error_length |
| `moonraker_lane_sync_url` / `_namespace` / `_api_key` / `_timeout` | see "Config (`[ace]`)" below | Moonraker lane sync transport |

### 9. Commands (`commands.py`)

**GCode Command Handlers:**

All commands are table-driven and globally registered. Commands use flexible parameter resolution:

Commands should stay transport-agnostic. When a command needs to talk to an ACE
device, it should delegate request construction to the active protocol adapter
instead of embedding raw wire details in the command handler.
`ACE_GET_STATUS` now follows that rule through `build_get_status_request()`,
while `ACE_DEBUG` remains method-driven on purpose but still delegates final
request construction to `build_debug_request()`.

**Core Operations:**
```
ACE_GET_STATUS [INSTANCE=<n>] [VERBOSE=1]
                                           # Query ACE hardware status
                                           # Without INSTANCE: all instances
                                           # VERBOSE=1: detailed output (all fields)
                                           # VERBOSE=0 (default): compact JSON
                                           
ACE_RECONNECT [INSTANCE=<n>]               # Reconnect serial connection(s)
                                           # Without INSTANCE: reconnect all instances
ACE_RECOVER [INSTANCE=<n>]                 # Same as ACE_RECONNECT

ACE_REDETECT                               # Re-type an instance stuck on ace1_json onto a
                                           # shared ACE2 bus (discovery-gated; skipped while
                                           # printing/paused or during a toolchange)

ACE_RESET_SHARED_BUS_BINDINGS [RECONNECT=1|0] [DELAY=2.0]
                                           # Clear persisted ace2_bus_bindings_*, then
                                           # reconnect shared transports (default)

ACE_FIRMWARE_UPDATE INSTANCE=<n> FILE=<ACE2_Vx.y.z_YYYYMMDD.bin> [CONFIRM=1]
                                           # Flash an ACE2 box; dry run without CONFIRM=1

ACE_FEED [T=<tool>|INSTANCE=<n> INDEX=<n>] LENGTH=<mm> [SPEED=<mm/s>]
                                           # Feed filament from slot
                                           
ACE_STOP_FEED [T=<tool>|INSTANCE=<n> INDEX=<n>]
                                           # Stop active feed

ACE_RETRACT [T=<tool>|INSTANCE=<n> INDEX=<n>] LENGTH=<mm> [SPEED=<mm/s>]
                                           # Retract filament to slot
                                           
ACE_STOP_RETRACT [T=<tool>|INSTANCE=<n> INDEX=<n>]
                                           # Stop active retract
```

**Tool Change & Loading:**
```
ACE_SMART_UNLOAD [TOOL=<n>]                # Intelligent unload with fallback strategies.
                                           # No TOOL: current tool, and a path still blocked
                                           #   after the unload escalates to cycling all slots
                                           #   (cycle_on_blocked); with TOOL= it stays an error.
                                           # Case 1 (toolhead clear, RDM triggered): RDM-monitored
                                           #   retract (early-stop + overshoot) when RDM sensor
                                           #   present; fixed-length fallback otherwise.
                                           # Validates path clear after unload.
                                           # Restores the heater target when not printing/paused
                                           #   (standalone unload; keep_heater=False default).

ACE_SMART_LOAD                             # Load all non-empty slots to verification sensor (toolhead)
ACE_CHECK_TOOL TOOL=<n>                    # One spool to the toolhead sensor and back to park, error on failure
ACE_CHECK_PRINT_TOOLS                      # Print start: refuse when a used tool has no usable spool (no motion)

ACE_CHANGE_TOOL TOOL=<n> [PARK=1]          # Execute tool change T<n>
                                           # TOOL=-1: unload current tool
                                           # TOOL=-1 PARK=1: park at the intake (park_tool)
                                           
ACE_FULL_UNLOAD [TOOL=<n>|TOOL=ALL]        # Full unload until slot sensor reports empty
                                           # TOOL=ALL: unload all non-empty slots
                                           #          (skips tool currently loaded at nozzle)
                                           # No TOOL: unload current tool
                                           # Active tool: includes toolhead prep + extruder retract + ACE retract
                                           # Non-active tool: ACE-only retract (no heating/cutting)
                                           # full_unload_slot clears ace_current_index only for
                                           #   the active tool, when the retract stopped on the
                                           #   slot reporting empty
```

**Inventory Management:**
```
ACE_SET_SLOT [T=<tool>|INSTANCE=<n> INDEX=<n>] COLOR=<name>|R,G,B MATERIAL=<name> TEMP=<°C>
             or EMPTY=1                    # Set slot metadata or clear
                                           # COLOR can be named (e.g. RED, BLUE) or R,G,B

ACE_QUERY_SLOTS [INSTANCE=<n>|TOOL=<n>] [VERBOSE=1]
                                           # Query slots with RFID details
                                           # Without INSTANCE/TOOL: all instances
                                           # VERBOSE=1: Show all RFID fields
                                           # Format: Table with columns:
                                           #   [#] T# | Status | RFID | SKU | Brand | Material | Color | Temp | Extruder | Bed
                                           # Example: "[1] T1 | ready | RFID | AHPLBK-101 | Anycubic | PLA | RGB(255,0,0) | 210°C | 190-230°C | 50-60°C"
                                           # Empty slots: "-----" status, "Empty" material;
                                           #   unknown material "???"; "---" for missing fields

ACE_SAVE_INVENTORY [INSTANCE=<n>]          # Persist inventory to saved_variables
                                           # If INSTANCE specified, saves that instance

ACE_RESET_PERSISTENT_INVENTORY [INSTANCE=<n>]
                                           # Clear all slot metadata (omit INSTANCE for all)

ACE_RESET_ACTIVE_TOOLHEAD                  # Reset feed assist on all instances, clear
                                           # current and target tool, filament position
                                           # to bowden

ACE_RESET                                  # The same, refused during a toolchange or
                                           # print, or with filament in the path

ACE_CLEANUP_STALE_VARS [CONFIRM=1]         # List stale ace2_bus_bindings_* and out-of-range
                                           # ace_inventory_N keys; CONFIRM=1 deletes them
```

**Feed Assist Control:**
```
ACE_ENABLE_FEED_ASSIST [T=<tool>|INSTANCE=<n> INDEX=<n>]
                                           # Enable auto-push filament on detection

ACE_DISABLE_FEED_ASSIST [T=<tool>|INSTANCE=<n> INDEX=<n>]
                                           # Disable auto-push

ACE_SET_FEED_SPEED [T=<tool>|INSTANCE=<n> INDEX=<n>] SPEED=<mm/s>
                                           # Dynamically adjust feed speed

ACE_SET_RETRACT_SPEED [T=<tool>|INSTANCE=<n> INDEX=<n>] SPEED=<mm/s>
                                           # Dynamically adjust retract speed
```

**Endless Spool:**
```
ACE_ENABLE_ENDLESS_SPOOL                   # Enable auto-swap on runout

ACE_DISABLE_ENDLESS_SPOOL                  # Disable auto-swap

ACE_ENDLESS_SPOOL_STATUS                   # Query endless spool configuration

ACE_SET_ENDLESS_SPOOL_MODE MODE=exact|material|next
                                           # Set match mode:
                                           # "exact": match material AND color (default)
                                           # "material": match material only
                                           # "next": use next ready slot (ignore material/color)

ACE_GET_ENDLESS_SPOOL_MODE                 # Query current match mode
```

**RFID Inventory Sync:**
```
ACE_ENABLE_RFID_SYNC [INSTANCE=<n>]        # Enable auto-sync RFID to inventory
                                           # When enabled, RFID data auto-updates slot metadata
                                           # Updates: material, color (RGB), temp, diameter, brand, etc.
                                           # Slot marked with rfid=True when data present

ACE_DISABLE_RFID_SYNC [INSTANCE=<n>]       # Disable auto-sync
                                           # Manual ACE_SET_SLOT commands still work

ACE_RFID_SYNC_STATUS [INSTANCE=<n>]        # Query RFID sync status
                                           # Shows enabled/disabled state per instance
```

**RFID Query Behavior:**
- RFID tags are queried automatically when state transitions from `saved_rfid=False` to RFID detected
- On (re)connect, with RFID sync enabled: all slots are queried one at a time (the next once no
  query is in flight) to catch spool changes during disconnect
- No re-query for already-detected tags (prevents duplicate queries)
- Query triggers: `get_filament_info` request to ACE firmware
- Data update: Via callback, updates inventory with material/color/temp/brand/SKU/temps

**RFID Color Handling:**
- RFID tags provide RGB color values (0-255 range)
- Color auto-synced to inventory when RFID sync enabled
- Empty slots default to RGB(0,0,0) - black
- Manual color override: `ACE_SET_SLOT T=0 COLOR=RED` or `COLOR=255,0,0`
- Named colors (`COLOR_NAMES` in commands.py): BLACK, BLUE, BLUEISH, CYAN, DARK_GRAY,
  DARK_YELLOW, GRAY, GREEN, GREENISH, LIGHT_GRAY, MAGENTA, ORANGE, RED, REDISH, YELLOW,
  WHITE, ORCA
- RGB values preserved when a slot reports empty while printing/paused (see
  "Slot Empty Transition Behavior")

**Dryer Control:**
```
ACE_START_DRYING [INSTANCE=<n>] TEMP=<°C> [DURATION=<min>]
                                           # Start filament drying (default 240 min)

ACE_STOP_DRYING [INSTANCE=<n>]             # Stop drying
```

**Configuration & Purge:**
```
ACE_SET_PURGE_AMOUNT PURGELENGTH=<mm> [PURGESPEED=<mm/min>] [INSTANCE=<n>]
                                           # Set purge parameters for tool changes
                                           # PURGESPEED default: default_color_change_purge_speed
```

**Lifecycle Hooks:**
```
_ACE_HANDLE_PRINT_END                      # Called at print end (cleanup sequence)
```

**Tangle Detection:**
```
ACE_TANGLE_DETECTION [ENABLE=0|1]          # Toggle live; no ENABLE queries the state
_ACE_TANGLE_DISABLE_AND_RESUME             # Internal: tangle prompt button - disable
                                           # detection and resume
```

**Debug & Testing Commands:**
```
ACE_GET_CURRENT_INDEX                      # Query currently loaded tool index, plus
                                           # ace_target_index (in-flight/unconfirmed
                                           # toolchange target, -1 = none)

ACE_GET_CONNECTION_STATUS                  # Show connection status for all instances
                                           # Reports: connected, stable, recent reconnects

ACE_DEBUG_SENSORS                          # Print all sensor states
                                           # (toolhead, RDM, path-free status)

ACE_DEBUG_STATE                            # Print manager & instance state
                                           # (tool mapping, filament position)

ACE_DEBUG [INSTANCE=<n>] [METHOD=<name>] [PARAMS=<json>]
                                           # Send raw debug request to hardware
                                           # METHOD default: get_status

ACE_DEBUG_INJECT_SENSOR_STATE TOOLHEAD=0|1 RDM=0|1 or RESET=1
                                           # Inject sensor state (testing)

ACE_DEBUG_SET_CURRENT_INDEX [TOOL=<n>]     # Override saved tool index
                                           # TOOL=-1: no tool loaded (default)
                                           # Useful for correcting stale state after
                                           # manual filament removal while powered off
                                           # Also clears ace_target_index to -1

ACE_DEBUG_SET_TARGET_INDEX [TOOL=<n>]      # Override saved in-flight toolchange target
                                           # TOOL=-1: no toolchange in flight (default)
                                           # Does NOT clear ace_current_index

ACE_DEBUG_SET_FILAMENT_STATE [STATE=bowden|splitter|toolhead|nozzle]
                                           # Override saved filament position
                                           # Omit STATE= to query current value
                                           # Case-insensitive

ACE_FLUSH                                  # Persist any pending dirty variables to disk
                                           # (normally deferred to print end / disconnect)

ACE_SHOW_INSTANCE_CONFIG [INSTANCE=<n>]    # Display resolved config for instance(s)
                                           # Without INSTANCE: compare all instances
```

**Tool Selection (Dynamic):**
```
T<0-N>                                    # Per-tool commands (AceManager.register_tool_macros)
                                           # Not registered when register_tool_macros: False;
                                           # skipped per tool when a [gcode_macro T<n>] exists;
                                           # numbered from the tool base
                                           # Count depends on ace_count:
                                           # ace_count=1: T0-T3
                                           # ace_count=2: T0-T7
                                           # ace_count=3: T0-T11
                                           # ace_count=4: T0-T15
```

**Command Resolution Priority:**
```python
def ace_get_instance(gcmd):
    # Priority:
    # 1. INSTANCE=<n> parameter (explicit instance)
    # 2. TOOL=<tool> parameter (map tool to instance)
    # 3. Fallback to instance 0 if neither specified

def ace_get_instance_and_slot(gcmd):
    # Resolves both instance and slot:
    # 1. T=<tool> parameter → instance + slot
    # 2. INSTANCE=<n> INDEX=<n> parameters → explicit slot
```

### 10. Macros (`config/ace_macros_generic.cfg`, `config/printer_generic_macros.cfg`, per-printer `CUT_TIP`)

`ace_macros_generic.cfg` (included by every `ace_<printer>.cfg`) holds the
ACE hooks; `printer_generic_macros.cfg` holds PAUSE/RESUME; `CUT_TIP` comes
from `printer_K3.cfg` / `printer_K3M.cfg` / `printer_KS1.cfg` /
`printer_KS1M.cfg`, or on the Kobra X from the fork's `kx_multimaterial.cfg`.

**Key Macros:**

```gcode
[gcode_macro _ACE_PRE_TOOLCHANGE]          # ace_macros_generic.cfg
# Pre-toolchange preparation (homing is done before, by ACE_CHANGE_TOOL):
# - Save original heater target (pre-pause temp when paused) to _ACE_STATE
# - SAVE_GCODE_STATE, Z-hop (none while Z is unhomed)
# - Save part fan speed to _ACE_STATE, fan off
# - TO_THROW_POSITION (always)
# - Pick target temp: pre-pause > current target > inventory > min_extrude+30,
#   M109 if more than 10 °C below

[gcode_macro _ACE_POST_TOOLCHANGE]         # ace_macros_generic.cfg
# Post-toolchange finalization:
# - Heat to purge temp if needed
# - Purge: _ACE_PURGE if defined, else PURGE_IN_CHUNKS
# - Nozzle wipe unless startup toolchange or _ACE_PURGE owns it
# - Restore fan speed; restore heater target (M104 S0 if it was 0)
# - RESTORE_GCODE_STATE MOVE=1

[gcode_macro _ACE_PREPARE_FOR_RETRACTION]  # ace_macros_generic.cfg
# Heat if below min_extrude_temp, pre-cut retract, CUT_TIP, optional _ACE_AFTER_CUT

[gcode_macro CUT_TIP]                      # printer_<printer>.cfg
# Cut filament at cutter (Kobra 3 example):
# - Home if not all axes homed
# - CRITICAL: Z-lift BEFORE Y movement (prevents collision)
# - Uses G91 (relative) for Z-lift to avoid absolute position issues
# - Move to cutter position (X=0, Y=260)
# - Multiple extruder jabs to ensure clean cut (-2mm/+2mm cycles)
# - Move to flush position after cut
# - Safety: M400 waits ensure moves complete before next operation

[gcode_macro RESUME]                       # printer_generic_macros.cfg
# Resume after pause:
# - Reheat to the stored temperature
# - Reload T{active} whenever ACE is enabled and a tool is recorded (no
#   filament-position check); active = _ACE_STATE.active, or
#   the [ace] tool_changer's .tool when one is set, or ace_target_index when
#   it names an unconfirmed different tool (not with a tool changer)
# - Purge PURGE=<mm> (default 40, 0 skips): _RESUME_PURGE if defined, else
#   generic purge + wipe
# - BASE_RESUME, then _RESUME_REPRIME if defined
```

## USB Discovery & Instance-to-Hardware Topology Resolution

Covers `AceManager._resolve_daisy_chain_topology` / `_scan_ace_candidate_ports_with_retry`
(manager.py) and shared-bus discovery in `_initialize_shared_bus_transport` /
`_on_shared_bus_connected` (manager.py) + `Ace2BusSession` (ace2_bus.py).

**Core problem this solves:** logical instance number (0..ace_count-1, what
tool mapping/inventory/persistence key off) must map to the correct *physical*
ACE unit every boot, even though `/dev/ttyACMx` numbering is reassigned by
enumeration order/timing, not physical identity. Getting this wrong silently
binds one instance's inventory/RFID queries to the *wrong physical unit*
(observed bug: ACE[1]'s manually-set PETG got clobbered by ACE[2]'s RFID
spool after an ACE power-cycle + `restart klipper`).

**`ace_count` = number of physical ACE units (= logical instances), NOT the
number of USB serial ports.** A dedicated ACE1 unit consumes one port. A
chain of ACE2 units shares ONE USB-to-RS485 adapter/port for all of them,
addressed afterward by `device_id` — so port count can be less than
`ace_count` by design. Never conflate the two.

**Resolution order (`_resolve_daisy_chain_topology`, runs once in
`AceManager.__init__`):**
1. Scan `comports()` for ports matching a known ACE transport description,
   sort by physical USB location depth then lexicographically
   (`sort_ace_candidate_ports`) — this is what makes "instance N" mean "Nth
   physical position in the chain", independent of `/dev/ttyACMx` numbering.
2. Force dedicated (ACE1) candidates before shared-bus (ACE2) candidates,
   regardless of raw scan order (mixed chains must resolve ACE1-first).
3. Walk the ordered candidates assigning instance numbers sequentially; the
   first shared-bus candidate found backs *every remaining* instance slot
   (one physical port, N logical instances via device_id).
4. Fewer instances placed than `ace_count`: no mapping at all; each serial
   manager falls back to claim-protected index detection and keeps the
   location of its first connect as its known location. If an earlier unit
   is invisible at that connect, the instance binds its sibling's unit for
   the session; this is open, not yet fixed. An instance left on `ace1_json` by a late
   ACE2 adapter is re-typed by `redetect_transports()` (automatic pass, or
   `ACE_REDETECT`).

**Known location invisible (`find_connection_port`):** an instance whose
known location is not listed (unit in a watchdog reset gap, or moved to
another USB port) falls back to index matching. That fallback skips ports
opened by other instances (`_CONNECTED_PORTS`) and the locations the
topology bound to the other dedicated instances (`reserved_usb_locations`,
from `AceManager._reserved_usb_locations`), and counts both as chain
positions. The reservation is needed because a claim only exists once the
owner has opened its port: at boot an instance can look while its own unit
is in a reset gap and its sibling's unit is visible but not yet opened, and
would otherwise take it (seen on a CM4 host with two ACE1 units). Shared-bus locations are
not reserved: every instance on the bus uses that port. Proof:
`test_fallback_never_takes_the_unit_reserved_for_another_instance`,
`test_fallback_still_finds_a_unit_moved_to_an_unreserved_port`,
`test_a_reserved_unit_keeps_its_place_in_the_chain`.

**Why the scan retries (`_scan_ace_candidate_ports_with_retry`):** USB
enumeration is async relative to Klipper startup — a physically-present
device can simply be missing from `comports()` on the first read. Resolving
against an incomplete scan silently shifts every instance after the missing
one down by one slot (this was the actual root cause of the ACE[1]/ACE[2]
mixup above). So the scan polls instead of reading once:
- Fast path: stop as soon as `len(candidates) >= ace_count` (normal case,
  every instance has its own port).
- Otherwise wait for the candidate set to stay identical across 2
  consecutive polls ("stability") before finalizing — needed because a
  shared-bus port alone can never reach `ace_count` candidates (one port
  backs several instances), so count alone can't be the only stop condition.
  Do **not** stop the instant *any* shared-bus candidate appears — an
  earlier dedicated unit may simply not have enumerated yet, which would
  reproduce the exact bug being fixed.
- **Budget is deliberately short (~1.5s, not longer): ACE1 units self-reset
  on a ~2-3s watchdog if nothing talks to them**, and this scan runs before
  any `AceInstance`/serial connection exists, so an already-visible-but-idle
  ACE1 gets zero communication for the whole scan. Waiting longer than the
  watchdog risks the unit resetting (and re-enumerating) *during* the wait —
  making enumeration churn worse, not better. This can't fix races slower
  than the watchdog itself; that's an accepted residual limitation, not an
  oversight.
- Bounded by an attempt counter, not wall-clock deltas, so a reactor whose
  clock doesn't advance (mocked tests, exotic reactors) can't spin forever.
  `self.reactor.pause(...)` failures are swallowed (best-effort yield only)
  for the same reason.

**Shared-bus (ACE2) device discovery, after connect
(`_initialize_shared_bus_transport` / `_on_shared_bus_connected`):**
- `ace_count` again means every configured ACE2 unit on that bus must
  actually be found — no partial acceptance. The discovery loop tries all
  `len(shared_instances)` `DISCOVER_DEVICE` slots even if some don't answer
  (a single slow/flaky unit must not truncate discovery of the rest).
- `_on_shared_bus_connected` only starts instance setup/heartbeats when
  `ready_count == expected_count`. Anything less schedules a retry and
  starts *nothing* on that bus — a partially-available shared bus must never
  look "ready" to the rest of the system (a print relying on a spool behind
  an undiscovered unit must not silently proceed as if it were present).
- Retry is a **flat interval (3s), not exponential backoff** — missing
  units may need to be found again quickly, including mid-print after a
  reconnect; a growing/long backoff just delays recovery for no benefit.
- UID-to-instance bindings are persisted (`PersistentState`) so daisy-chain
  discovery order changing across reconnects doesn't reshuffle which
  logical instance a physical ACE2 unit maps to.

## Data Flow

### Tool Change Sequence

```
1. User Command: T3 (ACE_CHANGE_TOOL TOOL=3; homes toolchange_homing_axes if unhomed)
   ↓
2. AceManager.perform_tool_change(current=-1, target=3)
   - Set ace_target_index = 3 (in-flight, unconfirmed)
   - ensure_tool_slot_loaded(3): raise if the slot reports empty
   - _clear_parked_for(3); route_to_tool (loaded tool, else target)
   ↓
3. Plausibility Check (if sensors mismatch persisted state; before PRE)
   - _ensure_hot_for_recovery_unload(): heat nozzle if cold
   - smart_unload(keep_heater=True): clear stuck filament from path
   - G92 E0 + M400: flush stale extruder state after emergency unload
   ↓
4. Reselection of the loaded tool (current == target): return early when
   it is still loaded, else clear the path and continue to the load
   ↓
5. _ACE_PRE_TOOLCHANGE macro (Z-hop, fan off, throw position, heat)
   ↓
6. Unload Current Tool (if any; skipped for endless spool)
   - AceManager.smart_unload(current_tool, keep_heater=True)
   - Cut filament (CUT_TIP via _ACE_PREPARE_FOR_RETRACTION)
   - Retract to bowden
   - Validate sensors clear
   - Heater stays on (POST macro handles shutdown after load+purge)
   ↓
7. Load Target Tool
   - check_and_wait_for_spool_ready
   - Cold-nozzle guard: M109 if cold and target_temp known, else raise
   - route_to_tool(target, FEEDER=ACE unless intake_gated)
   - _feed_filament_into_toolhead: slot → toolhead sensor → nozzle
   ↓
8. Set ace_current_index = 3, clear ace_target_index = -1 (confirmed),
   _ACE_STATE.active = 3, reset runout baseline
   ↓
9. _ACE_POST_TOOLCHANGE macro
   - Purge filament (1.5x for endless spool)
   - Wipe nozzle
   - Restore temperature / shut off heater if done

If any step raises before step 8, perform_tool_change leaves
ace_target_index = 3 (see "In-Flight Toolchange Tracking" for who clears it).
```

### Runout Detection Flow

```
1. Toolhead Sensor Triggers (filament absent; intake sensor on intake_gated)
   ↓
2. RunoutMonitor._monitor_runout() (50ms interval)
   - Detects state change (present → absent)
   - Debounce: requires N consecutive absent readings (runout_debounce_count, default 1)
   - Guards: not during toolchange, printing active, detection enabled
   - Tracks previous sensor state for transition detection
   - Confirmed: stop the file (send_pause_command), queue
     _ACE_MONITOR_EVENT EVENT=runout behind the running G-code command
   ↓
3. RunoutMonitor._handle_runout_detected(tool_index), in that command
   - Sets runout_handling_in_progress flag
   - Resets sensor baseline to prevent repeated triggers
   ↓
4. RunoutMonitor._pause_for_runout()
   - Execute PAUSE command (Klipper pause macro)
   ↓
5. Disable the runout tool's feed assist; with an intake transfer,
   park_after_runout() (a slot still reading filament blocks endless spool)
   ↓
6. Show Interactive Mainsail Prompt (always)
   - Display runout details (instance, slot, material, color)
   - Buttons: Retry T<n>, Extrude/Retract 100mm, Resume, Cancel Print
   ↓
7. Check Endless Spool Enabled
   - Query ace_endless_spool_enabled from saved_variables
   ↓
8a. If Endless Spool DISABLED:
   - Stay paused, wait for user to refill spool
   - User must click RESUME after refilling
   ↓
8b. If Endless Spool ENABLED:
   - EndlessSpool.find_exact_match(tool_index) (mode-aware: exact/material/next)
   - Search all instances according to match mode
   ↓
9a. If NO MATCH Found:
   - Stay paused, prompt remains visible
   - User must refill or load matching material
   ↓
9b. If MATCH Found:
   - Close prompt automatically
   - EndlessSpool.execute_swap(from_tool, to_tool), up to 3 candidates
   - Mark old slot status empty
   - Execute tool change with is_endless_spool=True
   - Skip unload (already empty), perform 1.5x purge
   - RESUME PURGE=0
   ↓
10. Finally: Clear runout_handling_in_progress flag

**Note on Color Preservation:**
While printing/paused, color/material/temp are preserved when a slot reports
empty, allowing the system to restore previous settings if the same spool is
reinserted. This also enables endless spool matching based on the previous
spool's color/material metadata.
```

## State Management

### Global State (saved_variables.cfg)

```python
ace_filament_pos: str               # "bowden" | "splitter" | "toolhead" | "nozzle"
ace_current_index: int              # Last CONFIRMED loaded tool (-1 = none)
ace_target_index: int               # In-flight/unconfirmed toolchange target (-1 = none)
ace_endless_spool_enabled: bool     # Endless spool active
ace_endless_spool_match_mode: str   # Match mode: "exact" | "material" | "next"
ace_global_enabled: bool            # ACE system enabled
ace_parked_tools: List[int]         # Tools parked at the toolhead intake
ace_tool_base: int                  # Tool base the saved tool numbers were written under

# Per-instance (persisted)
ace_inventory_0: List[Dict]         # Instance 0 slots
ace_inventory_1: List[Dict]         # Instance 1 slots
# ... etc
ace_feed_assist_index_<n>: int      # Instance n's feed assist slot (-1 = none)

# Per shared ACE2 bus
ace2_bus_bindings_<ids>: Dict       # UID-to-instance bindings (ACE_RESET_SHARED_BUS_BINDINGS)
```

### Runtime State (AceManager)

```python
toolchange_in_progress: bool        # Tool change active (blocks runout)
sensors: Dict[str, Sensor]          # Sensor objects
runout_monitor: RunoutMonitor       # Owns runout_detection_active,
                                    #   prev_toolhead_sensor_state, last_printing_active
                                    #   (see RunoutMonitor "State Tracking")
```

### Runtime State (AceInstance)

```python
inventory: List[Dict]               # Slot metadata (runtime copy)
_feed_assist_index: int             # Current feed assist slot (-1 = none)
_pending_feed_assist_restore: int   # Slot pending restoration after reconnect (-1 = none)
_info: Dict                         # ACE hardware status
serial_mgr: AceSerialManager        # Communication handler
feed_assist_active_after_ace_connect: bool  # Restore feed assist on reconnect (config)
slot_park_state: List[str]          # Per slot "unknown" | "parked" | "loaded" (not persisted;
                                    #   status slots[i]["park_state"])
```

### Inventory Slot Structure

Each slot in the inventory contains:

```python
{
    "status": str,      # Normalized slot state ("ready", "empty", "feeding", ...)
    "color": List[int], # [R, G, B] - preserved when empty while printing/paused
    "material": str,    # e.g. "PLA" - preserved when empty while printing/paused
    "temp": int,        # Print temperature - preserved when empty while printing/paused
    "rfid": bool,       # True if data came from RFID tag - cleared when empty
    
    # Optional RFID fields (cleared when slot becomes empty):
    "icon_type": int,       # Tag icon type
    "extruder_temp": Dict,  # {"min": int, "max": int}
    "hotbed_temp": Dict,    # {"min": int, "max": int}
    "diameter": float,      # Filament diameter in mm
    "sku": str,             # Spool SKU
    "brand": str,           # Brand name
    "total": int,           # Total spool length (mm)
    "current": int,         # Remaining length (mm)
}
```

### Slot Empty Transition Behavior

When the hardware reports a slot `empty` (`AceInstance._status_update_callback`):

| Field | Behavior | Reason |
|-------|----------|--------|
| `status` | Set to `"empty"` | Hardware reports no filament |
| `color` | **Preserved** while printing/paused, else `[0, 0, 0]` | Allows auto-restore / endless spool matching mid-print |
| `material` | **Preserved** while printing/paused, else `""` | Same |
| `temp` | **Preserved** while printing/paused, else `0` | Same |
| `rfid` | Set to `False` | No RFID tag present |
| `extruder_temp`, `hotbed_temp`, `diameter` | **Cleared** | RFID data no longer valid |
| `sku`, `brand`, `icon_type`, `total`, `current` | **Cleared** | RFID data no longer valid |

`ACE_SET_SLOT ... EMPTY=1` replaces the slot with
`{"status": "empty", "color": [0, 0, 0], "material": "", "temp": 0, "rfid": False}`
(nothing preserved).

**Display Behavior** (ACE_QUERY_SLOTS):
- Empty slots show `-----` for status and `Empty` for material
- RGB color shown as RGB(r,g,b) even when empty
- RFID column shows `----` when no RFID tag present

**Rationale**: Core metadata (color/RGB, material, temp) is preserved mid-print so that if the same
spool is reinserted, the slot auto-restores to `ready` with its previous settings.
RFID-specific fields are cleared because they only apply when an RFID-tagged spool
is physically present.

**Auto-Restore on Spool Swap:**
```
1. Slot 0: status=ready, material=PLA, color=RGB(255,0,0), temp=210
2. Runout detected while printing → status=empty (material/color/temp preserved)
3. User inserts NEW spool → ACE hardware detects filament
4a. IF RFID present: All fields updated from RFID tag (material, RGB, temp, etc.)
4b. IF NO RFID: Slot restores to ready with preserved material/color/temp
5. Endless spool can match based on preserved metadata
```


## Configuration Example
This example is just for reference; `[ace]` lives in `config/ace_<printer>.cfg` (e.g. ace_KS1.cfg, ace_K3.cfg) - check there for live values.

```ini
[ace]
ace_count: 1
protocol: auto                               # auto | ace1 | ace2 (default: auto-detect)
baud: auto                                   # 115200 for ACE1, 230400 for ACE2

# Tube Lengths
parkposition_to_toolhead_length: 800
parkposition_to_rdm_length: 150
toolchange_load_length: 2000

# Feeding Speeds
feed_speed: 60
retract_speed: 50
incremental_feeding_length: 100
incremental_feeding_speed: 60
extruder_feeding_length: 10
extruder_feeding_speed: 8
toolhead_slow_loading_speed: 5
toolhead_full_purge_length: 85

# Purge Settings
default_color_change_purge_length: 50
default_color_change_purge_speed: 300
purge_max_chunk_length: 250
purge_multiplier: 1.0

# Safety & Misc
total_max_feeding_length: 2600
pre_cut_retract_length: 2
heartbeat_interval: 1.0
max_dryer_temperature: 55
feed_assist_active_after_ace_connect: True   # Restore feed assist after ACE reconnect (deferred until first successful heartbeat)
feed_assist_off_when_idle: True              # Stop feed assist on Klipper's idle timeout, restore it on the next toolhead activity
stop_ace_on_shutdown: True                   # Stop feed assist / running feed+retract on M112 or fatal shutdown
stop_dryer_on_shutdown: False                # Also stop the dryer on M112 or fatal shutdown
runout_debounce_count: 1                     # Consecutive absent sensor readings before confirming runout (1 = no debounce)
```
### Debug Commands

```gcode
ACE_DEBUG_SENSORS                  # Check sensor states
ACE_DEBUG_STATE                    # Check manager state
ACE_GET_STATUS INSTANCE=0          # Query ACE hardware (compact JSON)
ACE_GET_STATUS INSTANCE=0 VERBOSE=1 # Query ACE hardware (detailed output)
```

## Moonraker `lane_data` Sync Architecture (Orca Filament Sync)

### Purpose

This feature publishes ACE slot metadata into Moonraker's database namespace
(`lane_data`) so Orca can pull filament lane info using its Moonraker adapter.

### Module Documentation

- `extras/ace/moonraker_lane_sync.py`
  - Implements `MoonrakerLaneSyncAdapter`.
  - Builds lane payload from all ACE instances and writes Moonraker DB items.
- `extras/ace/config.py`
  - Adds `moonraker_lane_sync_*` settings.
- `extras/ace/manager.py`
  - Creates adapter once during manager init.
  - Triggers sync on startup and whenever inventory persistence occurs;
    forced syncs at `klippy:ready` and print end (`_ACE_HANDLE_PRINT_END`).
- Sync runs on a background worker thread (blocking HTTP off the reactor).
  Non-forced syncs are skipped while printing/paused (one deferred sync is
  scheduled for when the print ends) and when the payload is unchanged.

### Data Flow

```
ACE heartbeat/status response
  -> AceInstance._status_update_callback()
     -> inventory changed?
        -> manager._sync_inventory_to_persistent(instance_num)
           -> PersistentState (existing inventory persistence)
           -> manager._sync_moonraker_lane_data(...)
              -> MoonrakerLaneSyncAdapter.sync_now(...)
                 -> GET existing namespace
                 -> POST changed lane keys
                 -> DELETE stale lane keys
```

Additionally, manager does a forced sync on `klippy:ready` to populate the
initial `lane_data` snapshot.

### Lane Mapping & Payload Rules

- Lane index: `instance.tool_offset + local_slot`.
- DB key: `lane{index+1}` (`lane1`, `lane2`, ...).
- Required payload fields:
  - `lane` (0-based string)
  - `material`
  - `color` (`#RRGGBB`)
  - `scan_time`, `td` (always empty strings)
- Optional payload fields:
  - `nozzle_temp`
  - `bed_temp`
  - `vendor` (RFID brand/manufacturer when present)
  - `sku` (RFID SKU/part number)
  - `spool_id`
- Empty slots are still published with the same lane index and empty
  `material`/`color`.
- `spool_id` is derived from `sku` when it is a numeric value; non-numeric SKUs are still published for
  slicer-side matching but won't become a `spool_id`.
- Unknown/placeholder materials can be filtered or remapped via
  `moonraker_lane_sync_unknown_material_mode` (`passthrough`/`empty`/`map`)
  and its marker/map settings.

### Printer-side lane writer (Kobra X)

A printer whose tools are not all ACE slots publishes the lanes itself: the
Kobra X's `[kx_filament]` (Kobra Klipper fork) maps printer `T<n>` onto
turret inlets, direct-fed ones included. ACEPRO then keeps
`moonraker_lane_sync_enabled: False` (two writers delete each other's lanes)
and offers its entries instead, with no import either way:

- `ace_state` status `lanes`: `MoonrakerLaneSyncAdapter.lane_entries()`, the
  entries above as a list in slot order (first unit's slot 0 first), built
  also with the sync off.
- Event `ace:lanes_changed`: sent from `manager._sync_moonraker_lane_data()`
  on every call, before the sync itself, so a disabled sync still announces
  the change.
- `ace_state` status `lane_sync_enabled`: whether this driver writes
  `lane_data` itself, so the printer-side writer can refuse to start as a
  second one.
- `ace_state` status `toolchange_in_progress`: the guarded operations'
  flag, so a printer-side tag reader polls only while none runs.
- `ace_state` status `box_tag_tools`: the tools whose loaded spool the box
  identified by its own tag; a manual slot setting there is overwritten by
  the box's next identify, so a printer-side reader does not offer them.

Proof: `test_lane_entries_are_indexed_by_ace_tool_even_with_sync_disabled`,
`test_lane_change_is_announced_with_moonraker_sync_disabled`,
`test_status_carries_the_lane_entries`,
`test_status_tells_whether_this_driver_writes_the_lanes`.

`ace_state` status `endless_spool_next_tool`: the tool a runout of the
loaded tool would swap to now (`EndlessSpool.predict_next_tool`, the runout
search without its per-slot log lines, as it runs on every 0.25 s status
poll), -1 when endless spool is off, no tool is loaded, nothing matches or a
toolchange is in progress (slots then read `searching`/`empty`). A
prediction: inventory may change before the runout. Proof:
`TestPredictNextTool`, `TestEndlessSpoolNextTool`.

### Toolhead transfer strategies (`toolhead_strategy`)

How a filament is moved between the ACE's park position and the toolhead
sensor. Decided once per printer in the ACE config.

- `sensor_push` (default): the ACE pushes to the toolhead sensor, the
  extruder then feeds fixed lengths; an unload runs fixed lengths on both.
  Code: `AceInstance._feed_to_toolhead_with_extruder_assist`, the
  coordinated retract in `AceManager.smart_unload`.
- `intake_gated` (`extras/ace/intake_gated.py`): for an extruder gear
  between two sensors. Load: ACE feeds until the intake sensor counts, the
  extruder pulls until the toolhead sensor triggers. Unload: the extruder
  retracts until the toolhead sensor clears and on until the intake has not
  counted for `intake_clear_length` (the sensor is behind the gear, so its
  clearing leaves the tip in the gear), then the ACE pulls back. The
  configured lengths are limits. An unload that finds the toolhead sensor
  already clear routes with `FEEDER=ACE` before the ACE pulls alone.
  Runout: a spool's end passes the intake in front of the gear while the
  toolhead sensor behind it stays covered by the rest of the filament, so
  with an intake that reports presence (`intake_present()`) the runout
  monitor reads `SENSOR_RUNOUT` from it (`get_switch_state(SENSOR_RUNOUT)`;
  the toolhead sensor everywhere else). After the pause
  `park_after_runout` cuts and retracts the old piece off the toolhead
  sensor without marking the tool parked, so Retry T<n> and endless spool
  find it unloaded; the next load through that path pulls
  `runout_reload_length` past the sensor, the intake counting, so the
  refilled filament - not the old piece - is in the gear. A slot that still
  reads filament is a break or a jam: pause, no endless spool. Rejected alternative: printer-side
  load/unload macros - the same sequence fits other toolheads with an
  encoder in front of the gear, so it lives here.
- Seams: `AceInstance._feed_filament_into_toolhead` (load) and the
  sensor-triggered branch of `AceManager.smart_unload`; everything around
  them (temperatures, purge, state, runout) is shared. `AceManager.transfers`
  maps instance numbers to their `IntakeGatedTransfer`.
- Intake sensor: the printer object named by `filament_intake_sensor_name`,
  offering `intake_edges()` - a growing count of filament movement in the
  path in front of the extruder (Kobra X: `kx_clog_check`, the encoder of
  the turret's inlet).
- Parking (`AceManager.park_tool`, `ACE_CHANGE_TOOL TOOL=-1 PARK=1`): cut,
  then the extruder retracts only until the toolhead sensor clears; the ACE
  does not pull, the tip stays in the gear, and the tool is recorded in the
  saved variable `ace_parked_tools`. Feed assist is told to stop before the
  cut and awaited after it (`_send_feed_assist_stop` /
  `_await_feed_assist_stopped`); a failed cut turns it back on. Its next
  load is a short extruder pull with feed assist already on - no ACE feed
  command - (`IntakeGatedTransfer.load(parked=True)`), falling back to the
  normal feed. Every extruder move of the driver is handed to the steppers at once
  (`extruder_move`): Klipper's look-ahead would hold it back, and a
  sensor-stopped stretch would run on past the sensor. Park and resume log the distance they moved. The printer side asks for a park; only it knows that its toolhead
  can hold a filament out of the way (Kobra X: the turret leaves the
  inlet). `toolhead_paths` says whether a parked filament blocks other
  tools - literally, or as the name of a printer object asked through its
  `tools_share_path()` (Kobra X: `kx_toolchanger`, from its inlet table): The same object may offer `ace_tool_at_toolhead()`:
  when no tool is on record, an unload asks it which filament the toolhead
  holds (`AceManager.tool_at_toolhead`). Without an answer an intake-gated
  toolhead refuses to identify the tool by test retracts
  (`_identify_unrecorded_tool`): its extruder clears the toolhead sensor
  whichever slot is tried. The layouts: `shared` (default, the tools meet in one tube) - it is fully
  unloaded before another tool loads (`_clear_parked_for`); `per_tool` -
  it stays. A full `smart_unload` of a tool ends its park. The same key
  picks how far the ACE pulls on a full unload (`config.park_pull_length`):
  `parkposition_to_toolhead_length` (the tube back to behind the hub) or
  `toolhead_clear_length` (just clear of the toolhead) - two keys, so that
  rearranging the tubes changes `toolhead_paths` and no length. Decided against:
  parking from `perform_tool_change` on its own - a single-gear toolhead
  cannot hold a parked filament out of the next one's way. Proof:
  `tests/test_intake_parking.py`.
- Rollback assist (`extras/ace/rollback_assist.py`): an ACE2 clamps the
  filament while idle, so an extruder-only retract slips against it and
  moves the filament only part of the way. Unload and park run that
  retract inside `rollback_assist()`: `FEED_OR_ROLLBACK` mode 3, length and speed 0, then
  `STOP_FEED_OR_ROLLBACK` and `wait_ready` however the retract ends - the
  sequence Anycubic's firmware runs (avata_main 2.0.2.2, 0x01257778). The
  protocol decides: `build_start_rollback_assist_request` is None for an
  ACE1, which lets go by itself. A refused start raises before the
  extruder moves. After it, the unload pulls an ACE2's filament out
  slowly before the full-speed pull back (`slow_first_unwind`: 40 mm at
  4 mm/s, stock's "low speed unwind" before its "high speed unwind" at
  50 mm/s; 0x0125d6a8, 0x0125f5fc). Stock repeats the slow pull until the
  inlet switch clears; here the extruder has cleared it already, so it is
  made once, as stock's first try is. Proof: `tests/test_rollback_assist.py`.
- Proof: `tests/test_intake_gated.py`, `tests/test_intake_gated_wiring.py`.

### Printer-side path selection (`_ACE_ROUTE_TOOL`)

A toolhead with several filament paths behind one extruder (the Kobra X
turret) must have a tool's path in front of the extruder and the toolhead
sensor before this driver moves that tool's filament. The driver does not
know the paths; it announces the tool and the printer config acts.

- `AceManager.route_to_tool(tool)` runs `_ACE_ROUTE_TOOL TOOL=<global tool>`
  when `[gcode_macro _ACE_ROUTE_TOOL]` exists; without the macro, or for
  tool -1, it does nothing. An error from the macro propagates and stops
  the operation before any feed.
- `route_to_tool(tool, FEEDER_ACE)` adds `FEEDER=ACE`: the ACE alone moves
  the filament up to the toolhead sensor while the extruder stands still,
  so the path must be open (the Kobra X turret's engaged gear holds a
  filament in front of the sensor). Without `FEEDER` the extruder moves it.
- Call sites: `perform_tool_change` (the loaded tool before the sensor
  plausibility check, or the target when nothing is loaded; the target with
  `FEEDER=ACE` before the load), `_feed_to_toolhead_with_extruder_assist`
  (once the sensor has the filament, before the extruder pulls),
  `smart_unload` with a known tool, `smart_load` when it verifies at the
  toolhead sensor (`FEEDER=ACE`), `full_unload_slot` for the loaded tool.
  Raw `ACE_FEED`/`ACE_RETRACT` and the cycling unload of an unknown tool do
  not route.
- With `toolhead_strategy: intake_gated` the route before a load is plain
  (`FEEDER=ACE` is not used): the extruder pulls the filament to the sensor.
- A load that does not reach the toolhead sensor is repeated
  `toolhead_load_retries` times (default 0): 150 mm back, `FEEDER=ACE`
  routed again, feed again. A feed the ACE aborted itself (slot
  `gear_err`, `FeedAbortedByFirmware`) is retried without the pull-back:
  the filament is still in the gears, and a pull-back after an early stall
  takes it out of their reach.
- `toolchange_homing_axes` (default `xyz`): the axes `ACE_CHANGE_TOOL` homes
  first when they are unhomed (`commands.toolchange_homing_script`);
  `_ACE_PRE_TOOLCHANGE` skips its Z lift while Z is unhomed. Kobra X: `x`.
- `_ACE_POST_TOOLCHANGE` hands the purge to the optional `_ACE_PURGE` macro
  (`PURGE=<mm> SPEED=<mm/min>`) and then skips its own nozzle wipe (Kobra X:
  stock's sweep and throw into the bin).
- `_ACE_PREPARE_FOR_RETRACTION` runs the optional `_ACE_AFTER_CUT` macro
  between `CUT_TIP` and the unload retract (Kobra X: to the purge position).
- The printer side reads the loaded tool back from `ace_state` status
  `current_index`.

Proof: `tests/test_tool_route_hook.py`.

### Tool numbering behind a printer-side tool changer

The ACE's tools are numbered as the printer numbers them. A printer-side tool
changer that puts its own tools first (Kobra X: `[kx_toolchanger]`, direct-fed
turret inlets) owns the number of the first ACE slot and returns it from
`ace_tool_offset()`; three direct inlets make the first unit `T3-T6`, a
second unit `T7-T10`. `[ace] tool_changer` names that object
(`AceManager._tool_changer()`, a name no object answers to is a config
error); without the option the ACE starts at `T0` and no object is asked.
`ace_state` publishes the name and the base (`tool_changer`, `tool_base`).

- `tool_base.apply_tool_base()` reads it at `klippy:connect`, before any
  `klippy:ready` handler reads a tool number, and sets
  `config.set_tool_base()`. Every number ACEPRO takes or shows follows: `T=`
  and `TOOL=` of its commands, `ACE_QUERY_SLOTS`, its messages, `ace_state`
  `current_index`/`target_index`, the lane numbers, the `_ACE_ROUTE_TOOL`
  hook. The printer-side tool changer sends and reads the same numbers.
- Code that maps a tool number to a unit and slot goes through `config.py`
  (`get_tool_offset`, `get_instance_from_tool`, `get_local_slot`); code
  that cannot (endless spool's wrap-around, the runout monitor's
  resolution, range checks) starts from the base, never from 0.
- Saved tool numbers (`ace_current_index`, `ace_target_index`,
  `ace_parked_tools`) carry the base they were written under in
  `ace_tool_base` and are moved to the current one at start, so a changed
  tool changer layout keeps the loaded tool.
- The KlipperScreen panel reads the base from `ace_state` `tool_base`,
  numbers its slots from it and shows and sends those numbers unchanged.
  RESUME (`printer_generic_macros.cfg`) reads the loaded tool from
  `printer[ace_state.tool_changer].tool`.
- The same object answers one more question, at sensor setup:
  `tool_base.rdm_in_ace_path()` asks `ace_rdm_in_path()`, and a False
  (Kobra X `topology: combo`, a tube per inlet) leaves a configured RDM
  sensor out of `sensors`, so the driver runs its RDM-less paths. Without
  the object, or with one that has no such method, `[ace]` decides.

Rejected: translating at the edges (commands and messages in printer
numbers, ACE numbers inside). The numbering already had a per-unit start
for daisy-chained units; a base on that start moves every number at once,
where the edge translation needed every message site converted by hand.

Proof: `tests/test_tool_base.py`, `TestToolBase` in
`tests/test_config_utils.py`,
`tests/test_klipperscreen_printer_tool_numbers.py`.

### Config (`[ace]`)

```ini
moonraker_lane_sync_enabled: True           # default on (set False to disable Moonraker writes)
moonraker_lane_sync_url: http://127.0.0.1:7125
moonraker_lane_sync_namespace: lane_data
moonraker_lane_sync_api_key:                # optional
moonraker_lane_sync_timeout: 2.0
moonraker_lane_sync_unknown_material_mode: passthrough   # passthrough|empty|map (default empty)
moonraker_lane_sync_unknown_material_markers: ???,unknown,n/a,none
moonraker_lane_sync_unknown_material_map_to: PLA         # used when mode=map (default "")
```

## Test & Debug (Moonraker DB)

1. Ensure `moonraker_lane_sync_enabled: True` in `[ace]` (default), then restart after changes.
2. Read namespace content:

```bash
curl -s "http://127.0.0.1:7125/server/database/item?namespace=lane_data" | jq .
```

Expected:
- `.result.namespace` is `lane_data`
- `.result.value` contains `lane1`, `lane2`, ... entries

Check just the keys to spot stray entries:

```bash
curl -s "http://127.0.0.1:7125/server/database/item?namespace=lane_data" \
| jq -r '.result.value | keys[]'
```

3. Human-readable lane summary:

```bash
curl -s "http://127.0.0.1:7125/server/database/item?namespace=lane_data" \
| jq -r '.result.value | to_entries[] | "\(.key): T\(.value.lane) material=\(.value.material // "") color=\(.value.color // "") nozzle=\(.value.nozzle_temp // "-") bed=\(.value.bed_temp // "-")"'
```

4. Watch updates while changing slots (`ACE_SET_SLOT`, RFID updates, load/unload):

```bash
watch -n1 'curl -s "http://127.0.0.1:7125/server/database/item?namespace=lane_data" | jq ".result.value"'
```

5. If Moonraker requires API key:

```bash
curl -s -H "X-Api-Key: YOUR_KEY" \
  "http://127.0.0.1:7125/server/database/item?namespace=lane_data" | jq .
```

6. Cleanup (stray/stale keys):

- Delete a single key safely (handles spaces/quotes):

```bash
curl -s -X DELETE --get \
  --data-urlencode "namespace=lane_data" \
  --data-urlencode "key=lane7" \
  http://127.0.0.1:7125/server/database/item
```

- Delete all keys in the namespace:

```bash
curl -s "http://127.0.0.1:7125/server/database/item?namespace=lane_data" \
| jq -r '.result.value | keys[]' \
| while IFS= read -r key; do
    curl -s -X DELETE --get \
      --data-urlencode "namespace=lane_data" \
      --data-urlencode "key=${key}" \
      http://127.0.0.1:7125/server/database/item >/dev/null
  done
```

Troubleshooting:
- If namespace is empty, verify `moonraker_lane_sync_enabled`.
- Trigger inventory-changing events (`ACE_SET_SLOT`, slot status change) or do
  `FIRMWARE_RESTART`.
- Check Klipper logs for `Moonraker lane sync unavailable` warnings.
