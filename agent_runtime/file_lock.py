"""Advisory exclusive locks on an open file, for POSIX and Windows.

POSIX uses ``flock``. Windows locks one byte far past the end of the file,
so the file's contents stay readable through other handles while it is held.

The two differ in one way callers must know about: a POSIX lock belongs to
the open file and survives in a child process that inherits the descriptor;
a Windows lock belongs to the process that took it and is never inherited.
"""

from __future__ import annotations

import os
import time
from typing import IO

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

INHERITED_BY_CHILDREN = fcntl is not None

_WINDOWS_LOCK_OFFSET = 0x7FFF0000


def _windows_lock_byte(handle: IO, mode: int) -> None:
    handle.flush()
    descriptor = handle.fileno()
    position = os.lseek(descriptor, 0, os.SEEK_CUR)
    try:
        os.lseek(descriptor, _WINDOWS_LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(descriptor, mode, 1)
    finally:
        os.lseek(descriptor, position, os.SEEK_SET)


def try_lock(handle: IO) -> bool:
    """Take the lock without waiting; return whether it was taken."""
    try:
        if fcntl is not None:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            _windows_lock_byte(handle, msvcrt.LK_NBLCK)
    except OSError:
        return False
    return True


def lock(handle: IO, timeout_seconds: float | None = None) -> bool:
    """Wait for the lock. Returns False only if *timeout_seconds* elapsed first."""
    if fcntl is not None and timeout_seconds is None:
        fcntl.flock(handle, fcntl.LOCK_EX)
        return True
    deadline = None if timeout_seconds is None else time.monotonic() + timeout_seconds
    while not try_lock(handle):
        if deadline is not None and time.monotonic() >= deadline:
            return False
        time.sleep(0.01)
    return True


def unlock(handle: IO) -> None:
    if fcntl is not None:
        fcntl.flock(handle, fcntl.LOCK_UN)
    else:
        _windows_lock_byte(handle, msvcrt.LK_UNLCK)
