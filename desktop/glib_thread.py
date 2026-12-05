# Copyright (c) 2026 ubermoc. All rights reserved.
# Proprietary and confidential. See the LICENSE file.
"""One GLib main loop on one background thread, shared by everything that talks D-Bus with Gio
(the KDE focus detector and the tray icon). Returns None when PyGObject is not installed."""
import threading

_lock = threading.Lock()
_state = {"loop": None, "tried": False}


def ensure():
    with _lock:
        if _state["tried"]:
            return _state["loop"]
        _state["tried"] = True
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import GLib
        except Exception:  # noqa: BLE001
            return None
        loop = GLib.MainLoop()
        started = threading.Event()
        GLib.idle_add(lambda: (started.set(), False)[1])
        threading.Thread(target=loop.run, daemon=True, name="glib").start()
        started.wait(3)
        _state["loop"] = loop
        return loop


def quit():
    loop = _state.get("loop")
    if loop:
        loop.quit()
