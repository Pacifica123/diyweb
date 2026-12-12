"""Exercise the actual installer in a disposable HOME with fake host services."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import install


class InstallerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.home = base / "дом с пробелом"
        self.src = base / "source tree"
        self.bin = self.home / ".local/bin"
        self.mock = base / "mock"
        self.data = self.home / "xdg data"
        self.root = self.data / "diyweb-app"
        self.cfg = self.home / "profile/diyweb"
        self.menu = self.data / "applications/diyweb.desktop"
        self.log = base / "host.log"
        self.home.mkdir()
        self.mock.mkdir()
        for name in (*install.APP_FILES, "tools/install.py", "install.sh"):
            dest = self.src / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(install.SRC / name, dest)  # Simulate a ZIP without +x.
        self.env = dict(os.environ, HOME=str(self.home), XDG_DATA_HOME=str(self.data),
                        XDG_CONFIG_HOME=str(self.cfg.parent), HOST_LOG=str(self.log),
                        PATH=f"{self.mock}:/usr/bin:/bin", WAYLAND_DISPLAY="unit-test",
                        DOCKER_CONTEXT="", DOCKER_HOST="")
        self.stub("sudo", 'echo "sudo $*" >>"$HOST_LOG"; exit 91')
        self.stub("docker", '''echo "docker $*" >>"$HOST_LOG"
case "$1" in
    info) exit 0 ;;
    container) exit 1 ;;
    run) exit 0 ;;
    *) exit 92 ;;
esac''')
        self.stub("curl", """echo '<input name="q">'""")
        self.stub("pacman", 'echo "pacman $*" >>"$HOST_LOG"; exit 0')
        # All Python imports are real except for the GUI-dependent entry point.
        (self.src / "diyweb").write_text("""#!/usr/bin/python3 -B
import os, sys
from config import Profile, init, xdg
folder = xdg("CONFIG", ".config")
init(folder)
p = Profile(folder)
print("DOCTOR" if "--doctor" in sys.argv else "LAUNCH")
sys.exit(int(os.environ.get("APP_FAIL", 0)))
""")

    def stub(self, name, content):
        path = self.mock / name
        path.write_text("#!/bin/sh\n" + content + "\n")
        path.chmod(0o755)

    def invoke(self, *args, fail=False):
        result = subprocess.run(["sh", self.src / "install.sh", *args], cwd=self.home,
                                env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode == 0, not fail, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_update_and_repeat(self):
        opts = ("--no-deps", "--no-launch", "--no-search")
        self.assertNotIn("LAUNCH", self.invoke(*opts))
        current = self.root / "current"
        first = current.resolve(strict=True)
        for name in ("diyweb", "diyweb-search"):
            self.assertTrue(os.access(self.bin / name, os.X_OK))
        self.assertIn(str(self.bin / "diyweb"), self.menu.read_text())
        profile = self.cfg / "block.txt"
        profile.write_text("custom.test\n")
        self.invoke(*opts)
        self.assertEqual(first, current.resolve())
        for i in range(2):
            (self.src / "panel.py").write_text(f"REV = {i}\n")
            self.invoke(*opts)
            self.assertEqual((current / "panel.py").read_text(), f"REV = {i}\n")
        self.assertNotEqual(first, current.resolve())
        self.assertEqual(len(list(self.root.glob("rev-*"))), 2)
        self.assertEqual(profile.read_text(), "custom.test\n")
        self.assertFalse(self.log.exists())
        shutil.rmtree(self.src)
        self.assertTrue((self.bin / "diyweb").is_file())
        self.assertTrue((current / "defaults/config.toml").is_file())

    def test_failed_upgrade_keeps_live_release(self):
        self.invoke("--no-deps", "--no-search", "--no-launch")
        exe = self.bin / "diyweb"
        before = exe.resolve()
        (self.src / "panel.py").write_text("REV = 3\n")
        self.env["APP_FAIL"] = "6"
        self.invoke("--no-deps", "--no-search", fail=True)
        self.assertEqual(exe.resolve(), before)
        self.assertTrue(before.exists())
        self.assertEqual(len(list(self.root.glob("rev-*"))), 1)

    def test_foreign_launcher_protected(self):
        self.bin.mkdir(parents=True)
        exe = self.bin / "diyweb"
        exe.write_text("mine")
        self.invoke("--no-deps", "--no-search", fail=True)
        self.assertEqual(exe.read_text(), "mine")
        self.assertFalse(self.menu.exists())

    def test_custom_search_no_docker(self):
        self.cfg.mkdir(parents=True)
        cfg = (self.src / "defaults/config.toml").read_text()
        (self.cfg / "config.toml").write_text(cfg.replace(install.LOCAL, "https://search.test"))
        self.assertIn("LAUNCH", self.invoke())
        log = self.log.read_text()
        self.assertIn("pacman -Q", log)
        self.assertNotIn("sudo ", log)
        self.assertNotIn("docker ", log)

    def test_local_service_already_ready(self):
        self.invoke("--no-deps", "--no-launch", "--no-search")
        with patch.object(install, "xdg", return_value=self.cfg.parent), patch.object(
                install, "ready", return_value=True), patch.object(install, "run") as call:
            install.search(self.root / "current", True)
            call.assert_not_called()

    def test_local_container_path(self):
        self.invoke("--no-deps", "--no-launch", "--no-search")
        with patch.object(install, "xdg", return_value=self.cfg.parent), patch.object(
                install, "ready", return_value=False), patch.dict(os.environ, self.env):
            install.search(self.root / "current", False)
        log = self.log.read_text()
        self.assertIn("docker run -d --name diyweb-searxng", log)
        self.assertIn("-p 127.0.0.1:8888:8080", log)
        self.assertNotIn("sudo ", log)

    def test_foreign_container_protected(self):
        self.stub("docker", 'echo "docker $*" >>"$HOST_LOG"; exit 0')
        self.invoke("--no-deps", "--no-launch", "--no-search")
        result = subprocess.run([self.bin / "diyweb-search", "up"], env=self.env,
                                text=True, capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("чужим", result.stderr)
        self.assertNotIn("docker start", self.log.read_text())

    def test_missing_packages_request_only_missing(self):
        self.stub("pacman", 'test "$2" != webkit2gtk-4.1')
        self.invoke("--no-search", fail=True)
        self.assertEqual(self.log.read_text().strip(), "sudo pacman -S --needed webkit2gtk-4.1")
        self.assertFalse(self.menu.exists())

    def test_missing_media_packages(self):
        self.stub("pacman", 'case "$2" in gst-plugins-good|gst-libav) exit 1 ;; esac')
        self.invoke("--no-search", fail=True)
        self.assertEqual(self.log.read_text().strip(), "sudo pacman -S --needed gst-plugins-good gst-libav")
