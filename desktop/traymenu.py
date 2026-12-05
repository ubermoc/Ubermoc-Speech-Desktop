# Copyright (c) 2026 ubermoc. All rights reserved.
# Proprietary and confidential. See the LICENSE file.
"""The content of the tray menu: the everyday settings, so they can be changed without opening the page.

`build(...)` returns a tree of nodes the tray draws:
  {"label", "enabled", "sep", "check": None|bool, "radio": None|bool, "children": [...], "do": callable}
It reads the backend's settings (cheap, no waiting) and every action is handed to the service's event loop.
"""
import asyncio

SHELL = {"plasmashell", "org.kde.plasmashell", "krunner", "org.kde.krunner"}


def _n(label, do=None, **kw):
    return {"label": label, "do": do, **kw}


def _sep():
    return {"sep": True}


def target_app(focus_status: dict) -> dict:
    """The application the menu's "This application" part is about: the one in front, or the last real
    one when the desktop shell itself (the tray popup) has focus."""
    cur = focus_status.get("current") or {}
    if cur.get("appid") and cur["appid"].lower() not in SHELL:
        return cur
    for r in focus_status.get("recent") or []:
        if r["appid"].lower() not in SHELL:
            return r
    return {"appid": "", "name": ""}


def build(plugin, loop, focus, models_mod, typing_mod, apps_mod, open_settings, quit_app,
          get_autostart, set_autostart) -> list:
    """One top-level entry per setting. Opening an entry shows only that setting's choices."""
    def run(coro_fn, *args):
        """Run a backend coroutine on the service's event loop (the menu lives on the GLib thread)."""
        return lambda: asyncio.run_coroutine_threadsafe(coro_fn(*args), loop)

    s = plugin._load_settings()
    glob, sec = plugin._selected(), plugin._secondary()
    rows = [m for m in models_mod.visible_models(plugin._model_ok) if m["installed"]]
    loaded = set(plugin.loaded_models())
    app = target_app(focus.status())
    overrides = typing_mod.normalize_overrides(s.get("overrides"))
    ov = overrides.get(app["appid"])
    aid, aname = app["appid"], app["name"]

    def mlabel(m):
        tag = f"★ {m['recommended']} · " if m["recommended"] else ""
        return f"{tag}{m['name']} ({m['size_mb']} MB){' · loaded' if m['name'] in loaded else ''}"

    def vad_state(name):
        return bool(name) and models_mod.vad_supported(name), plugin._vad_on(name, None) if name else False

    now = apps_mod.model_for(ov, glob, plugin._model_ok, sec) if aid else glob
    head = f"{aname} → {now}" if aname and now else (f"Main model: {glob}" if glob else "No model downloaded")
    nodes = [_n(head, enabled=False), _sep()]

    # --- models
    nodes.append(_n("Main model", children=[
        _n(mlabel(m), run(plugin.set_model, m["name"]), radio=(m["name"] == glob)) for m in rows
    ] or [_n("No model downloaded yet", enabled=False)]))
    nodes.append(_n("Secondary model", children=[
        _n("None", run(plugin.set_secondary_model, ""), radio=(not sec))
    ] + [_n(mlabel(m), run(plugin.set_secondary_model, m["name"]), radio=(m["name"] == sec)) for m in rows]))
    keep = apps_mod.flag_of(s.get("keep_loaded"))
    nodes.append(_n("Keep both models loaded", run(plugin.set_keep_loaded, not keep), check=keep))

    # --- voice detector: on or off, for the main and for the secondary model
    gv, gon = vad_state(glob)
    sv, son = vad_state(sec)
    nodes.append(_n("Voice detector", children=[
        _n("Main model: " + ("on" if gon else "off") if gv else "Main model: not available", run(plugin.set_model_vad, glob, not gon),
           enabled=gv, check=gon if gv else None),
        _n(("Secondary model: " + ("on" if son else "off")) if sv else ("Secondary model: not available" if sec else "Secondary model: none chosen"),
           run(plugin.set_model_vad, sec, not son), enabled=sv, check=son if sv else None),
    ]))
    nodes.append(_sep())

    # --- typing speed, spoken symbols, keys before / after: for everything, and for the application in front
    speed = s.get("type_speed") if s.get("type_speed") in typing_mod.TIMING else "normal"
    symbols = "symbols" if s.get("type_symbols") == "symbols" else "words"
    method = s.get("type_method") if s.get("type_method") in ("keyboard", "steam") else "keyboard"
    SPEEDS = (("fast", "Fast"), ("normal", "Normal"), ("slow", "Slow"))
    SYMS = (("words", "Type the word"), ("symbols", "Type the symbol"))
    ov_field = lambda f, v: run(plugin.set_override_field, aid, f, v)          # noqa: E731

    def both(title, everywhere_items, app_items):
        kids = [_n("Everywhere", children=everywhere_items)]
        if ov:
            kids.append(_n(aname, children=app_items))
        return _n(title, children=kids)

    nodes.append(both("Typing speed",
        [_n(t, run(plugin.set_typing, symbols, method, v), radio=(speed == v)) for v, t in SPEEDS],
        [_n(f"Same as everywhere ({speed})", ov_field("speed", ""), radio=not ov.get("speed"))] +
        [_n(t, ov_field("speed", v), radio=(ov.get("speed") == v)) for v, t in SPEEDS] if ov else []))
    nodes.append(both("Spoken symbols",
        [_n(t, run(plugin.set_typing, v, method, speed), radio=(symbols == v)) for v, t in SYMS],
        [_n(f"Same as everywhere ({dict(SYMS)[symbols].lower()})", ov_field("symbols", ""), radio=not ov.get("symbols"))] +
        [_n(t, ov_field("symbols", v), radio=(ov.get("symbols") == v)) for v, t in SYMS] if ov else []))

    def key_choices(which, action, app_id=""):
        mode = action.get("mode")
        items = [_n(t, (run(plugin.set_key_action, which, v, [], app_id) if app_id else run(plugin.set_key_action, which, v, [])),
                    radio=(mode == v)) for v, t in (("none", "None"), ("enter", "Enter"))]
        if mode == "custom":
            items.append(_n("Recorded key: " + typing_mod.action_label(action), enabled=False, radio=True))
        return items
    for which, title in (("before", "Press before typing"), ("after", "Press after typing")):
        nodes.append(both(title, key_choices(which, typing_mod.normalize_action(s.get(which))),
                          key_choices(which, ov.get(which) or {}, aid) if ov else []))
    nodes.append(_sep())

    # --- the application in front
    if not aid:
        nodes.append(_n("Application in front: none", enabled=False))
    elif not ov:
        nodes.append(_n(f"Give {aname} its own settings", run(plugin.add_override, aid, aname, "desktop")))
    else:
        cur_model = ov.get("model") or ""
        cur_sec = bool(ov.get("use_secondary")) and not cur_model

        async def pick_model(value):
            await plugin.set_override_field(aid, "use_secondary", value == "__secondary")
            return await plugin.set_override_field(aid, "model", "" if value == "__secondary" else value)

        model_kids = [_n(f"Same as main ({glob or 'none'})", run(pick_model, ""), radio=(not cur_model and not cur_sec))]
        if sec:
            model_kids.append(_n(f"Secondary model ({sec})", run(pick_model, "__secondary"), radio=cur_sec))
        model_kids += [_n(mlabel(m), run(pick_model, m["name"]), radio=(cur_model == m["name"])) for m in rows]
        cur_vad = ov.get("vad")
        nodes.append(_n(f"{aname}: model", children=model_kids))
        nodes.append(_n(f"{aname}: voice detector", children=[
            _n("Same as the model's setting", ov_field("vad", ""), radio=(cur_vad is None)),
            _n("On", ov_field("vad", True), radio=(cur_vad is True)),
            _n("Off", ov_field("vad", False), radio=(cur_vad is False))]))
        nodes.append(_n(f"Remove {aname}'s own settings", run(plugin.remove_override, aid)))

    # --- the service
    nodes += [_sep(), _n("Start at login", lambda: set_autostart(not get_autostart()), check=bool(get_autostart())),
              _n("More settings…", open_settings), _n("Quit", quit_app)]
    return nodes
