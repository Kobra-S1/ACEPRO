"""
Writes Klipper's ``save_variables`` file for the ACE module.

The file is replaced, never rewritten in place: a power cut leaves the old
content or the new. The disk work runs on a thread of its own, because a slow
SD card can hold an ``fsync`` for seconds and the reactor must not wait for
it (MCU "Timer too close" shutdowns). Nothing here pauses the reactor either,
so it is safe in ``klippy:shutdown`` handlers.
"""

import ast
import configparser
import contextlib
import io
import logging
import os
import stat
import threading

TEMP_SUFFIX = ".ace-tmp"


def render(variables):
    """The file's text, in the format ``save_variables`` writes.

    Raises:
        ValueError: a value would not read back, which would stop Klipper at
            its next start.
    """
    cfg = configparser.ConfigParser()
    cfg.add_section("Variables")
    for name, value in sorted(variables.items()):
        text = repr(value)
        try:
            ast.literal_eval(text)
        except (ValueError, SyntaxError):
            raise ValueError(
                "variable %s holds a value Klipper cannot read back: %s"
                % (name, text))
        cfg.set("Variables", name, text)
    out = io.StringIO()
    cfg.write(out)
    return out.getvalue()


def _stamp_of(info):
    return info.st_ino, info.st_mtime_ns, info.st_size


def _stamp(path):
    """Identifies one version of the file; None when there is no file."""
    try:
        return _stamp_of(os.stat(path))
    except OSError:
        return None


class VariablesFileWriter:
    """Atomic writes on a background thread; only the newest one is kept.

    Call ``write`` and ``wait`` from the reactor thread only.
    """

    def __init__(self):
        self._lock = threading.Lock()  # never held during disk work
        self._pending = None
        self._thread = None
        self._own_stamp = None
        #: The last write did not reach the file.
        self.needs_rewrite = False

    def write(self, path, text):
        """Hand over *text* for *path* and return at once."""
        path = os.path.realpath(path)  # replace the file, not a link to it
        job = (path, text, _stamp(path))
        self.needs_rewrite = False
        with self._lock:
            self._pending = job
            if self._thread is None:
                # Not a daemon: a normal exit finishes the write.
                thread = threading.Thread(
                    target=self._run, name="ace-variables")
                thread.start()  # raises when the system has no thread left
                self._thread = thread

    def wait(self, timeout):
        """Wait up to *timeout* seconds; True when nothing is left to write."""
        with self._lock:
            thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    def _run(self):
        while True:
            with self._lock:
                job, self._pending = self._pending, None
                if job is None:
                    self._thread = None
                    return
            try:
                self._replace(*job)
            except Exception:
                # Anything that ends this thread ends all saving.
                self.needs_rewrite = True
                logging.exception("ACE: writing %s failed", job[0])

    def _replace(self, path, text, seen):
        temp = path + TEMP_SUFFIX
        try:
            with open(temp, "w") as fh:
                if seen is not None:
                    os.fchmod(fh.fileno(), stat.S_IMODE(os.stat(path).st_mode))
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
                written = _stamp_of(os.fstat(fh.fileno()))

            # Klipper's SAVE_VARIABLE writes the same file. What it wrote
            # after *text* was taken is newer: leave it, and write again at
            # the next flush.
            if _stamp(path) not in (seen, self._own_stamp):
                self.needs_rewrite = True
                logging.info("ACE: %s changed meanwhile, not overwritten", path)
                return
            os.replace(temp, path)
            self._own_stamp = written
            self.needs_rewrite = False
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temp)  # still there only when it was not renamed

        directory = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            os.fsync(directory)  # makes the rename itself durable
        finally:
            os.close(directory)
        logging.info("ACE: wrote %s", path)


#: One per process. Klipper's RESTART keeps the modules, so a write still
#: waiting for a stalled card stays ahead of the next instance's writes.
SHARED_WRITER = VariablesFileWriter()
