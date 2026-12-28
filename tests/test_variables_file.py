"""The writer of Klipper's save_variables file: atomic, and never on the caller's thread."""

import configparser
import os
import stat
import threading

import pytest

from ace.variables_file import VariablesFileWriter, render

# Long enough for any local write, short enough to fail a hung test.
TIMEOUT = 5.0


@pytest.fixture
def saved(tmp_path):
    path = tmp_path / "saved_variables.cfg"
    path.write_text("[Variables]\nold = 1\n\n")
    return path


def _values(path):
    cfg = configparser.ConfigParser()
    cfg.read(path)
    return dict(cfg.items("Variables"))


class SlowDisk:
    """fsync that hangs until released, as a busy SD card does."""

    def __init__(self, monkeypatch):
        self.entered = threading.Event()
        self.release = threading.Event()
        real = os.fsync

        def fsync(fd):
            self.entered.set()
            assert self.release.wait(TIMEOUT)
            real(fd)

        monkeypatch.setattr(os, "fsync", fsync)


def test_the_file_is_replaced_and_nothing_is_left_beside_it(saved):
    writer = VariablesFileWriter()

    writer.write(str(saved), render({"new": "two\nlines"}))

    assert writer.wait(TIMEOUT)
    assert _values(saved) == {"new": repr("two\nlines")}
    assert os.listdir(saved.parent) == [saved.name]
    assert not writer.needs_rewrite


def test_the_caller_does_not_wait_for_a_slow_disk(saved, monkeypatch):
    disk = SlowDisk(monkeypatch)
    writer = VariablesFileWriter()

    writer.write(str(saved), render({"new": 2}))  # would hang here if it blocked

    assert disk.entered.wait(TIMEOUT)
    assert not writer.wait(0.0)
    assert _values(saved) == {"old": "1"}, "the old file is whole until the new one is"
    disk.release.set()
    assert writer.wait(TIMEOUT)
    assert _values(saved) == {"new": "2"}


def test_the_newest_of_the_writes_queued_behind_a_slow_one_wins(saved, monkeypatch):
    disk = SlowDisk(monkeypatch)
    writer = VariablesFileWriter()

    writer.write(str(saved), render({"n": 1}))
    assert disk.entered.wait(TIMEOUT)
    writer.write(str(saved), render({"n": 2}))
    writer.write(str(saved), render({"n": 3}))
    disk.release.set()

    assert writer.wait(TIMEOUT)
    assert _values(saved) == {"n": "3"}
    assert not writer.needs_rewrite


@pytest.mark.parametrize("call", ["fsync", "replace"])
def test_a_failed_write_keeps_the_old_file(saved, monkeypatch, call):
    def fail(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(os, call, fail)
    writer = VariablesFileWriter()

    writer.write(str(saved), render({"new": 2}))

    assert writer.wait(TIMEOUT)
    assert _values(saved) == {"old": "1"}
    assert writer.needs_rewrite


def test_a_newer_write_by_someone_else_is_not_overwritten(saved, monkeypatch):
    # Klipper's own SAVE_VARIABLE, while ACE's snapshot waits for the disk.
    disk = SlowDisk(monkeypatch)
    writer = VariablesFileWriter()
    writer.write(str(saved), render({"ace": 1}))
    assert disk.entered.wait(TIMEOUT)

    saved.write_text("[Variables]\nfrom_klipper = 'newer'\n\n")
    disk.release.set()

    assert writer.wait(TIMEOUT)
    assert _values(saved) == {"from_klipper": "'newer'"}
    assert writer.needs_rewrite
    assert os.listdir(saved.parent) == [saved.name]


def test_a_write_right_after_the_rename_survives_the_queued_one(saved, monkeypatch):
    disk = SlowDisk(monkeypatch)
    real_replace = os.replace

    def replace_then_someone_else_writes(source, target):
        real_replace(source, target)
        saved.write_text("[Variables]\nfrom_klipper = 'newer'\n\n")
        monkeypatch.setattr(os, "replace", real_replace)

    monkeypatch.setattr(os, "replace", replace_then_someone_else_writes)
    writer = VariablesFileWriter()
    writer.write(str(saved), render({"ace": 1}))
    assert disk.entered.wait(TIMEOUT)
    writer.write(str(saved), render({"ace": 2}))  # taken before that write
    disk.release.set()

    assert writer.wait(TIMEOUT)
    assert _values(saved) == {"from_klipper": "'newer'"}
    assert writer.needs_rewrite


def test_a_symlinked_file_stays_a_link_and_keeps_its_mode(saved, tmp_path):
    saved.chmod(0o640)
    link = tmp_path / "link.cfg"
    link.symlink_to(saved)
    writer = VariablesFileWriter()

    writer.write(str(link), render({"new": 2}))

    assert writer.wait(TIMEOUT)
    assert link.is_symlink()
    assert _values(saved) == {"new": "2"}
    assert saved.stat().st_mode & 0o777 == 0o640


def test_a_value_klipper_could_not_read_back_is_refused():
    # It would reach the file and stop Klipper at its next start.
    with pytest.raises(ValueError, match="bad"):
        render({"bad": float("inf")})


def test_an_unexpected_error_does_not_end_all_saving(saved, monkeypatch):
    def fail(_fd):
        raise MemoryError

    writer = VariablesFileWriter()
    with monkeypatch.context() as patched:
        patched.setattr(os, "fsync", fail)
        writer.write(str(saved), render({"new": 2}))
        assert writer.wait(TIMEOUT)
    assert writer.needs_rewrite
    assert os.listdir(saved.parent) == [saved.name]

    writer.write(str(saved), render({"new": 3}))

    assert writer.wait(TIMEOUT)
    assert _values(saved) == {"new": "3"}


def test_a_thread_that_cannot_start_leaves_the_writer_usable(saved, monkeypatch):
    def fail(_thread):
        raise RuntimeError("can't start new thread")

    writer = VariablesFileWriter()
    with monkeypatch.context() as patched:
        patched.setattr(threading.Thread, "start", fail)
        with pytest.raises(RuntimeError):
            writer.write(str(saved), render({"new": 2}))
    assert writer.wait(TIMEOUT)

    writer.write(str(saved), render({"new": 3}))

    assert writer.wait(TIMEOUT)
    assert _values(saved) == {"new": "3"}


def test_the_rename_is_synced_through_the_directory(saved, monkeypatch):
    synced = []
    real = os.fsync

    def fsync(fd):
        synced.append(stat.S_ISDIR(os.fstat(fd).st_mode))
        real(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    writer = VariablesFileWriter()

    writer.write(str(saved), render({"new": 2}))

    assert writer.wait(TIMEOUT)
    assert synced == [False, True]
