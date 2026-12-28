"""
Tests for AceManager.set_and_save_variable() method.

Verifies:
1. In-memory dict update (self.variables)
2. save_vars.allVariables update
3. What a flush writes to the variables file
4. Reference synchronization between self.variables and allVariables
5. Deferred-flush dirty-flag semantics
"""

import pytest
from unittest.mock import Mock
from ace.manager import AceManager
from ace.config import FILAMENT_STATE_SPLITTER, FILAMENT_STATE_NOZZLE
from tests.test_persistent_state import _saved


class TestSetAndSaveVariable:
    """Test set_and_save_variable functionality."""

    @pytest.fixture
    def mock_gcode(self):
        """Create mock gcode object."""
        gcode = Mock()
        gcode.register_command = Mock()
        gcode.run_script_from_command = Mock()
        gcode.respond_info = Mock()
        return gcode

    @pytest.fixture
    def saved_file(self, tmp_path):
        return tmp_path / "saved_variables.cfg"

    @pytest.fixture
    def manager(self, mock_gcode, mock_config, saved_file):
        """Create AceManager instance for testing."""
        # Create a real dict for allVariables (not a Mock)
        all_variables = {
            "ace_filament_pos": FILAMENT_STATE_SPLITTER,
            "ace_current_index": -1,
            "ace_global_enabled": True
        }

        save_vars = Mock()
        save_vars.allVariables = all_variables
        save_vars.filename = str(saved_file)

        # Get the printer from mock_config (created in conftest.py)
        mock_printer = mock_config.get_printer()
        mock_printer.lookup_object = Mock(side_effect=lambda name, default=None: {
            "gcode": mock_gcode,
            "save_variables": save_vars,
            "output_pin ACE_Pro": Mock(get_status=Mock(return_value={'value': 1}))
        }.get(name, default))

        manager = AceManager(mock_config, dummy_ace_count=1)
        manager.gcode = mock_gcode
        manager.printer = mock_printer

        return manager

    # ------------------------------------------------------------------
    # In-memory update tests (no flush needed)
    # ------------------------------------------------------------------

    def test_set_string_variable_in_memory(self, manager):
        """set_and_save updates RAM immediately -- no flush needed for reads."""
        manager.set_and_save_variable("ace_filament_pos", FILAMENT_STATE_NOZZLE)
        assert manager.variables["ace_filament_pos"] == FILAMENT_STATE_NOZZLE

    def test_set_integer_variable_in_memory(self, manager):
        manager.set_and_save_variable("ace_current_index", 0)
        assert manager.variables["ace_current_index"] == 0

    def test_variables_reference_update(self, manager):
        """Test that self.variables reference is updated after save."""
        save_vars = manager.printer.lookup_object("save_variables")
        manager.set_and_save_variable("ace_filament_pos", "toolhead")
        assert manager.variables is save_vars.allVariables
        assert manager.variables["ace_filament_pos"] == "toolhead"

    def test_multiple_updates_maintain_sync(self, manager):
        """Test multiple updates keep self.variables in sync."""
        manager.set_and_save_variable("ace_filament_pos", FILAMENT_STATE_NOZZLE)
        assert manager.variables["ace_filament_pos"] == FILAMENT_STATE_NOZZLE

        manager.set_and_save_variable("ace_current_index", 2)
        assert manager.variables["ace_current_index"] == 2

        manager.set_and_save_variable("ace_filament_pos", FILAMENT_STATE_SPLITTER)
        assert manager.variables["ace_filament_pos"] == FILAMENT_STATE_SPLITTER

        assert manager.variables["ace_current_index"] == 2
        assert manager.variables["ace_filament_pos"] == FILAMENT_STATE_SPLITTER

    def test_overwrite_existing_variable(self, manager):
        """Test overwriting an existing variable value."""
        manager.set_and_save_variable("ace_current_index", 0)
        assert manager.variables["ace_current_index"] == 0

        manager.set_and_save_variable("ace_current_index", 3)
        assert manager.variables["ace_current_index"] == 3
        assert manager.variables["ace_current_index"] != 0

    def test_monitor_sees_updated_value(self, manager):
        """Monitor sees RAM update immediately -- no flush needed."""
        manager.variables["ace_current_index"] = -1
        manager.set_and_save_variable("ace_current_index", 0)

        current_tool = manager.variables.get("ace_current_index", -1)
        assert current_tool == 0
        assert current_tool != -1

    # ------------------------------------------------------------------
    # Flush -> disk-write tests
    # ------------------------------------------------------------------

    @staticmethod
    def _flush(manager):
        manager.state.flush()
        assert manager.state.wait_for_writes(5)

    @pytest.mark.parametrize("value", [
        FILAMENT_STATE_NOZZLE, 0, -1, 3.14159, True, None, "",
        "test\"value'with\\quotes",
        [1, 2, 3, "test"],
        {"slot": 0, "status": "ready", "temp": 220},
    ])
    def test_flush_writes_the_value_klipper_reads_back(
            self, manager, saved_file, value):
        manager.set_and_save_variable("test_var", value)

        self._flush(manager)

        assert _saved(saved_file)["test_var"] == value

    def test_flush_writes_every_variable_with_its_latest_value(
            self, manager, saved_file):
        manager.set_and_save_variable("ace_current_index", 1)
        manager.set_and_save_variable("ace_current_index", 3)
        manager.set_and_save_variable("ace_filament_pos", "nozzle")

        self._flush(manager)

        assert _saved(saved_file) == {
            "ace_current_index": 3,
            "ace_filament_pos": "nozzle",
            "ace_global_enabled": True,
        }

    # ------------------------------------------------------------------
    # Deferred-flush dirty-flag tests
    # ------------------------------------------------------------------

    def test_set_and_save_marks_dirty(self, manager):
        """set_and_save marks the variable dirty."""
        assert not manager.state.has_pending
        manager.set_and_save_variable("ace_current_index", 5)
        assert manager.state.has_pending
        assert "ace_current_index" in manager.state._dirty

    def test_set_does_mark_dirty(self, manager):
        """Plain set() marks dirty (deferred flush)."""
        manager.state.set("ace_current_index", 5)
        assert manager.state.has_pending

    def test_flush_clears_dirty(self, manager):
        """After flush the dirty set is empty."""
        manager.set_and_save_variable("ace_current_index", 5)
        assert manager.state.has_pending
        self._flush(manager)
        assert not manager.state.has_pending

    def test_flush_with_nothing_dirty_writes_nothing(self, manager, saved_file):
        self._flush(manager)
        assert not saved_file.exists()

    def test_set_and_save_defers_the_write(self, manager, saved_file):
        manager.set_and_save_variable("ace_current_index", 42)
        assert manager.state.wait_for_writes(5)
        assert not saved_file.exists()

    def test_flush_runs_no_gcode(self, manager, mock_gcode):
        """SAVE_VARIABLE rewrites the file in place, on Klipper's thread."""
        manager.set_and_save_variable("ace_current_index", 2)
        self._flush(manager)
        mock_gcode.run_script_from_command.assert_not_called()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
