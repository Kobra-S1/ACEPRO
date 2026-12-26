"""ACE_RESET and ACE_RECOVER, the names front ends send for their two buttons."""

from unittest.mock import Mock

import pytest

import ace.commands
from ace.manager import AceManager
from tests.test_commands import (  # noqa: F401 - pytest fixtures
    mock_ace_instance, mock_ace_manager, mock_gcmd, setup_mocks)


@pytest.fixture
def idle_manager(setup_mocks, mock_ace_manager, mock_gcmd):
    mock_ace_manager.toolchange_in_progress = False
    mock_ace_manager._is_printing_or_paused = Mock(return_value=False)
    mock_ace_manager.inlets_holding_filament = Mock(return_value=[])
    mock_gcmd.error = RuntimeError
    return mock_ace_manager


def test_reset_clears_the_tool_state_and_keeps_the_inventory(idle_manager, mock_ace_instance, mock_gcmd):
    ace.commands.cmd_ACE_RESET(mock_gcmd)

    idle_manager.record_no_tool.assert_called_once_with()
    mock_ace_instance.reset_feed_assist_state.assert_called_once_with()
    mock_ace_instance.reset_persistent_inventory.assert_not_called()


@pytest.mark.parametrize("blocker, reason", [
    (lambda m: setattr(m.is_filament_path_free, "return_value", False), "filament"),
    (lambda m: setattr(m.inlets_holding_filament, "return_value", [2]), "inlet 2"),
    (lambda m: setattr(m._is_printing_or_paused, "return_value", True), "print"),
    (lambda m: setattr(m, "toolchange_in_progress", True), "toolchange"),
])
def test_reset_refuses_and_changes_nothing(idle_manager, mock_ace_instance, mock_gcmd, blocker, reason):
    blocker(idle_manager)

    with pytest.raises(RuntimeError, match=reason):
        ace.commands.cmd_ACE_RESET(mock_gcmd)

    idle_manager.record_no_tool.assert_not_called()
    mock_ace_instance.reset_feed_assist_state.assert_not_called()


def test_both_commands_are_registered():
    handlers = {name: handler for name, handler, _ in ace.commands.ACE_COMMANDS}

    assert handlers["ACE_RESET"] is ace.commands.cmd_ACE_RESET
    assert handlers["ACE_RECOVER"] is ace.commands.cmd_ACE_RECONNECT


@pytest.mark.parametrize("owner, held", [
    (Mock(detected_inlets=Mock(return_value=[1, 3])), [1, 3]),
    (object(), []),
    (None, []),
])
def test_inlets_come_from_the_tool_changer_when_it_has_switches(owner, held):
    manager = Mock(_toolhead_owner=owner)

    assert AceManager.inlets_holding_filament(manager) == held
