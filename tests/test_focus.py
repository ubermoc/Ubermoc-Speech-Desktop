"""Focus detection: which application is in front, and what its override key is."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("py_modules", "", "desktop", os.path.join("desktop", "shim")):
    sys.path.insert(0, os.path.join(ROOT, sub))

import focus  # noqa: E402
import ubermoc_apps  # noqa: E402


class AppId(unittest.TestCase):
    def test_desktop_file_wins_over_window_class(self):
        self.assertEqual(focus.app_id_of("konsole", "org.kde.konsole"), "org.kde.konsole")
        self.assertEqual(focus.app_id_of("firefox", "firefox.desktop"), "firefox")

    def test_window_class_is_the_fallback(self):
        self.assertEqual(focus.app_id_of("Code", ""), "Code")

    def test_proton_games_use_the_steam_appid(self):
        self.assertEqual(focus.app_id_of("steam_app_570", ""), "570")
        self.assertEqual(focus.app_id_of("", "steam_app_570"), "570")

    def test_every_id_is_a_valid_override_key(self):
        for cls, df in (("My App!", ""), ("a b/c", ""), ("", "x y.desktop"), ("../..", "")):
            got = focus.app_id_of(cls, df)
            self.assertTrue(got == "" or ubermoc_apps.valid_appid(got), (cls, df, got))

    def test_nothing_usable_is_empty(self):
        self.assertEqual(focus.app_id_of("", ""), "")
        self.assertEqual(focus.app_id_of("...", ""), "")


class Reports(unittest.TestCase):
    def setUp(self):
        self.seen = []
        self.f = focus.Focus(lambda a, n: self.seen.append(a))

    def test_a_change_is_reported_once_and_remembered_newest_first(self):
        self.f.report("firefox", "firefox")
        self.f.report("firefox", "firefox")
        self.f.report("konsole", "org.kde.konsole")
        self.f.report("firefox", "firefox")
        self.assertEqual(self.seen, ["firefox", "org.kde.konsole", "firefox"])
        self.assertEqual([r["appid"] for r in self.f.status()["recent"]], ["firefox", "org.kde.konsole"])
        self.assertEqual(self.f.status()["current"]["appid"], "firefox")

    def test_anything_that_holds_focus_is_reported_even_the_shell(self):
        self.f.report("firefox", "firefox")
        self.f.report("plasmashell", "org.kde.plasmashell")
        self.assertEqual(self.seen, ["firefox", "org.kde.plasmashell"])

    def test_installed_apps_are_listed_for_the_picker(self):
        apps = focus.installed_apps()
        self.assertTrue(all(ubermoc_apps.valid_appid(a["appid"]) and a["name"] for a in apps))
        self.assertEqual(apps, sorted(apps, key=lambda a: a["name"].lower()))

    def test_the_recent_list_is_capped(self):
        for i in range(focus.MAX_RECENT + 10):
            self.f.report(f"app{i}", "")
        self.assertEqual(len(self.f.status()["recent"]), focus.MAX_RECENT)

    def test_a_failing_callback_never_escapes(self):
        def boom(a, n):
            raise RuntimeError("x")
        focus.Focus(boom).report("firefox", "firefox")


if __name__ == "__main__":
    unittest.main()


class RecommendedModels(unittest.TestCase):
    def test_the_two_recommended_models_are_first_and_labelled(self):
        import ubermoc_models
        rows = ubermoc_models.visible_models(lambda n: False)
        self.assertEqual([(r["name"], r["recommended"]) for r in rows[:2]],
                         [("parakeet-tdt-0.6b-v2", "Recommended"), ("small.en", "Lighter option")])
        self.assertTrue(all(r["recommended"] == "" for r in rows[2:]))
