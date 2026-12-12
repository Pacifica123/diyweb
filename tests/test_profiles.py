"""Profiles, workspaces, logging and input. These tests run before GUI packages install."""
import json
import os
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from config import DEFAULTS, init
from diagnostics import Log, directory, media_check
from model import State, Tab
from profiles import Catalog, instance, running
from shortcuts import resolve
import studio
import workspaces


class Isolated(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(os.environ, HOME=tmp.name, XDG_CONFIG_HOME=tmp.name + "/cfg",
                         XDG_DATA_HOME=tmp.name + "/data", XDG_CACHE_HOME=tmp.name + "/cache",
                         XDG_STATE_HOME=tmp.name + "/state")
        env.start()
        self.addCleanup(env.stop)


class Builds(Isolated):
    def test_existing_profile_kept_once(self):
        root = self.home / "cfg/diyweb"
        init(root)
        studio.ensure(root)
        (root / "block.txt").write_text("private.test")
        (root / "ui/theme.css").write_text("/* own */")
        (root / "scripts/example.py").write_text("raise RuntimeError")
        old_data = self.home / "data/diyweb/gtk"
        old_data.mkdir(parents=True)
        catalog = Catalog()
        personal = catalog.load(catalog.default())
        self.assertEqual(personal.data_dir, old_data)
        self.assertEqual((personal.folder / "ui/theme.css").read_text(), "/* own */")
        self.assertTrue(personal.rules.denied("private.test"))
        self.assertTrue((personal.folder / "scripts/example.py").exists())
        (personal.folder / "block.txt").write_text("")
        self.assertFalse(Catalog().load("personal").rules.denied("private.test"))
        self.assertEqual((root / "block.txt").read_text(), "private.test")

    def test_only_ui_inherited(self):
        catalog = Catalog()
        parent = catalog.create("base", "База", persistent=True)
        (parent / "ui/theme.css").write_text("/* custom */")
        (parent / "block.txt").write_text("private.test")
        (parent / "composition.toml").write_text("invalid")
        child = catalog.create("work", parent="base")
        leaf = catalog.create("dev", parent="work")
        self.assertTrue(catalog.load("dev").ephemeral)
        self.assertFalse(catalog.load("work").rules.denied("private.test"))
        self.assertEqual((child / "composition.toml").read_bytes(), (DEFAULTS / "composition.toml").read_bytes())
        self.assertEqual(studio.read(leaf)["theme.css"], "/* custom */")
        (child / "ui/behavior.toml").write_text('order = "linear"\n')
        (parent / "ui/behavior.toml").write_text('carousel = false\n')
        cfg = tomllib.loads(studio.read(leaf)["behavior.toml"])
        self.assertEqual(cfg, dict(order="linear", carousel=False, new_tab="start"))
        (leaf / "ui/theme.css").write_text("/* leaf */")
        self.assertNotEqual(studio.read(leaf)["theme.css"], studio.read(parent)["theme.css"])

    def test_cycle_and_missing_parent(self):
        catalog = Catalog()
        parent = catalog.create("base")
        child = catalog.create("work", parent="base")
        (parent / "profile.toml").write_text('parent="work"')
        with self.assertRaisesRegex(ValueError, "Цикл"):
            studio.read(child)
        with self.assertRaises((ValueError, FileNotFoundError)):
            catalog.create("test", parent="none")
        self.assertNotIn("test", list(catalog.ids()))

        backup = studio.reset(child)
        self.assertIn("base", (backup / "profile.toml").read_text())
        self.assertEqual(studio.read(child), studio.read(DEFAULTS))

    def test_transfer(self):
        catalog = Catalog()
        folder = catalog.create("src", preset="Zen", persistent=True)
        (folder / "ui/theme.css").write_text("/* custom */")
        dest = self.home / "portable"
        catalog.export_ui("src", dest)
        self.assertEqual({p.name for p in dest.iterdir()}, set(studio.FILES))
        with self.assertRaises(FileExistsError):
            catalog.export_ui("src", dest)
        (dest / "composition.toml").write_text("invalid")
        (dest / "config.toml").write_text("invalid")
        imported = catalog.import_ui("study", dest)
        self.assertTrue(catalog.load("study").ephemeral)
        self.assertEqual(studio.read(imported), studio.read(folder))
        self.assertEqual((imported / "composition.toml").read_bytes(),
                         (DEFAULTS / "composition.toml").read_bytes())
        (dest / "theme.css").write_text('@import "x";')
        with self.assertRaises(ValueError):
            catalog.import_ui("unsafe", dest)
        self.assertNotIn("unsafe", list(catalog.ids()))

    def test_ids(self):
        catalog = Catalog()
        for uid in ("factory", "personal", "a/b", "..", "", "/tmp", "a b", "a" * 49):
            with self.subTest(uid=uid), self.assertRaises(ValueError):
                catalog.create(uid)
        self.assertEqual(list(catalog.ids()), ["personal"])

    def test_stale_parent_and_sparse_rollback(self):
        catalog = Catalog()
        parent = catalog.create("base")
        child = catalog.create("work", parent="base")
        original = studio.read(child)
        (parent / "ui/theme.css").write_text("new")
        with self.assertRaisesRegex(ValueError, "извне"):
            studio.store(child, original, original)
        original = studio.read(child)
        docs = {**original, "keymap.toml": "", "theme.css": "replace"}
        replace = os.replace
        def fail(src, dest):
            if src.name == "theme.css":
                raise OSError("disk")
            return replace(src, dest)
        with patch("studio.os.replace", side_effect=fail), self.assertRaises(OSError):
            studio.store(child, original, docs)
        self.assertEqual(studio.read(child), original)
        self.assertFalse((child / "ui/keymap.toml").exists())

    def test_data_and_instances(self):
        catalog = Catalog()
        for uid in ("work", "study"):
            catalog.create(uid, persistent=True)
        work, study = catalog.load("work"), catalog.load("study")
        self.assertNotEqual(work.data_dir, study.data_dir)
        self.assertNotEqual(work.cache_dir, study.cache_dir)
        with instance(work), instance(study):
            self.assertEqual(running("work"), 1)
            with self.assertRaises(RuntimeError), instance(work):
                self.fail("duplicate lock")
        self.assertEqual(running("work"), 0)
        temp = catalog.load("personal")
        with instance(temp), instance(temp):
            self.assertEqual(running("personal"), 2)
            self.assertFalse(temp.data_dir.exists())

    def test_explicit_workspaces(self):
        state = State((Tab(1, "secret", "about:blank"), Tab(2, "private", "https://example.org/")),
                      2, None, (), False, False)
        self.assertEqual(workspaces.save("work", "reading", state), 1)
        self.assertEqual(workspaces.load("work", "reading"), (["https://example.org/"], 0))
        with self.assertRaises(ValueError):
            workspaces.load("other", "reading")
        path = workspaces.folder("work") / "reading.toml"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("private", path.read_text())
        path.write_text('active=0\nurls=["file:///etc/hosts"]')
        with self.assertRaises(ValueError):
            workspaces.load("work", "reading")


class Diagnostics(Isolated):
    def test_document_folder(self):
        with patch("diagnostics.subprocess.check_output", return_value=str(self.home / "Документы") + "\n"):
            self.assertEqual(directory(), self.home / "Документы/diywebLogs")
        with self.assertRaises(ValueError):
            directory("relative")
        self.assertEqual(directory("~/logs"), self.home / "logs")

    def test_private_events_and_cap(self):
        root = self.home / "logs"
        log = Log(root)
        log.emit("https://secret.test/")
        log.emit("start")
        path = root / "diyweb.jsonl"
        self.assertEqual(root.stat().st_mode & 0o777, 0o700)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        row = json.loads(path.read_text())
        self.assertEqual(set(row), {"time", "run", "event"})
        self.assertEqual(row["event"], "start")
        with patch("diagnostics.LIMIT", 125):
            for _ in range(10):
                log.emit("exit")
        self.assertEqual(len(list(root.iterdir())), 3)
        self.assertTrue(all(path.stat().st_size <= 125 for path in root.iterdir()))

    def test_fail_closed_links(self):
        root = self.home / "logs"
        root.mkdir(mode=0o700)
        target = self.home / "other"
        target.write_text("unchanged")
        target.chmod(0o600)
        path = root / "diyweb.jsonl"
        path.symlink_to(target)
        log = Log(root)
        log.emit("start")
        self.assertTrue(log.warned)
        path.unlink()
        os.link(target, path)
        log.emit("exit")
        self.assertEqual(target.read_text(), "unchanged")
        alias = self.home / "alias"
        alias.symlink_to(root)
        other = Log(alias)
        other.emit("start")
        self.assertTrue(other.warned)

    def test_missing_sink(self):
        with patch("diagnostics.available", return_value=False):
            self.assertFalse(media_check(Log()))
        with patch("diagnostics.available", return_value=True):
            self.assertTrue(media_check(Log()))


class Keys(unittest.TestCase):
    def test_ctrl_across_layouts(self):
        bindings = {(ord("l"), 4): "address", (ord(","), 4): "center", (ord("t"), 5): "reopen"}
        for label in ("l", "д", "λ", "ج"):
            self.assertEqual(resolve(bindings, ord(label), 4, 46, True, False), "address")
        self.assertEqual(resolve(bindings, ord("б"), 4, 59, True, False), "center")
        self.assertEqual(resolve(bindings, ord("Е"), 5, 28, True, True), "reopen")
        self.assertIsNone(resolve(bindings, ord("д"), 0, 46, False, False))
