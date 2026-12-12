"""GTK interaction test with an isolated HTTP origin and real events."""
from http.server import BaseHTTPRequestHandler

from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_pilot import serve
from browser import Browser, GLib, Gdk, Gtk
from config import Profile, init
from network import Gateway


class Site(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(f"""<title>{self.path}</title><body style="background:#ec3412">
                            <a href="/second">next</a>""".encode())


def wait(predicate, label):
    end = time.monotonic() + 6
    ctx = GLib.MainContext.default()
    while not predicate():
        if time.monotonic() > end:
            raise RuntimeError("timeout: " + label)
        ctx.iteration(False)
        time.sleep(.005)


def key(browser, val, shift=False, release=False):
    event = Gdk.Event.new(Gdk.EventType.KEY_RELEASE if release else Gdk.EventType.KEY_PRESS)
    event.keyval = val
    event.state = Gdk.ModifierType.CONTROL_MASK
    if shift:
        event.state |= Gdk.ModifierType.SHIFT_MASK
    event.window = browser.shell.win.get_window()
    browser.shell.win.emit("key-release-event" if release else "key-press-event", event)


def run(b):
    def page(path):
        wait(lambda: b.web.get_title() == path and not b.web.is_loading(), path)
    b.shell.win.show_all()
    first = b.web
    b.load(b.p.home)
    page("/")
    assert not b.previews.timer and not b.previews.cache
    b.p.previews = True
    b.load(b.p.home + "first")
    page("/first")
    wait(lambda: first in b.previews.cache, "snapshot")
    shot = b.previews.cache[first]
    print("Snapshot", shot.get_width(), shot.get_height(), shot.get_byte_length())
    assert shot.get_width() <= 224 and shot.get_height() <= 126
    assert shot.get_pixels()[-4:-1] == bytes([236,52,18])
    key(b, Gdk.KEY_l)
    assert b.shell.win.get_focus() == b.shell.entry
    key(b, Gdk.KEY_t)
    assert b.manager.active in b.starts
    b.load(b.p.home)
    page("/")
    second = b.web
    assert first != second and first.get_context() == second.get_context()
    assert first.can_go_back() and not second.can_go_back()
    key(b, Gdk.KEY_Tab)
    assert b.web == second and b.shell.popup.get_visible()
    key(b, Gdk.KEY_Escape)
    assert b.web == second and not b.shell.popup.get_visible()
    key(b, Gdk.KEY_Tab)
    key(b, Gdk.KEY_Control_L, release=True)
    assert b.web == first
    key(b, Gdk.KEY_w)
    assert b.web == second and len(b.views) == 1
    key(b, Gdk.KEY_T, True)
    page("/first")
    assert b.web.can_go_back()
    b.web.go_back()
    page("/")
    assert b.views[b.manager.ids[1]] == second
    print("PASS · tabs, history, Ctrl+L, MRU, Esc")
    b.show_center()
    cc = b.center
    keep = b.web
    loads = []
    keep.connect("load-changed", lambda *args: loads.append(args))
    for name in ("Vertical", "Compact", "Zen", "Classic"):
        src = (b.p.folder / "ui/presets" / (name + ".toml")).read_text()
        cc.set_doc("layout.toml", src)
        cc.preview_ui()
        assert cc.previewing and b.web == keep, cc.note.get_text()
        key(b, Gdk.KEY_l)
        assert b.shell.win.get_focus() == (b.shell.entry or b.shell.fallback)
        cc.apply()
        assert b.settings.applied["layout.toml"] == src
    cc.hide()
    b.stop()
    wait(lambda: b.web.get_mapped(), "still visible")
    assert not loads and b.web == keep and keep.can_go_forward()
    b.previews.clear()
    print("PASS · all layouts keep live WebView and history")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, serve(Site) as port:
        folder = Path(tmp)
        init(folder)
        cfg = folder / "config.toml"
        cfg.write_text(cfg.read_text().replace(":8888/", f":{port}/"))
        profile = Profile(folder)
        with Gateway(profile) as gateway:
            run(Browser(profile, gateway))
