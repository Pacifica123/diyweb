"""Native Studio and recovery integration test in a disposable profile."""
from pathlib import Path
import hashlib
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from browser import Browser, Gtk
from config import Profile, init
from network import Gateway
from prefs import read_profile
import studio


def exercise(folder, profile, gateway):
    browser = Browser(profile, gateway)
    browser.shell.win.show_all()
    browser.show_center()
    cc = browser.center
    src = studio.read(folder)
    policy = read_profile(folder)
    for name in (*studio.SECTIONS, "edit"):
        cc.select(name)
        assert not cc.note.get_style_context().has_class("error"), (name, cc.note.get_text())
    cc.select("layout")
    cc.fields["dns.ip"].set_text("9.9.9.9")
    cc.update_layout(top=[], gap=8)
    cc.preview_ui()
    assert browser.shell.entry is None and cc.previewing
    cc.hide()
    assert browser.shell.entry is not None and not cc.timer
    assert studio.read(folder) == src
    cc.show()
    cc.fields["dns.ip"].set_text("9.9.9.9")
    cc.update_layout(gap=8, sections=["behavior", "layout", "session", "net"])
    cc.docs["behavior.toml"] = studio.change(cc.docs["behavior.toml"], order="linear")
    cc.docs["theme.css"] += "\n.diy .active { background: #663322; }\n"
    cc.docs["keymap.toml"] += '\n"F8" = "center"\n'
    cc.apply()
    assert studio.read(folder) == cc.docs, cc.note.get_text()
    assert read_profile(folder) == policy
    assert browser.design.layout["gap"] == 8
    cc.select("session")
    cc.fields["browser.previews"].set_active(True)
    cc.fields["browser.zoom"].set_value(1.2)
    cc.editors["block.txt"].set_text("deny.test")
    cc.apply()
    assert Profile(folder).previews and profile.previews and profile.zoom == 1.2
    assert gateway.resolver.p.rules.denied("deny.test")
    assert profile.ip == "1.1.1.1" and Profile(folder).ip == "9.9.9.9"
    cc.hide()
    cc.show()
    assert cc.page_id == "behavior"
    applied = studio.read(folder)
    for path, broken in (("layout.toml", "invalid"), ("theme.css", ".diy { invalid: ; }"),
                         ("keymap.toml", '"F9"="missing"')):
        cc.docs[path] = broken
        cc.apply()
        assert cc.note.get_style_context().has_class("error")
        assert studio.read(folder) == applied
        cc.reload()
    cc.hide()
    print("PASS · preview / undo / apply, isolated UI and system saves")
    browser.shell.win.destroy()
    other = Browser(Profile(folder), gateway)
    assert other.design.layout["gap"] == 8 and other.design.behavior["order"] == "linear"
    assert other.design.keys["F8"] == "center" and "#663322" in other.design.css
    listeners = len(other.port.listeners)
    for _ in range(10):
        other.apply_design(other.design)
    assert len(other.port.listeners) == listeners
    print("PASS · reload profile and detach old components")
    mod = folder / "components/recent.py"
    shutil.copyfile(ROOT / "examples/recent.py", mod)
    digest = hashlib.sha256(mod.read_bytes()).hexdigest()
    (folder / "composition.toml").write_text(
        f'[modules]\n"components/recent.py" = "{digest}"\n[use]\nmanager = "recent"\n'
        'center = "standard"\n[widgets]\nbrand = "counter"\naddress = "commands"\n')
    custom = Browser(profile, gateway)
    assert type(custom.manager).__name__ == "Recent", custom.warning
    first = custom.manager.active
    custom.new_tab()
    custom.new_tab()
    custom.activate(first)
    custom.close_tab()
    assert custom.manager.active == 3
    assert custom.shell.entry.get_placeholder_text().startswith(":new")
    assert "previous.used" in custom.port.actions
    assert Browser(profile, gateway, safe=True).manager.__class__.__name__ == "Tabs"
    mod.write_text("raise RuntimeError('must never run')")
    assert "SHA-256" in Browser(profile, gateway).warning
    studio.reset(folder)
    (folder / "ui/theme.css").write_text(".diy { bad: ; }")
    assert Browser(profile, gateway).safe
    print("PASS · custom manager, command, widget, safe mode, corrupted theme and module")


with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    init(folder)
    profile = Profile(folder)
    with Gateway(profile) as gateway:
        exercise(folder, profile, gateway)
