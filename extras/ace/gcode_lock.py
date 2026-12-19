"""G-code from timers and event handlers, run under the G-code mutex.

Kalico (KalicoCrew/kalico 051ef7f2, klippy/gcode.py) makes
run_script_from_command() without a gcmd raise unless the G-code mutex is
held. G-code command handlers hold it; timers, klippy:ready and other event
handlers do not. Those hand their G-code work to run_with_gcode_lock().
"""

import logging


def run_with_gcode_lock(reactor, gcode, action):
    """Run ``action()`` from a reactor callback while holding the G-code mutex.

    Returns at once. ``action`` runs after any G-code command that holds the
    mutex now, so it never interleaves with one. Must not be called from a
    G-code command handler that waits for ``action``: the handler holds the
    mutex, so ``action`` would only run after it returns.

    An exception from ``action`` is logged, never raised: an exception that
    leaves a reactor callback stops Klipper.
    """
    def callback(eventtime):
        try:
            with gcode.mutex:
                action()
        except Exception:
            logging.exception("ACE: G-code action under the G-code mutex failed")

    reactor.register_callback(callback)
