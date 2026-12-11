"""
Test suite for startup tool-state validation.

Tests AceManager._validate_startup_tool_state() which cross-references
the persisted ace_current_index / ace_filament_pos against live sensor
readings at startup to detect stale state caused by manual filament
removal while the printer was powered off.
"""

import unittest
from unittest.mock import Mock, patch

from ace.manager import AceManager
from tests.kalico_gcode_fake import KalicoGCodeFake, FakeMutex
from ace.config import (
    ACE_INSTANCES,
    INSTANCE_MANAGERS,
    SLOTS_PER_ACE,
    SENSOR_TOOLHEAD,
    SENSOR_RDM,
    FILAMENT_STATE_BOWDEN,
    FILAMENT_STATE_SPLITTER,
    FILAMENT_STATE_TOOLHEAD,
    FILAMENT_STATE_NOZZLE,
)


class TestValidateStartupToolState(unittest.TestCase):
    """Tests for _validate_startup_tool_state."""

    def setUp(self):
        ACE_INSTANCES.clear()
        INSTANCE_MANAGERS.clear()

        self.mock_config = Mock()
        self.mock_printer = Mock()
        self.mock_reactor = Mock()
        self.mock_gcode = Mock()
        self.mock_save_vars = Mock()

        self.mock_config.get_printer.return_value = self.mock_printer
        self.mock_printer.get_reactor.return_value = self.mock_reactor
        self.mock_reactor.monotonic.return_value = 0.0
        self.mock_reactor.register_timer = Mock(return_value=None)

        self.variables = {
            "ace_global_enabled": True,
            "ace_current_index": -1,
            "ace_filament_pos": FILAMENT_STATE_BOWDEN,
        }
        self.mock_save_vars.allVariables = self.variables

        # print_stats defaults to idle
        self.mock_print_stats = Mock()
        self.mock_print_stats.get_status.return_value = {"state": "standby"}

        def lookup(name, default=None):
            if name == "gcode":
                return self.mock_gcode
            if name == "save_variables":
                return self.mock_save_vars
            if name == "output_pin ACE_Pro":
                pin = Mock()
                pin.get_status = Mock(return_value={"value": 1})
                return pin
            if name == "print_stats":
                return self.mock_print_stats
            return default

        self.mock_printer.lookup_object.side_effect = lookup

        def getint(key, default=None):
            vals = {"ace_count": 1, "baud": 115200}
            val = vals.get(key, default)
            return int(val) if val is not None else default

        def getfloat(key, default=None):
            val = {"purge_multiplier": "1.0"}.get(key, default)
            return float(val) if val is not None else default

        def get(key, default=None):
            return {
                "filament_runout_sensor_name_rdm": "return_module",
                "filament_runout_sensor_name_nozzle": "toolhead_sensor",
            }.get(key, default)

        def getboolean(key, default=None):
            return {
                "feed_assist_active_after_ace_connect": True,
                "rfid_inventory_sync_enabled": True,
                "ace_connection_supervision": True,
                "moonraker_lane_sync_enabled": False,
            }.get(key, default if default is not None else False)

        self.mock_config.getint.side_effect = getint
        self.mock_config.getfloat.side_effect = getfloat
        self.mock_config.get.side_effect = get
        self.mock_config.getboolean.side_effect = getboolean

    def _instance_factory(self, instance_num, instance_config, printer, ace_enabled, **kwargs):
        inst = Mock()
        inst.instance_num = instance_num
        inst.SLOT_COUNT = SLOTS_PER_ACE
        inst.tool_offset = instance_num * SLOTS_PER_ACE
        inst.serial_mgr = kwargs.get("serial_mgr", Mock())
        inst.filament_runout_sensor_name_nozzle = "toolhead_sensor"
        inst.filament_runout_sensor_name_rdm = "return_module"
        inst.inventory = [{"status": "ready"} for _ in range(SLOTS_PER_ACE)]
        return inst

    def _build_manager(self):
        with patch("ace.manager.AceInstance", side_effect=self._instance_factory), \
             patch("ace.manager.EndlessSpool"), \
             patch("ace.manager.RunoutMonitor"):
            manager = AceManager(self.mock_config, dummy_ace_count=1)
        # Only count reactor pauses made by the code under test.
        self.mock_reactor.pause.reset_mock()
        return manager

    # ------------------------------------------------------------------
    # No-op early returns
    # ------------------------------------------------------------------

    def test_noop_when_no_tool_loaded(self):
        """No action when ace_current_index is -1."""
        self.variables["ace_current_index"] = -1
        self.variables["ace_filament_pos"] = FILAMENT_STATE_BOWDEN
        manager = self._build_manager()
        # Provide a sensor so we know the guard isn't just the sensor check
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        # State unchanged
        self.assertEqual(self.variables["ace_current_index"], -1)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_BOWDEN)

    def test_noop_when_filament_pos_is_bowden(self):
        """No action when filament_pos already 'bowden' even with tool set."""
        self.variables["ace_current_index"] = 3
        self.variables["ace_filament_pos"] = FILAMENT_STATE_BOWDEN
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        # Tool index not touched
        self.assertEqual(self.variables["ace_current_index"], 3)

    def test_noop_when_no_sensors_registered(self):
        """No action when sensors dict is empty (ACE disabled)."""
        self.variables["ace_current_index"] = 5
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        manager = self._build_manager()
        # sensors dict stays empty — simulates ACE Pro disabled path
        manager.sensors.clear()

        manager._validate_startup_tool_state()

        # State must NOT be touched
        self.assertEqual(self.variables["ace_current_index"], 5)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_NOZZLE)

    # ------------------------------------------------------------------
    # Skip during active/paused print
    # ------------------------------------------------------------------

    def test_skipped_when_printing(self):
        """No state reset while printer is actively printing."""
        self.variables["ace_current_index"] = 2
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        self.mock_print_stats.get_status.return_value = {"state": "printing"}

        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], 2)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_NOZZLE)
        self.mock_gcode.respond_info.assert_any_call(
            "ACE: Startup validation skipped — printer is printing"
        )

    def test_skipped_when_paused(self):
        """No state reset while printer is paused."""
        self.variables["ace_current_index"] = 1
        self.variables["ace_filament_pos"] = FILAMENT_STATE_SPLITTER
        self.mock_print_stats.get_status.return_value = {"state": "paused"}

        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], 1)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_SPLITTER)
        self.mock_gcode.respond_info.assert_any_call(
            "ACE: Startup validation skipped — printer is paused"
        )

    # ------------------------------------------------------------------
    # Sensor confirms filament → state is plausible, no reset
    # ------------------------------------------------------------------

    def test_no_reset_when_toolhead_sensor_triggered(self):
        """Toolhead sensor shows filament → state is valid."""
        self.variables["ace_current_index"] = 5
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=True)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], 5)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_NOZZLE)

    def test_no_reset_when_rdm_sensor_triggered(self):
        """RDM sensor shows filament (toolhead clear) → state is valid."""
        self.variables["ace_current_index"] = 3
        self.variables["ace_filament_pos"] = FILAMENT_STATE_SPLITTER
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)
        manager.sensors[SENSOR_RDM] = Mock(filament_present=True)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], 3)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_SPLITTER)

    def test_no_reset_when_both_sensors_triggered(self):
        """Both sensors show filament → state is valid."""
        self.variables["ace_current_index"] = 0
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=True)
        manager.sensors[SENSOR_RDM] = Mock(filament_present=True)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], 0)

    # ------------------------------------------------------------------
    # Core: stale state reset when all sensors clear
    # ------------------------------------------------------------------

    def test_resets_state_when_all_sensors_clear_nozzle(self):
        """Stale nozzle state reset when both sensors are clear."""
        self.variables["ace_current_index"] = 5
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)
        manager.sensors[SENSOR_RDM] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], -1)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_BOWDEN)

    def test_resets_state_when_all_sensors_clear_splitter(self):
        """Stale splitter state reset when both sensors are clear."""
        self.variables["ace_current_index"] = 2
        self.variables["ace_filament_pos"] = FILAMENT_STATE_SPLITTER
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)
        manager.sensors[SENSOR_RDM] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], -1)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_BOWDEN)

    def test_resets_state_when_all_sensors_clear_toolhead(self):
        """Stale toolhead state reset when both sensors are clear."""
        self.variables["ace_current_index"] = 7
        self.variables["ace_filament_pos"] = FILAMENT_STATE_TOOLHEAD
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)
        manager.sensors[SENSOR_RDM] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], -1)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_BOWDEN)

    def test_resets_state_toolhead_only_no_rdm(self):
        """Reset works when only toolhead sensor exists (no RDM)."""
        self.variables["ace_current_index"] = 0
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)
        # No RDM sensor registered at all

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], -1)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_BOWDEN)

    def test_emits_warning_message_on_reset(self):
        """Verify the user-visible warning message is emitted."""
        self.variables["ace_current_index"] = 5
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)
        manager.sensors[SENSOR_RDM] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        # Check that at least one respond_info call mentions the warning
        found = False
        for call_args in self.mock_gcode.respond_info.call_args_list:
            msg = call_args[0][0]
            if "STARTUP VALIDATION" in msg and "T5" in msg and "bowden" in msg.lower():
                found = True
                break
        self.assertTrue(found, "Expected startup validation warning message not found")

    def test_emits_confirmation_when_sensors_agree(self):
        """Verify confirmation log when sensors agree with state."""
        self.variables["ace_current_index"] = 3
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=True)

        manager._validate_startup_tool_state()

        found = False
        for call_args in self.mock_gcode.respond_info.call_args_list:
            msg = call_args[0][0]
            if "confirmed by sensors" in msg and "T3" in msg:
                found = True
                break
        self.assertTrue(found, "Expected sensor confirmation message not found")

    # ------------------------------------------------------------------
    # Edge cases
    # ------------------------------------------------------------------

    def test_print_stats_unavailable_assumes_idle(self):
        """When print_stats lookup returns None, treat as idle and validate."""
        self.variables["ace_current_index"] = 1
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE

        def lookup_no_print_stats(name, default=None):
            if name == "gcode":
                return self.mock_gcode
            if name == "save_variables":
                return self.mock_save_vars
            if name == "output_pin ACE_Pro":
                pin = Mock()
                pin.get_status = Mock(return_value={"value": 1})
                return pin
            if name == "print_stats":
                return None
            return default

        self.mock_printer.lookup_object.side_effect = lookup_no_print_stats

        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        # Should still reset since we assume idle
        self.assertEqual(self.variables["ace_current_index"], -1)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_BOWDEN)

    def test_print_stats_exception_assumes_idle(self):
        """When print_stats throws, treat as idle and validate."""
        self.variables["ace_current_index"] = 4
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        self.mock_print_stats.get_status.side_effect = Exception("boom")

        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], -1)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_BOWDEN)

    def test_standby_state_allows_validation(self):
        """Explicit 'standby' print state should allow validation."""
        self.variables["ace_current_index"] = 6
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        self.mock_print_stats.get_status.return_value = {"state": "standby"}

        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)
        manager.sensors[SENSOR_RDM] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], -1)

    def test_complete_state_allows_validation(self):
        """'complete' print state (print finished) should allow validation."""
        self.variables["ace_current_index"] = 3
        self.variables["ace_filament_pos"] = FILAMENT_STATE_TOOLHEAD
        self.mock_print_stats.get_status.return_value = {"state": "complete"}

        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], -1)

    def test_skips_when_target_index_pending(self):
        """An unconfirmed toolchange (ace_target_index != -1) blocks validation.

        Unlike print_stats/pause_resume, ace_target_index survives a klippy
        restart, so it's the authoritative signal that a resume/retry may
        still depend on the pinned fallback tool state.
        """
        self.variables["ace_current_index"] = 2
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        self.variables["ace_target_index"] = 5

        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], 2)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_NOZZLE)

    def test_skips_when_toolchange_in_progress(self):
        """An already-running toolchange (e.g. KlipperPLR recovery) blocks validation."""
        self.variables["ace_current_index"] = 3
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE

        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)
        manager.toolchange_in_progress = True

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], 3)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_NOZZLE)

    def test_handle_ready_defers_validate_via_register_callback(self):
        """_validate_startup_tool_state runs from a deferred reactor callback.

        klippy:ready handlers run sequentially in one greenlet, so calling
        _validate_startup_tool_state() inline from _handle_ready would block
        every other module's klippy:ready handler for the duration of its
        settle-wait. _handle_ready instead schedules it via
        reactor.register_callback, which runs it in its own greenlet.
        """
        manager = self._build_manager()
        manager._setup_sensors = Mock()
        manager._start_monitoring = Mock()
        manager._validate_startup_tool_state = Mock()

        mock_toolhead = Mock()

        def lookup_with_toolhead(name, default=None):
            if name == "gcode":
                return self.mock_gcode
            if name == "save_variables":
                return self.mock_save_vars
            if name == "output_pin ACE_Pro":
                pin = Mock()
                pin.get_status = Mock(return_value={"value": 1})
                return pin
            if name == "toolhead":
                return mock_toolhead
            if name == "print_stats":
                return self.mock_print_stats
            return default

        self.mock_printer.lookup_object.side_effect = lookup_with_toolhead

        manager._handle_ready()

        # Not invoked inline...
        manager._validate_startup_tool_state.assert_not_called()

        # ...but scheduled via reactor.register_callback.
        # _handle_ready also schedules the ACE_Pro pin sync under the
        # G-code mutex; run every scheduled callback.
        self.mock_gcode.mutex = FakeMutex()
        for scheduled in self.mock_reactor.register_callback.call_args_list:
            scheduled.args[0](0.0)
        manager._validate_startup_tool_state.assert_called_once()

    def test_handle_ready_disabled_still_defers_validate(self):
        """Validation is still scheduled even when ACE Pro is disabled on startup."""
        self.variables["ace_global_enabled"] = False
        manager = self._build_manager()
        manager._setup_sensors = Mock()
        manager._start_monitoring = Mock()
        manager._validate_startup_tool_state = Mock()

        mock_toolhead = Mock()

        def lookup_with_toolhead(name, default=None):
            if name == "gcode":
                return self.mock_gcode
            if name == "save_variables":
                return self.mock_save_vars
            if name == "output_pin ACE_Pro":
                pin = Mock()
                pin.get_status = Mock(return_value={"value": 0})
                return pin
            if name == "toolhead":
                return mock_toolhead
            if name == "print_stats":
                return self.mock_print_stats
            return default

        self.mock_printer.lookup_object.side_effect = lookup_with_toolhead

        manager._handle_ready()

        # _handle_ready also schedules the ACE_Pro pin sync under the
        # G-code mutex; run every scheduled callback.
        self.mock_gcode.mutex = FakeMutex()
        for scheduled in self.mock_reactor.register_callback.call_args_list:
            scheduled.args[0](0.0)
        manager._validate_startup_tool_state.assert_called_once()

    def _run_ready_with_validation(self, validate_side_effect):
        """Run _handle_ready with a stub validation; return (manager, callback)."""
        manager = self._build_manager()
        manager._setup_sensors = Mock()
        manager._start_monitoring = Mock()
        manager._validate_startup_tool_state = Mock(side_effect=validate_side_effect)

        def lookup(name, default=None):
            if name == "gcode":
                return self.mock_gcode
            if name == "save_variables":
                return self.mock_save_vars
            if name == "output_pin ACE_Pro":
                return Mock(get_status=Mock(return_value={"value": 0}))
            if name == "toolhead":
                return Mock()
            if name == "print_stats":
                return self.mock_print_stats
            return default

        self.mock_printer.lookup_object.side_effect = lookup
        manager._handle_ready()
        return manager, self.mock_reactor.register_callback.call_args[0][0]

    def test_validation_in_progress_from_ready_until_validation_ends(self):
        """Feed-assist restores wait on this flag: it must cover the gap
        between klippy:ready and the deferred validation, and the poll window."""
        seen_during = []
        manager, callback = self._run_ready_with_validation(
            lambda: seen_during.append(manager.startup_validation_in_progress))

        self.assertIs(manager.startup_validation_in_progress, True)
        callback(0.0)
        self.assertEqual(seen_during, [True])
        self.assertIs(manager.startup_validation_in_progress, False)

    def test_validation_in_progress_cleared_when_validation_raises(self):
        manager, callback = self._run_ready_with_validation(RuntimeError("boom"))

        with self.assertRaises(RuntimeError):
            callback(0.0)
        self.assertIs(manager.startup_validation_in_progress, False)

    def test_validation_in_progress_cleared_on_early_return(self):
        """No tool recorded as loaded: validation returns at once."""
        self.variables["ace_current_index"] = -1
        manager = self._build_manager()
        manager.startup_validation_in_progress = True

        manager._run_startup_validation()

        self.assertIs(manager.startup_validation_in_progress, False)

    # ------------------------------------------------------------------
    # Settle window: late MCU sensor reports after klippy:ready
    # ------------------------------------------------------------------

    def _report_present_after(self, sensor, polls):
        """Flip sensor.filament_present to True after `polls` reactor pauses.

        Mimics Klipper's buttons module, which only reports a present switch
        once the first MCU scan (up to ~1.5 s after config) has run.
        """
        pauses = {"count": 0}

        def pause(_waketime):
            pauses["count"] += 1
            if pauses["count"] >= polls:
                sensor.filament_present = True

        self.mock_reactor.pause.side_effect = pause
        return pauses

    def test_no_reset_when_toolhead_sensor_reports_late(self):
        """Toolhead sensor reporting 'present' after 0.5 s must not reset state."""
        self.variables["ace_current_index"] = 0
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        manager = self._build_manager()
        toolhead = Mock(filament_present=False)
        manager.sensors[SENSOR_TOOLHEAD] = toolhead
        manager.sensors[SENSOR_RDM] = Mock(filament_present=False)
        # Present only after ~1.6 s (16 polls at 0.1 s) - past the old 0.5 s wait.
        pauses = self._report_present_after(toolhead, 16)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], 0)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_NOZZLE)
        # Stops polling as soon as the sensor confirms filament.
        self.assertEqual(pauses["count"], 16)

    def test_no_reset_when_rdm_sensor_reports_late(self):
        """Late RDM report alone is enough to confirm the saved state."""
        self.variables["ace_current_index"] = 2
        self.variables["ace_filament_pos"] = FILAMENT_STATE_SPLITTER
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)
        rdm = Mock(filament_present=False)
        manager.sensors[SENSOR_RDM] = rdm
        self._report_present_after(rdm, 10)

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], 2)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_SPLITTER)

    def test_reset_only_after_full_settle_window(self):
        """'All clear' is only accepted after the whole settle window."""
        from ace.config import STARTUP_SENSOR_SETTLE_TIME, STARTUP_SENSOR_POLL_INTERVAL

        self.variables["ace_current_index"] = 1
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)
        manager.sensors[SENSOR_RDM] = Mock(filament_present=False)

        manager._validate_startup_tool_state()

        expected_polls = int(round(STARTUP_SENSOR_SETTLE_TIME / STARTUP_SENSOR_POLL_INTERVAL))
        self.assertEqual(self.mock_reactor.pause.call_count, expected_polls)
        self.assertGreaterEqual(STARTUP_SENSOR_SETTLE_TIME, 2.0)
        self.assertEqual(self.variables["ace_current_index"], -1)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_BOWDEN)

    def test_aborts_when_toolchange_starts_during_window(self):
        """A toolchange starting inside the settle window blocks the reset."""
        self.variables["ace_current_index"] = 3
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)

        def pause(_waketime):
            if self.mock_reactor.pause.call_count >= 5:
                manager.toolchange_in_progress = True

        self.mock_reactor.pause.side_effect = pause

        manager._validate_startup_tool_state()

        self.assertEqual(self.variables["ace_current_index"], 3)
        self.assertEqual(self.variables["ace_filament_pos"], FILAMENT_STATE_NOZZLE)

    def test_no_reset_when_state_changes_during_window(self):
        """State changed by someone else while waiting is left untouched."""
        self.variables["ace_current_index"] = 3
        self.variables["ace_filament_pos"] = FILAMENT_STATE_NOZZLE
        manager = self._build_manager()
        manager.sensors[SENSOR_TOOLHEAD] = Mock(filament_present=False)

        def pause(_waketime):
            if self.mock_reactor.pause.call_count == 5:
                # e.g. a toolchange to T4 started and finished in the window
                manager.state.set("ace_current_index", 4)

        self.mock_reactor.pause.side_effect = pause

        manager._validate_startup_tool_state()

        self.assertEqual(manager.state.get("ace_current_index"), 4)
        self.assertEqual(manager.state.get("ace_filament_pos"), FILAMENT_STATE_NOZZLE)


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()
