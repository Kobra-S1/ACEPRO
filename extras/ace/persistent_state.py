"""
Centralised persistent variable access for the ACE Pro module.

Wraps Klipper's ``save_variables`` object so that every read, in-memory
write and persist-to-disk operation goes through a single gateway.

**Deferred-flush strategy (Option A)**

Every write replaces the whole file through ``VariablesFileWriter``: atomic,
and on its own thread, so no call here blocks or pauses the reactor.

``set()`` updates RAM and marks the variable *dirty* for later flushing.
``set_and_save()`` updates RAM and — depending on *persistence_mode* —
either flushes to disk immediately or defers the write like ``set()``.

Use ``set()`` in time-critical paths (toolchanges, mid-print callbacks).
Call ``flush()`` at a safe moment (print end, disconnect) to persist all
dirty variables.

Persistence modes (set via ``persistence_mode`` in printer.cfg):

- ``deferred`` *(default)*: ``set_and_save()`` behaves like ``set()`` —
  RAM + dirty mark only.  Disk writes happen only in ``flush()``.
  No disk load mid-print.
- ``immediate``: ``set_and_save()`` writes to disk right away (legacy).
  Use when you want key state persisted even without a clean shutdown.

Typical usage::

    state = PersistentState(printer)

    # Read (always fresh from Klipper)
    tool = state.get("ace_current_index", -1)

    # In-memory + marked dirty (disk write deferred until flush)
    state.set("ace_filament_pos", "bowden")

    # In-memory + immediate disk write (for user-facing commands)
    state.set_and_save("ace_current_index", 2)

    # Persist all dirty variables from prior set() calls
    state.flush()
"""

import logging

from . import variables_file


class PersistentState:
    """
    Single access point for Klipper ``save_variables``.

    Every component (AceManager, AceInstance, commands, RunoutMonitor,
    EndlessSpool) should use this instead of touching
    ``printer.lookup_object("save_variables")`` directly.
    """

    def __init__(self, printer, persistence_mode="deferred"):
        """
        Args:
            printer:          Klipper printer object
            persistence_mode: ``"deferred"`` (default) or ``"immediate"``.
                              Controls whether ``set_and_save()`` writes to disk
                              right away or defers to the next ``flush()`` call.
        """
        self.printer = printer
        self._immediate = (persistence_mode == "immediate")
        self._dirty = set()  # variable names awaiting disk flush
        # The last flush_direct() could not hand the file over. Kept here:
        # an earlier write that succeeds clears the writer's own flag.
        self._not_handed_over = False
        self._writer = variables_file.SHARED_WRITER

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _variables(self):
        """Return the live ``allVariables`` dict reference.

        This is intentionally a method (not a cached property) so that
        callers always see the latest dict even after Klipper reloads
        the save-variables file.
        """
        save_vars = self.printer.lookup_object("save_variables")
        return save_vars.allVariables

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get(self, varname, default=None):
        """Read a single variable (always fresh).

        Args:
            varname: Variable name.
            default: Returned when *varname* does not exist.

        Returns:
            The stored value, or *default*.
        """
        return self._variables().get(varname, default)

    def get_all(self):
        """Return the full variables dict (live reference)."""
        return self._variables()

    # ------------------------------------------------------------------
    # Write — in-memory only
    # ------------------------------------------------------------------

    def set(self, varname, value):
        """Update a variable **in memory** and mark it dirty.

        The variable is added to the dirty set and will be flushed
        to disk on the next ``flush()`` call.  No disk I/O happens
        here, keeping the Klipper reactor unblocked during
        time-critical paths such as toolchanges.

        Args:
            varname: Variable name.
            value:   Any value.
        """
        self._variables()[varname] = value
        self._dirty.add(varname)

    # ------------------------------------------------------------------
    # Write — in-memory + deferred disk persistence
    # ------------------------------------------------------------------

    def set_and_save(self, varname, value):
        """Update a variable in memory and persist according to the mode.

        - ``immediate`` mode: writes to disk right away.
        - ``deferred`` mode: behaves like ``set()`` — RAM update + dirty mark
          only; the actual disk write is deferred to the next ``flush()``.

        For unconditionally time-critical paths, use ``set()`` directly.

        Args:
            varname: Variable name.
            value:   Any JSON-serialisable value.
        """
        self._variables()[varname] = value
        self._dirty.add(varname)
        if self._immediate:
            self.flush_direct()

    # ------------------------------------------------------------------
    # Flush — persist all dirty variables to disk
    # ------------------------------------------------------------------

    @property
    def has_pending(self):
        """``True`` when the file does not hold what RAM does."""
        return (bool(self._dirty) or self._not_handed_over
                or self._writer.needs_rewrite)

    def flush(self):
        """Write the variables if anything is pending, else do nothing."""
        if self.has_pending:
            self.flush_direct()

    def wait_for_writes(self, timeout):
        """Wait up to *timeout* seconds for the writer; True when it is done.

        For teardown only: it blocks the calling thread.
        """
        return self._writer.wait(timeout)

    def remove_keys(self, varnames):
        """Delete variables from RAM and from ``saved_variables.cfg``.

        Names not currently stored are ignored.

        Args:
            varnames: Iterable of variable names to delete.

        Returns:
            Sorted list of the names that were actually removed.
        """
        variables = self._variables()
        removed = sorted(name for name in varnames if name in variables)
        if not removed:
            return []

        for name in removed:
            del variables[name]
            self._dirty.discard(name)
        self.flush_direct()
        return removed

    def flush_direct(self):
        """Hand ALL variables to the writer and return without waiting.

        The whole ``allVariables`` dict, not just the dirty entries: the file
        is replaced as one. A write that fails leaves ``has_pending`` true.
        """
        try:
            save_vars = self.printer.lookup_object("save_variables")
            self._writer.write(
                save_vars.filename,
                variables_file.render(save_vars.allVariables))
            self._dirty.clear()
            self._not_handed_over = False
        except Exception:
            self._not_handed_over = True
            logging.exception("ACE: flush_direct failed")
