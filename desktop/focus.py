# Copyright (c) 2026 ubermoc. All rights reserved.
# Proprietary and confidential. See the LICENSE file.
"""Which application has focus on this desktop, so per-application overrides can apply.

Desktop only (the Decky edition gets the running app from Steam). Backends, tried in this order:
  * KDE Plasma (Wayland and X11): a tiny KWin script reports every focus change to this service over
    D-Bus. Needs PyGObject (`gi`); without it KDE falls through to the X11 probe.
  * X11 (and XWayland windows): `xdotool` polled once a second.
Anything else (GNOME, sway, Hyprland on Wayland) has no backend yet: the focused app stays unknown and
every dictation uses the Global options. Nothing here ever raises into the service.

An application is identified by its desktop file name (`org.kde.konsole`), else its window class
(`firefox`); the same id is the key of its override.
"""
import configparser
import glob
import os
import re
import shutil
import subprocess
import threading
import time

import decky

BUS_NAME = "org.ubermoc.Speech.Focus"
OBJ_PATH = "/Focus"
IFACE = "org.ubermoc.Speech.Focus"
SCRIPT_NAME = "ubermoc-speech-focus"
MAX_RECENT = 25

KWIN_JS = """\
function report(w) {
    if (!w) return;
    callDBus("%(bus)s", "%(path)s", "%(iface)s", "Report",
             String(w.resourceClass || ""), String(w.desktopFileName || ""), String(w.caption || ""));
}
if (workspace.windowActivated) {            // Plasma 6
    workspace.windowActivated.connect(report);
    report(workspace.activeWindow);
} else {                                    // Plasma 5
    workspace.clientActivated.connect(report);
    report(workspace.activeClient);
}
""" % {"bus": BUS_NAME, "path": OBJ_PATH, "iface": IFACE}


def app_id_of(resource_class: str, desktop_file: str) -> str:
    """The override key of a window: its desktop file name, else its window class. "" = not usable."""
    for raw in (desktop_file, resource_class):
        raw = (raw or "").strip()
        m = re.fullmatch(r"steam_app_(\d+)", raw)
        if m:
            return m.group(1)           # a Proton game: the same key as on the Steam Deck
        if raw.endswith(".desktop"):
            raw = raw[:-len(".desktop")]
        raw = re.sub(r"[^A-Za-z0-9._+-]", "-", raw).strip(".-")[:128]
        if raw:
            return raw
    return ""


