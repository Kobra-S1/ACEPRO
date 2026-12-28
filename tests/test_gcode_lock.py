"""G-code issued from timers and event handlers runs under the G-code mutex.

Kalico rejects run_script_from_command() from code that does not hold the
mutex. These tests drive each such ACE path against a fake that enforces
the rule (kalico_gcode_fake) and check the G-code really ran.
"""

import configparser
import logging
import os
import time
from unittest.mock import Mock

import pytest

from ace.gcode_lock import run_with_gcode_lock
from ace.runout_monitor import RunoutMonitor
from tests import test_manager
from tests.kalico_gcode_fake import KalicoGCodeFake
from tests.test_variables_file import SlowDisk


# --- the helper -------------------------------------------------------------

def test_action_runs_in_a_callback_while_holding_the_mutex():
    gcode, reactor = Mock(), Mock()
    fake = KalicoGCodeFake(gcode, reactor)
    held = []

    run_with_gcode_lock(reactor, gcode, lambda: held.append(gcode.mutex.test()))

    assert held == []
    fake.run_callbacks()
    assert held == [True]
    assert gcode.mutex.test() is False


def test_failing_action_is_logged_and_releases_the_mutex(caplog):
    gcode, reactor = Mock(), Mock()
    fake = KalicoGCodeFake(gcode, reactor)

    def fail():
        raise RuntimeError("save failed")

    run_with_gcode_lock(reactor, gcode, fail)
    with caplog.at_level(logging.ERROR):
        fake.run_callbacks()

    assert "save failed" in caplog.text
    assert gcode.mutex.test() is False


# --- manager paths ------------------------------------------------------------

@pytest.fixture
def manager_and_fake():
    fx = test_manager._ManagerCycleFixture()
    fx.setUp()
    instance = fx._make_instance()
    instance.baud = 115200
    manager = fx._build_manager(lambda *a, **k: instance)
    fake = KalicoGCodeFake(fx.mock_gcode, fx.mock_reactor)
    return manager, fake, fx


def test_ready_sets_the_ace_pin_under_the_mutex(manager_and_fake):
    manager, fake, _ = manager_and_fake
    manager._setup_sensors = Mock()
    manager._start_monitoring = Mock()

    manager._handle_ready()
    fake.run_callbacks()

    assert "SET_PIN PIN=ACE_Pro VALUE=1.0" in fake.executed


def test_idle_flush_waits_for_a_command_that_holds_the_mutex(manager_and_fake, tmp_path):
    """A SAVE_VARIABLE that pauses mid-save must not be written over."""
    manager, fake, fx = manager_and_fake
    saved = tmp_path / "saved_variables.cfg"
    fx.mock_save_vars.filename = str(saved)
    manager.state.set("ace_current_index", 3)

    manager._flush_if_idle(0.0)

    assert not saved.exists(), "written without taking the mutex"
    held = []
    real_flush = manager.state.flush
    manager.state.flush = lambda: (held.append(fx.mock_gcode.mutex.test()), real_flush())
    fake.run_callbacks()
    assert held == [True]
    assert manager.state.wait_for_writes(5)
    assert saved.exists()


def test_idle_flush_is_scheduled_once_while_one_is_waiting(manager_and_fake):
    manager, fake, _ = manager_and_fake
    manager.state.set("ace_current_index", 3)

    manager._flush_if_idle(0.0)
    manager._flush_if_idle(2.0)

    assert len(fake._pending) == 1


def test_idle_flush_runs_again_after_the_one_before(manager_and_fake, tmp_path):
    manager, fake, fx = manager_and_fake
    saved = tmp_path / "saved_variables.cfg"
    fx.mock_save_vars.filename = str(saved)
    for tool in (1, 2):
        manager.state.set("ace_current_index", tool)

        manager._flush_if_idle(0.0)
        fake.run_callbacks()

        assert manager.state.wait_for_writes(5)
        cfg = configparser.ConfigParser()
        cfg.read(saved)
        assert cfg.get("Variables", "ace_current_index") == str(tool)


