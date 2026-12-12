"""Install into a temporary HOME. Use distinct GUI processes for saving and reading."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def verify(step):
    exe = Path.home() / ".local/bin/diyweb"
    sys.path.insert(0, str(exe.resolve().parent))
    from browser import Browser, GLib
    from network import Gateway
    from config import Profile, xdg
    import studio

    profile = Profile(xdg("CONFIG", ".config"))
    with Gateway(profile) as gateway:
        browser = Browser(profile, gateway)
        done = False

        def check():
            nonlocal done
            browser.show_center()
            cc = browser.center
            if step == "save":
                cc.update_layout(gap=11, top=[], bottom=[["nav", "address", "center"]])
                cc.docs["behavior.toml"] = studio.change(cc.docs["behavior.toml"], order="linear")
                cc.apply()
                assert "сохранён" in cc.note.get_text(), cc.note.get_text()
            else:
                layout = browser.design.layout
                assert layout["gap"] == 11 and not layout["top"]
                assert layout["bottom"] == [["nav", "address", "center"]]
                assert browser.design.behavior["order"] == "linear" and browser.shell.entry
                assert browser.ctx.get_sandbox_enabled()
            done = True
            browser.quit()

        GLib.timeout_add(200, check)
        GLib.timeout_add_seconds(8, browser.quit)
        browser.run()
        assert done


def main():
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home + "/cfg",
                   XDG_DATA_HOME=home + "/data", XDG_CACHE_HOME=home + "/cache")
        subprocess.run(["sh", ROOT / "install.sh", "--no-search", "--no-deps", "--no-launch"],
                       cwd=home, env=env, check=True)
        for step in ("save", "check"):
            subprocess.run([sys.executable, "-B", "-c",
                            "from relaunch import verify; verify('" + step + "')"],
                           cwd=ROOT / "tests", env=env, check=True, timeout=20)
        print("PASS · installed release, separate processes")


if __name__ == "__main__":
    main()
