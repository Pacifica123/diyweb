"""Configuration transactions without GTK or WPE."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import os

from config import Profile, init, target
from prefs import read_profile, save


class PreferencesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        init(self.folder)
        self.cfg = self.folder / "config.toml"
        self.cfg.write_text(self.cfg.read_text().split("# Карусель")[0]
                            .replace("zoom = 1.0", "zoom = 1.0  # keep")
                            + '\n[other]\nkey = "a#b"\n')
        self.original = read_profile(self.folder)

    def test_old_profile(self):
        self.assertFalse(Profile(self.folder).previews)
        p, saved = save(self.folder, self.original,
                        {"browser.previews": True, "browser.zoom": 1.3,
                         "dns.ipv6": False, "browser.ephemeral": False,
                         "search.base": "https://search.test/base/",
                         "dns.url": "https://dns.test/res", "dns.ip": "9.9.9.9"},
                        "tracker.test\n", "ok.tracker.test\n")
        self.assertTrue(p.previews)
        self.assertFalse(p.ipv6 or p.ephemeral)
        self.assertEqual(p.doh.hostname, "dns.test")
        self.assertEqual(p.ip, "9.9.9.9")
        self.assertEqual(p.home, "https://search.test/base/")
        self.assertTrue(p.rules.denied("tracker.test"))
        self.assertFalse(p.rules.denied("ok.tracker.test"))
        self.assertEqual(saved, read_profile(self.folder))
        self.assertIn('key = "a#b"', self.cfg.read_text())
        self.assertIn("zoom = 1.3  # keep", self.cfg.read_text())
        self.assertTrue(Profile(self.folder).previews)

    def test_no_write_on_invalid_settings(self):
        for fields, rules in [({"dns.ip": "name.test"}, ""),
                              ({"dns.url": "http://dns.test/"}, ""),
                              ({"browser.zoom": 4}, ""),
                              ({"browser.previews": 1}, ""),
                              ({"browser.zoom": 1.1}, "*.bad.test")]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                save(self.folder, self.original, fields, rules, "test")
            self.assertEqual(read_profile(self.folder), self.original)

    def test_stale_write_rejected(self):
        (self.folder / "allow.txt").write_text("local.test")
        with self.assertRaisesRegex(ValueError, "извне"):
            save(self.folder, self.original, {}, "", "")
        self.assertEqual((self.folder / "allow.txt").read_text(), "local.test")

    def test_rollback(self):
        replace = os.replace

        def fail_once(src, dst):
            if src.name == "allow.txt":
                raise OSError("test failure")
            replace(src, dst)

        with patch("prefs.os.replace", side_effect=fail_once), self.assertRaises(OSError):
            save(self.folder, self.original, {"browser.zoom": 2}, "ads.test", "ok.test")
        self.assertEqual(read_profile(self.folder), self.original)

    def test_native_url_is_not_an_http_target(self):
        with self.assertRaises(ValueError):
            target("diyweb://config", "https://example.test/")
