# Copyright (c) 2026 ubermoc. All rights reserved.
# Proprietary and confidential. See the LICENSE file.
"""The notification-area (system tray) icon, for KDE Plasma and any desktop with a StatusNotifier host
(GNOME with the AppIndicator extension, Xfce, Cinnamon, ...). Needs PyGObject; without it there is no
icon and the service works as before.

The icon speaks the StatusNotifierItem protocol and its menu the dbusmenu protocol, both over D-Bus with
Gio, so no extra package is needed. A click on the icon shows the menu; the menu itself (built by
traymenu.py) holds the everyday settings, so nothing opens a page unless you pick "More settings…".
"""
import os
import subprocess
import threading

import decky
import glib_thread

ICON = "audio-input-microphone"
SNI_IFACE = "org.kde.StatusNotifierItem"
SNI_PATH = "/StatusNotifierItem"
MENU_IFACE = "com.canonical.dbusmenu"
MENU_PATH = "/MenuBar"
WATCHER = "org.kde.StatusNotifierWatcher"

SNI_XML = """<node><interface name="org.kde.StatusNotifierItem">
<property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
<property name="WindowId" type="u" access="read"/><property name="IconName" type="s" access="read"/>
<property name="IconPixmap" type="a(iiay)" access="read"/><property name="OverlayIconName" type="s" access="read"/>
<property name="AttentionIconName" type="s" access="read"/><property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
<property name="ItemIsMenu" type="b" access="read"/><property name="Menu" type="o" access="read"/>
<method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
<signal name="NewIcon"/><signal name="NewToolTip"/><signal name="NewStatus"><arg type="s"/></signal>
</interface></node>"""

MENU_XML = """<node><interface name="com.canonical.dbusmenu">
<property name="Version" type="u" access="read"/><property name="TextDirection" type="s" access="read"/>
<property name="Status" type="s" access="read"/><property name="IconThemePath" type="as" access="read"/>
<method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
 <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
<method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/>
 <arg type="a(ia{sv})" direction="out"/></method>
<method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
<method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/></method>
<method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
<method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
<method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/></method>
<signal name="ItemsPropertiesUpdated"><arg type="a(ia{sv})"/><arg type="a(ias)"/></signal>
<signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
<signal name="ItemActivationRequested"><arg type="i"/><arg type="u"/></signal>
</interface></node>"""