def _desktop_dirs():
    home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    dirs = [home] + (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    dirs += ["/var/lib/flatpak/exports/share", os.path.join(home, "flatpak", "exports", "share")]
    return [os.path.join(d, "applications") for d in dirs if d]


def display_name(app_id: str, resource_class: str = "", caption: str = "") -> str:
    """A readable name: `Name=` of the app's .desktop file, else the window class, else the id."""
    for d in _desktop_dirs():
        for cand in (os.path.join(d, app_id + ".desktop"), *glob.glob(os.path.join(d, "*", app_id + ".desktop"))):
            if os.path.isfile(cand):
                try:
                    cp = configparser.RawConfigParser(strict=False, interpolation=None)
                    cp.read(cand, encoding="utf-8")
                    name = cp.get("Desktop Entry", "Name", fallback="").strip()
                    if name:
                        return name[:120]
                except Exception:  # noqa: BLE001
                    pass
    return (resource_class or app_id)[:120]


_installed_cache = (0.0, [])


def installed_apps() -> list:
    """Every application with a visible launcher, [{"appid", "name"}] sorted by name (cached for a minute).
    The id is the .desktop file name, which is also what KDE reports as the window's desktop file."""
    global _installed_cache
    if time.time() - _installed_cache[0] < 60:
        return _installed_cache[1]
    found = {}
    for d in reversed(_desktop_dirs()):                      # the user's own folder is read last and wins
        for path in glob.glob(os.path.join(d, "**", "*.desktop"), recursive=True):
            app_id = app_id_of("", os.path.basename(path))
            if not app_id:
                continue
            try:
                cp = configparser.RawConfigParser(strict=False, interpolation=None)
                cp.read(path, encoding="utf-8")
                e = cp["Desktop Entry"]
                if e.get("Type", "Application") != "Application" or e.get("NoDisplay", "").lower() == "true" \
                        or e.get("Hidden", "").lower() == "true":
                    continue
                name = e.get("Name", "").strip()
            except Exception:  # noqa: BLE001
                continue
            if name:
                found[app_id] = {"appid": app_id, "name": name[:120]}
    out = sorted(found.values(), key=lambda a: a["name"].lower())
    _installed_cache = (time.time(), out)
    return out


class Focus:
    """Watches focus and calls `on_change(app_id, name)` on every change (from a worker thread).
    `recent` is the applications seen focused lately, newest first, for the settings page."""

    def __init__(self, on_change):
        self.on_change = on_change
        self.backend = "none"
        self.current = {"appid": "", "name": ""}
        self.recent = []
        self._lock = threading.Lock()
        self._stop = threading.Event()

    # -- shared -----------------------------------------------------------------------------
    def report(self, resource_class: str, desktop_file: str, caption: str = ""):
        app_id = app_id_of(resource_class, desktop_file)
        if not app_id:
            return                      # a window with no usable identity: keep the last one
        name = display_name(app_id, resource_class, caption)
        with self._lock:
            if app_id == self.current["appid"]:
                return
            self.current = {"appid": app_id, "name": name}
            self.recent = [r for r in self.recent if r["appid"] != app_id]
            self.recent.insert(0, {"appid": app_id, "name": name})
            del self.recent[MAX_RECENT:]
        try:
            self.on_change(app_id, name)
        except Exception as e:  # noqa: BLE001
            decky.logger.warning(f"focus callback failed: {e}")

    def status(self) -> dict:
        with self._lock:
            return {"backend": self.backend, "current": dict(self.current), "recent": [dict(r) for r in self.recent],
                    "installed": installed_apps()}

    # -- start / stop -----------------------------------------------------------------------
    def start(self) -> str:
        kde = "kde" in (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower()
        if kde and self._start_kwin():
            self.backend = "kwin"
        elif os.environ.get("DISPLAY") and shutil.which("xdotool") and self._xdotool_once() is not None:
            self.backend = "xdotool"
            threading.Thread(target=self._poll_xdotool, daemon=True, name="focus-xdotool").start()
        else:
            self.backend = "none"
            decky.logger.info("no focus detector for this desktop: every application uses the Global options")
        decky.logger.info(f"focus detector: {self.backend}")
        return self.backend

    def stop(self):
        self._stop.set()
        self._unload_kwin_script()

    # -- X11 --------------------------------------------------------------------------------
    @staticmethod
    def _xdotool_once():
        """(class, caption) of the focused X11 window, ("", "") if none, None if xdotool cannot ask."""
        try:
            r = subprocess.run(["xdotool", "getactivewindow", "getwindowclassname"], capture_output=True,
                               text=True, timeout=2)
        except Exception:  # noqa: BLE001
            return None
        if r.returncode != 0:
            return ("", "") if "BadWindow" in r.stderr or "no window" in r.stderr.lower() or not r.stderr.strip() else None
        return (r.stdout.strip(), "")

    def _poll_xdotool(self):
        while not self._stop.wait(1.0):
            got = self._xdotool_once()
            if got and got[0]:
                self.report(got[0], "", got[1])

    # -- KDE: a KWin script calls Report() over D-Bus ----------------------------------------
    def _start_kwin(self) -> bool:
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib
        except Exception as e:  # noqa: BLE001
            decky.logger.info(f"KDE focus detector needs PyGObject (python3-gi): {e}")
            return False
        xml = (f'<node><interface name="{IFACE}"><method name="Report">'
               '<arg type="s" name="resource_class" direction="in"/><arg type="s" name="desktop_file" direction="in"/>'
               '<arg type="s" name="caption" direction="in"/></method></interface></node>')
        ready = threading.Event()
        state = {"ok": False}

        def on_call(conn, sender, path, iface, method, params, invocation):
            try:
                self.report(*params.unpack())
            finally:
                invocation.return_value(None)

        def bus_acquired(conn, name):
            try:
                conn.register_object(OBJ_PATH, Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0], on_call, None, None)
                state["ok"] = True
            except Exception as e:  # noqa: BLE001
                decky.logger.warning(f"could not export the focus object: {e}")
            ready.set()

        def name_lost(conn, name):
            ready.set()

        import glib_thread
        if not glib_thread.ensure():
            return False
        Gio.bus_own_name(Gio.BusType.SESSION, BUS_NAME, Gio.BusNameOwnerFlags.REPLACE,
                         bus_acquired, None, name_lost)
        if not ready.wait(5) or not state["ok"]:
            return False
        return self._load_kwin_script()

    def _kwin(self, path, iface, member, *args):
        """Call KWin over the session bus with `busctl` (no other dependency)."""
        sig = "".join("s" if isinstance(a, str) else "i" for a in args)
        r = subprocess.run(["busctl", "--user", "call", "org.kde.KWin", path, iface, member, sig,
                            *[str(a) for a in args]], capture_output=True, text=True, timeout=5)
        return r.returncode, r.stdout.strip(), r.stderr.strip()

    def _load_kwin_script(self) -> bool:
        try:
            state_dir = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
            path = os.path.join(state_dir, f"{SCRIPT_NAME}.js")
            with open(path, "w", encoding="utf-8") as f:
                f.write(KWIN_JS)
            self._unload_kwin_script()                    # a script left over from a crashed run
            rc, out, err = self._kwin("/Scripting", "org.kde.kwin.Scripting", "loadScript", path, SCRIPT_NAME)
            if rc != 0 or not out.startswith("i "):
                decky.logger.info(f"KWin would not load the focus script: {err or out}")
                return False
            sid = int(out.split()[1])
            for obj in (f"/Scripting/Script{sid}", f"/{sid}"):    # Plasma 6, then Plasma 5
                rc, _, _ = self._kwin(obj, "org.kde.kwin.Script", "run")
                if rc == 0:
                    return True
            return False
        except Exception as e:  # noqa: BLE001
            decky.logger.info(f"KWin focus script failed: {e}")
            return False

    def _unload_kwin_script(self):
        try:
            self._kwin("/Scripting", "org.kde.kwin.Scripting", "unloadScript", SCRIPT_NAME)
        except Exception:  # noqa: BLE001
            pass
