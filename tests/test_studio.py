"""UI contracts, offline. No WebKit, display or plugin packages needed."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from config import DEFAULTS, init
from model import Port, Registry, Tabs
from prefs import read_profile
import studio


class ModelTest(unittest.TestCase):
    def test_mru_freezes_then_commits(self):
        mgr = Tabs()
        first, second, third = (mgr.add() for _ in range(3))
        mgr.focus(first)
        mgr.move(1, "mru")
        self.assertEqual((mgr.active, mgr.selected), (first, third))
        mgr.move(1, "mru")
        self.assertEqual(mgr.selected, second)
        mgr.cancel()
        self.assertEqual(mgr.recent, [first, third, second])
        mgr.move(-1, "linear")
        mgr.commit()
        self.assertEqual(mgr.active, third)
        mgr.move(1, "linear")
        mgr.commit()
        self.assertEqual(mgr.active, first)
        mgr.move(1, "mru")
        mgr.remove(third)
        self.assertIsNone(mgr.selected)
        self.assertNotEqual(third, mgr.add(True))
        self.assertEqual(mgr.active, first)

    def test_events(self):
        mgr = Tabs()
        port = Port({"add": mgr.add}, lambda: tuple(mgr.ids))
        events = []
        off = port.listen(events.append)
        uid = port.send("add")
        port.publish()
        off()
        port.publish()
        self.assertEqual(events, [(uid,)])


class StudioTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        init(self.folder)
        studio.ensure(self.folder)
        self.src = studio.read(self.folder)
        self.ui = self.folder / "ui"
        self.presets = self.ui / "presets"

    def test_presets_are_layouts(self):
        for name in studio.PRESETS:
            data = (self.presets / (name + ".toml")).read_text()
            studio.layout(data, studio.WIDGETS)
        studio.save_preset(self.folder, "Моя", self.src["layout.toml"], studio.WIDGETS)
        with self.assertRaises(FileExistsError):
            studio.save_preset(self.folder, "Моя", self.src["layout.toml"], studio.WIDGETS)
        for name in ("../config", "name/test"):
            with self.assertRaises(ValueError):
                studio.save_preset(self.folder, name, self.src["layout.toml"], studio.WIDGETS)

    def test_move(self):
        data = studio.layout(self.src["layout.toml"], studio.WIDGETS)
        moved = studio.relocate(data, "tabs", "left", 0)
        self.assertEqual(moved["left"], [["tabs"]])
        back = studio.relocate(moved, "tabs", "top", 0, "new")
        self.assertEqual(back["top"], data["top"])
        self.assertEqual(back["left"], [])

    def test_validation(self):
        for key, bad in [
            ("layout.toml", self.src["layout.toml"] + '\n[dns]\nip="8.8.8.8"'),
            ("layout.toml", self.src["layout.toml"].replace('"brand"', '"tabs"')),
            ("layout.toml", self.src["layout.toml"].replace('"brand"', '"unknown"')),
            ("behavior.toml", self.src["behavior.toml"].replace('"mru"', '"other"')),
            ("theme.css", '@import "file.css";'), ("theme.css", 'a{background:url(test)}'),
            ("keymap.toml", '"F1" = [1]')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                studio.parse({**self.src, key: bad}, studio.WIDGETS)

    def test_relaunch_conflict_and_reset(self):
        original = read_profile(self.folder)
        edited = {**self.src, "theme.css": "/* test */"}
        studio.store(self.folder, self.src, edited)
        studio.ensure(self.folder)
        self.assertEqual(studio.read(self.folder), edited)
        with self.assertRaises(ValueError):
            studio.store(self.folder, self.src, self.src)
        (self.folder / "composition.toml").write_text("broken")
        backup = studio.reset(self.folder)
        self.assertEqual(studio.read(backup), edited)
        self.assertEqual(studio.read(self.folder), studio.read(DEFAULTS))
        self.assertEqual(read_profile(self.folder), original)

    def test_rollback(self):
        edited = {name: "" for name in self.src}
        replace = os.replace
        def fail(src, dst):
            if src.name == "behavior.toml":
                raise OSError("disk")
            return replace(src, dst)
        with patch("studio.os.replace", side_effect=fail), self.assertRaises(OSError):
            studio.store(self.folder, self.src, edited)
        self.assertEqual(studio.read(self.folder), self.src)

    def test_module_opt_in(self):
        mod = self.folder / "scripts/example.py"
        mod.write_text("def register(reg): reg.actions['test'] = str")
        spec = self.folder / "composition.toml"
        reg = Registry()
        studio.composition(self.folder, reg)
        self.assertFalse(reg.actions)
        digest = hashlib.sha256(mod.read_bytes()).hexdigest()
        spec.write_text(spec.read_text().replace("[modules]", f'[modules]\n"scripts/example.py"="{digest}"'))
        studio.composition(self.folder, reg)
        self.assertIs(reg.actions["test"], str)
        mod.write_text("raise RuntimeError('not authorized')")
        with self.assertRaises(ValueError):
            studio.composition(self.folder, Registry())

    def test_symlink_cannot_write_policy(self):
        path = self.ui / "theme.css"
        path.unlink()
        path.symlink_to(self.folder / "config.toml")
        with self.assertRaises(ValueError):
            studio.store(self.folder, self.src, self.src)
