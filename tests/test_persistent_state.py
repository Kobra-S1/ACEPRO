"""Direct unit tests for PersistentState branch coverage."""

import ast
import configparser
from unittest.mock import Mock, patch

import pytest

from ace.persistent_state import PersistentState
from tests.test_variables_file import SlowDisk


def _make_state(all_variables=None, persistence_mode="deferred", filename="/nonexistent/saved_variables.cfg"):
    """Create a PersistentState with mocked printer/save_variables.

    The default filename is in a directory that does not exist, so a test
    that does not care about the file never leaves one behind.
    """
    save_vars = Mock()
    save_vars.allVariables = {} if all_variables is None else all_variables
    save_vars.filename = filename

    printer = Mock()
    printer.lookup_object = Mock(side_effect=lambda name, default=None: {
        "save_variables": save_vars,
    }.get(name, default))

    state = PersistentState(printer, persistence_mode=persistence_mode)
    return state, printer, save_vars


def _saved(path):
    """What Klipper reads back (save_variables.py loadVariables)."""
    cfg = configparser.ConfigParser()
    cfg.read(path)
    return {name: ast.literal_eval(value)
            for name, value in cfg.items("Variables")}


class TestPersistentStateImmediateMode:
    """Covers set_and_save() immediate-mode branch."""

    def test_set_and_save_immediate_writes_immediately_and_not_dirty(self, tmp_path):
        filename = tmp_path / "saved_variables.cfg"
        state, _printer, save_vars = _make_state(
            all_variables={"ace_current_index": -1},
            persistence_mode="immediate",
            filename=str(filename),
        )
        state.set("ace_current_index", 1)

        state.set_and_save("ace_current_index", 3)

        assert state.wait_for_writes(5)
        assert save_vars.allVariables["ace_current_index"] == 3
        assert _saved(filename) == {"ace_current_index": 3}
        assert not state.has_pending


class TestPersistentStateRoundTrip:
    """What a flush writes is what Klipper reads back."""

    @pytest.mark.parametrize("value", [
        2, -1, 2.5, None, True, False, "",
        "Bob's PLA",
        "ConsTrue nullified",
        'say "hi"; # not a comment',
        "two\nlines",
        [3, 4],
        {"brand": "Bob's true", "sku": "null", "temp": None, "rfid": True},
        [{"status": "ready", "material": "PLA; matte", "color": [255, 0, 0]}],
    ])
    def test_the_value_survives_klippers_parsing(self, value, tmp_path):
        filename = tmp_path / "saved_variables.cfg"
        state, _printer, _save_vars = _make_state(filename=str(filename))

        state.set("ace_var", value)
        state.flush()

        assert state.wait_for_writes(5)
        assert _saved(filename) == {"ace_var": value}


class TestPersistentStateFlush:
    """flush() writes only when the file is behind RAM."""

    def test_flush_with_nothing_pending_writes_nothing(self, tmp_path):
        filename = tmp_path / "saved_variables.cfg"
        state, _printer, _save_vars = _make_state(
            all_variables={"a": 1}, filename=str(filename))

        state.flush()

        assert state.wait_for_writes(5)
        assert not filename.exists()

    def test_a_write_that_fails_stays_pending_and_is_retried(self, tmp_path):
        filename = tmp_path / "missing" / "saved_variables.cfg"
        state, _printer, _save_vars = _make_state(filename=str(filename))
        state.set("a", 1)

        state.flush()
        assert state.wait_for_writes(5)
        assert state.has_pending

        filename.parent.mkdir()
        state.flush()
        assert state.wait_for_writes(5)
        assert not state.has_pending
        assert _saved(filename) == {"a": 1}

    def test_a_value_klipper_cannot_read_leaves_the_file_alone(self, tmp_path):
        filename = tmp_path / "saved_variables.cfg"
        filename.write_text("[Variables]\na = 1\n\n")
        state, _printer, _save_vars = _make_state(filename=str(filename))
        state.set("b", float("nan"))

        with patch("ace.persistent_state.logging.exception") as log_exc:
            state.flush()

        log_exc.assert_called_once_with("ACE: flush_direct failed")
        assert state.has_pending
        assert _saved(filename) == {"a": 1}

    def test_a_removal_that_cannot_be_written_stays_pending(self, tmp_path):
        state, _printer, _save_vars = _make_state(
            all_variables={"stale": 1, "bad": float("nan")},
            filename=str(tmp_path / "saved_variables.cfg"))

        state.remove_keys(["stale"])

        assert state.has_pending


    def test_an_earlier_write_does_not_forget_a_failed_removal(
            self, tmp_path, monkeypatch):
        disk = SlowDisk(monkeypatch)
        state, _printer, save_vars = _make_state(
            all_variables={"stale": 1},
            filename=str(tmp_path / "saved_variables.cfg"))
        state.flush_direct()
        assert disk.entered.wait(5)
        save_vars.allVariables["bad"] = float("nan")

        state.remove_keys(["stale"])
        disk.release.set()

        assert state.wait_for_writes(5)
        assert state.has_pending