def test_shutdown_returns_while_the_disk_hangs(manager_and_fake, tmp_path, monkeypatch):
    manager, _, fx = manager_and_fake
    fx.mock_save_vars.filename = str(tmp_path / "saved_variables.cfg")
    disk = SlowDisk(monkeypatch)

    manager._handle_shutdown()

    assert disk.entered.wait(5)
    assert not manager.state.wait_for_writes(0.0), "shutdown waited for the disk"
    disk.release.set()
    assert manager.state.wait_for_writes(5)


def test_connection_issue_dialog_when_idle_runs_under_the_mutex(manager_and_fake):
    manager, fake, _ = manager_and_fake
    unstable = [{"instance": 0, "connected": True, "recent_reconnects": 1,
                 "time_connected": 12}]

    manager._handle_connection_issue(unstable, eventtime=0.0)
    fake.run_callbacks()

    assert any("action:prompt_begin ACE Connection Issue" in s for s in fake.executed)


def test_disconnect_writes_dirty_state_to_the_file_without_gcode(manager_and_fake, tmp_path):
    manager, fake, fx = manager_and_fake
    saved = tmp_path / "saved_variables.cfg"
    fx.mock_save_vars.filename = str(saved)
    fx.mock_printer.is_shutdown = Mock(return_value=False)
    manager.state.set("ace_current_index", 3)

    manager._handle_disconnect()

    cfg = configparser.ConfigParser()
    cfg.read(saved)
    assert cfg.get("Variables", "ace_current_index") == "3"
    assert fake.executed == []


def test_disconnect_waits_for_a_slow_write(manager_and_fake, tmp_path, monkeypatch):
    """A RESTART reads the file again as soon as disconnect returns."""
    manager, _, fx = manager_and_fake
    saved = tmp_path / "saved_variables.cfg"
    fx.mock_save_vars.filename = str(saved)
    real_fsync = os.fsync

    def slow_fsync(fd):
        time.sleep(0.2)
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", slow_fsync)
    manager.state.set("ace_current_index", 3)

    manager._handle_disconnect()

    assert saved.exists()


# --- runout monitor -----------------------------------------------------------

def make_monitor():
    printer, gcode, reactor = Mock(), Mock(), Mock()
    reactor.monotonic = Mock(return_value=0.0)
    fake = KalicoGCodeFake(gcode, reactor)
    print_stats = Mock()
    variables = {"ace_current_index": 0, "ace_filament_pos": "nozzle"}
    printer.lookup_object = Mock(side_effect=lambda name, default=None: (
        print_stats if name == "print_stats" else default))
    manager = Mock()
    manager.state.get = lambda key, default=None: variables.get(key, default)
    manager.toolchange_in_progress = False
    manager.get_switch_state = Mock(return_value=True)
    monitor = RunoutMonitor(printer, gcode, reactor, Mock(), manager)
    return monitor, print_stats, fake


def test_print_start_syncs_the_active_tool_macro_under_the_mutex():
    monitor, print_stats, fake = make_monitor()
    print_stats.get_status.return_value = {"state": "standby"}
    monitor._monitor_runout(0.0)

    print_stats.get_status.return_value = {"state": "printing"}
    monitor._monitor_runout(0.1)
    fake.run_callbacks()

    assert "SET_GCODE_VARIABLE MACRO=_ACE_STATE VARIABLE=active VALUE=0" in fake.executed


def test_print_end_clears_the_active_tool_macro_under_the_mutex():
    monitor, print_stats, fake = make_monitor()
    print_stats.get_status.return_value = {"state": "printing"}
    monitor._monitor_runout(0.0)

    print_stats.get_status.return_value = {"state": "complete"}
    monitor._monitor_runout(0.1)
    fake.run_callbacks()

    assert "SET_GCODE_VARIABLE MACRO=_ACE_STATE VARIABLE=active VALUE=-1" in fake.executed
