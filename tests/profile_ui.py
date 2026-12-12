"""Native profile manager, inherited documents, physical shortcuts and missing media."""
import os
from pathlib import Path
import sys
import tempfile
import tomllib
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from browser import Browser, Gdk, Gtk
from profiles import Catalog, instance
from network import Gateway
from tabs_gtk import wait
import studio


def key(browser, code, label, shift=False):
    event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    event.keyval = Gdk.unicode_to_keyval(ord(label))
    event.state = Gdk.ModifierType.CONTROL_MASK
    if shift:
        event.state |= Gdk.ModifierType.SHIFT_MASK
    event.hardware_keycode = code
    event.group = 0  # Russian as first or only keyboard group.
    event.window = browser.shell.win.get_window()
    assert browser.shell.win.emit("key-press-event", event)


with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/cfg", XDG_DATA_HOME=tmp + "/share",
                      XDG_CACHE_HOME=tmp + "/cache", XDG_STATE_HOME=tmp + "/state")
    catalog = Catalog()
    parent = catalog.create("base", "База")
    child = catalog.create("dev", "Разработка", "base")
    p = catalog.load("dev")
    p.media = False
    with instance(p), Gateway(p) as gateway:
        browser = Browser(p, gateway)
        assert not browser.safe and not browser.web.get_settings().get_enable_media()
        browser.shell.win.show_all()
        key(browser, 46, "д")
        assert browser.shell.win.get_focus() == browser.shell.entry
        key(browser, 28, "е")
        assert len(browser.views) == 2
        key(browser, 25, "ц")
        key(browser, 28, "Е", True)
        assert len(browser.views) == 2
        key(browser, 59, "б")
        cc = browser.center
        assert cc.win.get_visible()
        cc.update_layout(gap=14)
        cc.apply()
        assert browser.design.layout["gap"] == 14, cc.note.get_text()
        assert tomllib.loads((child / "ui/layout.toml").read_text()) == dict(gap=14)
        cc.update_layout(gap=11)
        cc.apply()
        assert browser.design.layout["gap"] == 11, cc.note.get_text()
        cc.hide()
        path = parent / "ui/layout.toml"
        path.write_text(studio.change(path.read_text(), pad=17))
        assert tomllib.loads(studio.read(child)["layout.toml"])["pad"] == 17
        browser.port.send("profiles")
        manager = browser.profiles
        assert manager.win.get_visible() and len(manager.cards.get_children()) == 3
        manager.set_default("base")
        assert Catalog().default() == "base"
        manager.hide()
        print("PASS · GTK shortcuts in group zero, manager, sparse inheritance and media off")
