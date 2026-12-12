"""CLI regression tests with an isolated XDG profile."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


APP_DIR = Path(__file__).resolve().parents[1]
APP_BIN = APP_DIR / "diyweb"


class BootTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg_dir = Path(tmp.name) / "diyweb/profiles/personal"
        self.env = dict(os.environ, XDG_CONFIG_HOME=tmp.name)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(APP_BIN), *args],
            cwd=self.env["XDG_CONFIG_HOME"], env=self.env, check=True,
            text=True, capture_output=True, timeout=10,
        ).stdout.strip()

    def test_init_preserves_profile(self):
        self.assertEqual(self.cli("--init"), str(self.cfg_dir))
        for name in ("config.toml", "block.txt", "allow.txt"):
            self.assertEqual((self.cfg_dir / name).read_bytes(),
                             (APP_DIR / "defaults" / name).read_bytes())
        cfg_path = self.cfg_dir / "config.toml"
        custom_cfg = cfg_path.read_bytes() + b"\n# local changes\n"
        cfg_path.write_bytes(custom_cfg)
        (self.cfg_dir / "allow.txt").unlink()
        self.cli("--init")
        self.assertEqual(cfg_path.read_bytes(), custom_cfg)
        self.assertTrue((self.cfg_dir / "allow.txt").is_file())

    def test_cli_reads_local_rules(self):
        self.cli("--init")
        (self.cfg_dir / "block.txt").write_text("ads.test\n", encoding="utf-8")
        self.assertEqual(self.cli("--check", "img.ads.test"), "BLOCK")
        (self.cfg_dir / "allow.txt").write_text("img.ads.test\n", encoding="utf-8")
        self.assertEqual(self.cli("--check", "img.ads.test"), "ALLOW")
        self.assertEqual(self.cli("--check", "ads.test"), "BLOCK")

    def test_reset_does_not_import_custom_code_or_read_network(self):
        self.cli("--init")
        config = self.cfg_dir / "config.toml"
        config.write_text("invalid policy")
        (self.cfg_dir / "composition.toml").write_text("invalid components")
        (self.cfg_dir / "ui/layout.toml").write_text("invalid UI")
        self.cli("--reset-ui")
        self.assertEqual(config.read_text(), "invalid policy")
        self.assertEqual((self.cfg_dir / "ui/layout.toml").read_bytes(),
                         (APP_DIR / "defaults/ui/layout.toml").read_bytes())
        backup = next(self.cfg_dir.glob("ui-backup-*"))
        self.assertEqual((backup / "composition.toml").read_text(), "invalid components")
