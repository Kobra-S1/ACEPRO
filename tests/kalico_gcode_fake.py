"""Test double for Kalico's G-code mutex rule.

Since KalicoCrew/kalico 051ef7f2 (klippy/gcode.py), run_script_from_command()
without a gcmd raises unless the G-code mutex is held. Timers, event handlers
and reactor callbacks do not hold it. install() makes a gcode Mock enforce
that rule and collects the reactor callbacks, so a test can run them.
"""
from unittest.mock import Mock


class GCodeMutexError(Exception):
    pass


class FakeMutex:
    def __init__(self):
        self.is_locked = False

    def test(self):
        return self.is_locked

    def __enter__(self):
        # The real ReactorMutex would wait forever for a second acquire
        # from the same caller: fail the test instead of hanging it.
        assert not self.is_locked, "G-code mutex acquired while already held"
        self.is_locked = True

    def __exit__(self, *exc_info):
        self.is_locked = False


class KalicoGCodeFake:
    """Scripts that ran with the mutex held land in ``executed``."""

    def __init__(self, gcode_mock, reactor_mock):
        self.executed = []
        self._pending = []
        gcode_mock.mutex = FakeMutex()
        self._mutex = gcode_mock.mutex
        gcode_mock.run_script_from_command = Mock(side_effect=self._run_script)
        reactor_mock.register_callback = Mock(side_effect=self._register_callback)

    def _run_script(self, script, gcmd=None):
        if gcmd is None and not self._mutex.test():
            raise GCodeMutexError("run_script_from_command requires the G-code mutex")
        self.executed.append(script)

    def _register_callback(self, callback, waketime=None):
        self._pending.append(callback)

    def run_callbacks(self):
        while self._pending:
            self._pending.pop(0)(0.0)