class TestPersistentStateNeverWaitsForTheDisk:
    """Klipper's reactor calls these; a slow SD card must not hold it."""

    @pytest.mark.parametrize("save", [
        lambda state: (state.set("a", 2), state.flush()),
        lambda state: state.set_and_save("a", 2),
        lambda state: state.flush_direct(),
    ], ids=["flush", "immediate set_and_save", "flush_direct"])
    def test_returns_while_the_disk_hangs(self, save, tmp_path, monkeypatch):
        disk = SlowDisk(monkeypatch)
        state, _printer, _save_vars = _make_state(
            all_variables={"a": 2}, persistence_mode="immediate",
            filename=str(tmp_path / "saved_variables.cfg"))

        save(state)

        assert disk.entered.wait(5)
        assert not state.wait_for_writes(0.0), "the write is still in flight"
        disk.release.set()
        assert state.wait_for_writes(5)

    def test_a_restart_queues_behind_the_write_still_in_flight(
            self, tmp_path, monkeypatch):
        disk = SlowDisk(monkeypatch)
        filename = tmp_path / "saved_variables.cfg"
        before, _printer, _save_vars = _make_state(
            all_variables={"a": 1}, filename=str(filename))
        before.flush_direct()
        assert disk.entered.wait(5)

        after, _printer, _save_vars = _make_state(
            all_variables={"a": 2}, filename=str(filename))
        assert not after.wait_for_writes(0.0), "the old write is still its own"
        after.flush_direct()
        disk.release.set()

        assert after.wait_for_writes(5)
        assert _saved(filename) == {"a": 2}


class TestPersistentStateRemoveKeys:
    """Covers remove_keys() RAM removal and direct file rewrite."""

    def test_remove_keys_deletes_from_ram_and_rewrites_file(self, tmp_path):
        filename = tmp_path / "saved_variables.cfg"
        variables = {
            "ace_inventory_0": [{"status": "empty"}],
            "ace_inventory_2": [{"status": "ready"}],
            "speed_factor": 1.0,
        }
        state, _printer, save_vars = _make_state(
            all_variables=variables,
            filename=str(filename),
        )

        removed = state.remove_keys(["ace_inventory_2", "never_existed"])
        assert state.wait_for_writes(5)

        assert removed == ["ace_inventory_2"]
        assert "ace_inventory_2" not in save_vars.allVariables
        assert "ace_inventory_0" in save_vars.allVariables

        cfg = configparser.ConfigParser()
        cfg.read(filename)
        assert not cfg.has_option("Variables", "ace_inventory_2")
        # unrelated variables survive the rewrite
        assert cfg.get("Variables", "speed_factor") == repr(1.0)
        assert cfg.get("Variables", "ace_inventory_0") == repr(
            [{"status": "empty"}]
        )

    def test_remove_keys_without_matches_is_a_noop(self, tmp_path):
        filename = tmp_path / "saved_variables.cfg"
        state, _printer, save_vars = _make_state(
            all_variables={"ace_current_index": -1},
            filename=str(filename),
        )

        removed = state.remove_keys(["ace_inventory_5"])

        assert removed == []
        assert save_vars.allVariables == {"ace_current_index": -1}
        # no matches -> no disk write at all
        assert not filename.exists()

    def test_remove_keys_discards_dirty_marker(self, tmp_path):
        filename = tmp_path / "saved_variables.cfg"
        state, _printer, _save_vars = _make_state(
            all_variables={},
            filename=str(filename),
        )
        state.set("ace_inventory_2", [{"status": "ready"}])
        assert "ace_inventory_2" in state._dirty

        removed = state.remove_keys(["ace_inventory_2"])

        assert removed == ["ace_inventory_2"]
        assert "ace_inventory_2" not in state._dirty

