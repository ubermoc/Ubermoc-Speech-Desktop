"""Start at login and the tray icon's plumbing (no real systemctl, no real desktop)."""
import os
import subprocess
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("py_modules", "", "desktop", os.path.join("desktop", "shim")):
    sys.path.insert(0, os.path.join(ROOT, sub))

import autostart  # noqa: E402


def fake(state):
    def run(cmd, **kw):
        verb = cmd[2]
        if verb == "enable":
            state["on"] = True
        elif verb == "disable":
            state["on"] = False
        out = "enabled" if state["on"] else "disabled"
        return subprocess.CompletedProcess(cmd, 0 if verb != "is-enabled" or state["on"] else 1, out if verb == "is-enabled" else "", "")
    return run


class Autostart(unittest.TestCase):
    def test_enable_and_disable_for_the_next_login(self):
        state = {"on": True}
        with mock.patch("subprocess.run", fake(state)):
            self.assertTrue(autostart.is_enabled())
            self.assertEqual(autostart.set_enabled(False)["enabled"], False)
            self.assertFalse(autostart.is_enabled())
            r = autostart.set_enabled(True)
            self.assertEqual((r["ok"], r["enabled"]), (True, True))

    def test_a_missing_systemctl_never_raises(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError("systemctl")):
            self.assertFalse(autostart.is_enabled())
            self.assertFalse(autostart.set_enabled(True)["ok"])

    def test_the_installer_enables_it_by_default_and_respects_a_choice_to_turn_it_off(self):
        text = open(os.path.join(ROOT, "scripts", "install-desktop.sh")).read()
        self.assertIn("enable --now ubermoc-speech.service", text)
        self.assertIn('= "disabled"', text)


if __name__ == "__main__":
    unittest.main()


class MenuContent(unittest.TestCase):
    """The tray menu holds the everyday settings (no page needed) and routes each choice to the backend."""

    def setUp(self):
        import traymenu
        import ubermoc_apps
        import ubermoc_models
        import ubermoc_typing
        self.tm = traymenu
        self.mods = (ubermoc_models, ubermoc_typing, ubermoc_apps)
        self.calls = []
        calls = self.calls

        class P:
            settings = {"model": "parakeet-tdt-0.6b-v2", "secondary_model": "small.en", "keep_loaded": True,
                        "type_speed": "fast", "overrides": {"com.x.app": {"name": "X App", "kind": "desktop", "model": "small.en"}}}

            def _load_settings(s): return s.settings
            def _selected(s): return s.settings["model"]
            def _secondary(s): return s.settings["secondary_model"]
            def _model_ok(s, n): return n in ("parakeet-tdt-0.6b-v2", "small.en")
            def loaded_models(s): return ["parakeet-tdt-0.6b-v2"]
            def _vad_on(s, n, o=None): return n == "small.en"

            def __getattr__(s, name):
                async def f(*a): calls.append((name, a))
                return f
        self.plugin = P()

        class F:
            def status(s): return {"current": {"appid": "org.kde.plasmashell", "name": "Plasma"},
                                   "recent": [{"appid": "org.kde.plasmashell", "name": "Plasma"},
                                              {"appid": "com.x.app", "name": "X App"}]}
        self.focus = F()

    def tree(self):
        import asyncio
        self.loop = asyncio.new_event_loop()
        return self.tm.build(self.plugin, self.loop, self.focus, *self.mods, lambda: None, lambda: None,
                             lambda: True, lambda on: None)

    def find(self, nodes, label_start):
        for n in nodes:
            if n.get("label", "").startswith(label_start):
                return n
            hit = self.find(n.get("children") or [], label_start)
            if hit:
                return hit

    def test_the_menu_has_the_settings_and_the_shell_is_not_the_target_app(self):
        t = self.tree()
        labels = [n.get("label", "") for n in t]
        for want in ("Main model", "Secondary model", "Keep both", "Voice detector", "Typing speed", "Spoken symbols",
                     "Press before typing", "Press after typing", "X App", "Start at login", "More settings", "Quit"):
            self.assertTrue(any(l.startswith(want) for l in labels), want)
        self.assertTrue(labels[0].startswith("X App"))          # the header names the app that was in front

    def test_radio_and_check_state_reflect_the_settings(self):
        t = self.tree()
        main = self.find(t, "Main model")["children"]
        self.assertEqual([(c["label"].split(" (")[0].split(" · ")[-1], c["radio"]) for c in main],
                         [("parakeet-tdt-0.6b-v2", True), ("small.en", False)])
        self.assertTrue(self.find(t, "Keep both")["check"])
        speed = self.find(t, "Everywhere")["children"]
        self.assertEqual([c["radio"] for c in speed], [True, False, False])

    def test_a_choice_runs_the_backend_call(self):
        t = self.tree()
        sm = self.find(t, "Main model")["children"][1]
        sm["do"]()
        self.loop.run_until_complete(__import__("asyncio").sleep(0.05))
        self.assertEqual(self.calls[-1], ("set_model", ("small.en",)))

    def test_the_voice_detector_is_greyed_out_for_a_model_without_one(self):
        vad = self.find(self.tree(), "Voice detector")["children"]
        self.assertFalse(vad[0]["enabled"])       # Parakeet
        self.assertTrue(vad[1]["enabled"])        # small.en

    def test_each_setting_offers_only_its_own_choices(self):
        t = self.tree()
        sub = lambda name: [c["label"] for c in self.find(t, name)["children"]]          # noqa: E731
        self.assertEqual(sub("Voice detector"), ["Main model: not available", "Secondary model: on"])
        self.assertEqual(sub("Spoken symbols"), ["Everywhere", "X App"])
        self.assertEqual([c["label"] for c in self.find(self.find(t, "Spoken symbols")["children"], "Everywhere")["children"]],
                         ["Type the word", "Type the symbol"])
        self.assertEqual([c["label"] for c in self.find(self.find(t, "Press before typing")["children"], "Everywhere")["children"]],
                         ["None", "Enter"])
        self.assertEqual(sub("Typing speed")[0], "Everywhere")
        for c in self.find(t, "Main model")["children"]:
            self.assertNotIn(c["label"], ("Fast", "Normal", "Slow", "None", "Enter"))


class SubmenuAnswers(unittest.TestCase):
    """Asking the host's way for one submenu must return that submenu, not the whole menu again."""

    def test_a_request_for_a_submenu_returns_only_that_submenu(self):
        try:
            import gi  # noqa: F401
            gi.require_version("Gio", "2.0")
        except Exception:  # noqa: BLE001
            self.skipTest("PyGObject is not installed")
        import tray
        nodes = [{"label": "Head", "enabled": False},
                 {"label": "Speed", "children": [{"label": "Fast", "radio": True}, {"label": "Slow", "radio": False}]},
                 {"label": "Symbols", "children": [{"label": "Word", "radio": True}]}]
        t = tray.Tray(lambda: nodes)
        root = t._layout(0, -1).unpack()[1]
        self.assertEqual([k[1]["label"] for k in root[2]], ["Head", "Speed", "Symbols"])
        speed_id = root[2][1][0]
        sub = t._layout(speed_id, -1).unpack()[1]
        self.assertEqual(sub[0], speed_id)
        self.assertEqual([k[1]["label"] for k in sub[2]], ["Fast", "Slow"])
        self.assertEqual(t._layout(speed_id, 0).unpack()[1][2], [])
