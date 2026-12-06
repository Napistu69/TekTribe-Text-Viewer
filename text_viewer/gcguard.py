"""Pause Python's cycle collector while work runs on a helper thread.

A collection on a helper thread can free an old Tk object and abort the program
("Tcl_AsyncDelete: async handler deleted by the wrong thread"). With the collector
paused, it only ever runs on the main thread, before and after.
"""
from __future__ import annotations

import contextlib
import gc
import threading

_lock = threading.Lock()
_users = 0
_was_on = False


@contextlib.contextmanager
def paused():
    global _users, _was_on
    with _lock:
        if _users == 0:
            _was_on = gc.isenabled()
            gc.disable()
        _users += 1
    try:
        yield
    finally:
        with _lock:
            _users -= 1
            if _users == 0 and _was_on:
                gc.enable()