class Tray:
    """`menu()` returns the node tree (see traymenu.py); `quit` is not needed here: it is a menu action."""

    def __init__(self, menu):
        self.menu = menu
        self.rev = 1
        self.ok = False
        self._conn = None
        self._acts = {}          # menu id -> callable, from the latest build

    # -- menu content -----------------------------------------------------------------------
    def _build(self):
        """Build the whole tree from the current settings. Fresh ids every time; remembers every node so a
        later request for one submenu is answered with that submenu only."""
        from gi.repository import GLib
        V = GLib.Variant
        try:
            nodes = self.menu()
        except Exception as e:  # noqa: BLE001
            decky.logger.warning(f"tray menu failed: {e}")
            nodes = [{"label": "Ubermoc Speech", "enabled": False}]
        counter = [0]
        flat, acts, kids_of = {}, {}, {}

        def make(node):
            counter[0] += 1
            i = counter[0]
            p = {}
            if node.get("sep"):
                p["type"] = V("s", "separator")
            else:
                p["label"] = V("s", str(node.get("label", "")))
                p["enabled"] = V("b", node.get("enabled", True))
                if node.get("check") is not None:
                    p["toggle-type"] = V("s", "checkmark")
                    p["toggle-state"] = V("i", 1 if node["check"] else 0)
                elif node.get("radio") is not None:
                    p["toggle-type"] = V("s", "radio")
                    p["toggle-state"] = V("i", 1 if node["radio"] else 0)
            kids = [make(c) for c in node.get("children") or []]
            if kids:
                p["children-display"] = V("s", "submenu")
            flat[i] = p
            kids_of[i] = kids
            if node.get("do"):
                acts[i] = node["do"]
            return i

        flat[0] = {"children-display": V("s", "submenu")}
        kids_of[0] = [make(n) for n in nodes]
        self._flat, self._kids, self._acts = flat, kids_of, acts

    def _subtree(self, i, depth):
        """The layout variant of node `i` and (to `depth` levels, -1 = all) everything below it."""
        from gi.repository import GLib
        kids = []
        if depth != 0:
            kids = [GLib.Variant("(ia{sv}av)", self._subtree(k, depth - 1 if depth > 0 else -1)) for k in self._kids.get(i, [])]
        return (i, self._flat.get(i, {}), kids)

    def _layout(self, parent=0, depth=-1):
        from gi.repository import GLib
        if parent == 0 or not getattr(self, "_flat", None):
            self._build()                 # the top level is rebuilt each time it is asked for: fresh settings
            parent = parent if parent in self._flat else 0
        elif parent not in self._flat:
            parent = 0
        return GLib.Variant("(u(ia{sv}av))", (self.rev, self._subtree(parent, depth)))

    def _changed(self):
        from gi.repository import GLib
        self.rev += 1
        if self._conn:
            self._conn.emit_signal(None, MENU_PATH, MENU_IFACE, "LayoutUpdated", GLib.Variant("(ui)", (self.rev, 0)))

    # -- start ------------------------------------------------------------------------------
    def start(self) -> bool:
        if not glib_thread.ensure():
            decky.logger.info("no tray icon: PyGObject (python3-gi) is not installed")
            return False
        try:
            from gi.repository import Gio, GLib
        except Exception as e:  # noqa: BLE001
            decky.logger.info(f"no tray icon: {e}")
            return False
        self._Gio, self._GLib = Gio, GLib
        self._name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        ready = threading.Event()

        def sni_call(conn, sender, path, iface, method, params, inv):
            inv.return_value(None)             # the host draws the dbusmenu itself (ItemIsMenu is true)

        def sni_prop(conn, sender, path, iface, name):
            V = GLib.Variant
            return {"Category": V("s", "ApplicationStatus"), "Id": V("s", "ubermoc-speech"),
                    "Title": V("s", "Ubermoc Speech"), "Status": V("s", "Active"), "WindowId": V("u", 0),
                    "IconName": V("s", ICON), "IconPixmap": V("a(iiay)", []), "OverlayIconName": V("s", ""),
                    "AttentionIconName": V("s", ""),
                    "ToolTip": V("(sa(iiay)ss)", (ICON, [], "Ubermoc Speech", "Hold the activator to dictate")),
                    "ItemIsMenu": V("b", True), "Menu": V("o", MENU_PATH)}.get(name)

        def menu_call(conn, sender, path, iface, method, params, inv):
            V = GLib.Variant
            try:
                if method == "GetLayout":
                    parent, depth = params.unpack()[:2]
                    inv.return_value(self._layout(parent, depth))
                elif method == "GetGroupProperties":
                    ids = set(params.unpack()[0])
                    if not getattr(self, "_flat", None):
                        self._build()
                    inv.return_value(V("(a(ia{sv}))", ([(i, p) for i, p in self._flat.items() if not ids or i in ids],)))
                elif method == "GetProperty":
                    i, name = params.unpack()
                    props = (getattr(self, "_flat", None) or {}).get(i, {})
                    inv.return_value(V("(v)", (props.get(name, V("s", "")),)))
                elif method in ("Event", "EventGroup"):
                    events = [params.unpack()[:2]] if method == "Event" else [e[:2] for e in params.unpack()[0]]
                    for i, kind in events:
                        if kind == "clicked":
                            self._clicked(i)
                    inv.return_value(V("(ai)", ([],)) if method == "EventGroup" else None)
                elif method == "AboutToShow":
                    inv.return_value(V("(b)", (False,)))      # nothing changed; never rebuild while it is open
                elif method == "AboutToShowGroup":
                    inv.return_value(V("(aiai)", ([], [])))
                else:
                    inv.return_value(None)
            except Exception as e:  # noqa: BLE001
                decky.logger.warning(f"tray menu {method} failed: {e}")
                inv.return_error_literal(Gio.dbus_error_quark(), 0, str(e))

        def menu_prop(conn, sender, path, iface, name):
            V = GLib.Variant
            return {"Version": V("u", 3), "TextDirection": V("s", "ltr"), "Status": V("s", "normal"),
                    "IconThemePath": V("as", [])}.get(name)

        def acquired(conn, name):
            self._conn = conn
            conn.register_object(SNI_PATH, Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0], sni_call, sni_prop, None)
            conn.register_object(MENU_PATH, Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0], menu_call, menu_prop, None)
            self.ok = True
            ready.set()

        def lost(conn, name):
            ready.set()

        Gio.bus_own_name(Gio.BusType.SESSION, self._name, Gio.BusNameOwnerFlags.NONE, acquired, None, lost)
        if not ready.wait(5) or not self.ok:
            decky.logger.info("no tray icon: could not own a D-Bus name")
            return False

        def watcher_up(conn, name, owner):          # the tray host appeared (or restarted): register again
            conn.call(WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
                      GLib.Variant("(s)", (self._name,)), None, Gio.DBusCallFlags.NONE, 3000, None, self._registered)

        Gio.bus_watch_name(Gio.BusType.SESSION, WATCHER, Gio.BusNameWatcherFlags.NONE, watcher_up, None)
        return True

    def _registered(self, conn, res):
        try:
            conn.call_finish(res)
            decky.logger.info("tray icon registered")
        except Exception as e:  # noqa: BLE001
            decky.logger.info(f"tray icon not accepted by the desktop: {e}")

    def _clicked(self, i):
        act = self._acts.get(i)
        if not act:
            return
        try:
            act()
        except Exception as e:  # noqa: BLE001
            decky.logger.warning(f"tray action failed: {e}")
        # the setting changes on the event loop a moment later; ask the host to redraw after that
        self._GLib.timeout_add(400, lambda: (self._changed(), False)[1])
