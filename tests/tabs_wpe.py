"""Headless WPE interaction test with an isolated HTTP origin and real events."""
from http.server import BaseHTTPRequestHandler
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["WPE_PLATFORM"] = "headless"
from test_pilot import serve
from browser import Browser, GLib, P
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


def key(b, val, shift=False):
    mods = P.Modifiers.KEYBOARD_CONTROL
    if shift:
        mods |= P.Modifiers.KEYBOARD_SHIFT
    b.view.event(P.Event.keyboard_new(P.EventType.KEYBOARD_KEY_DOWN, b.view,
                 P.InputSource.KEYBOARD, 1, mods, 0, val))


def run(b):
    def page(path):
        wait(lambda: b.web.get_title() == path and not b.web.is_loading(), path)
    first = b.web
    first.load_uri(b.p.home)
    page("/")
    assert not b.previews.timer and not b.previews.cache
    b.p.previews = True
    first.load_uri(b.p.home + "first")
    page("/first")
    wait(lambda: first in b.previews.cache, "snapshot")
    shot = b.previews.cache[first]
    print("Snapshot", shot.get_width(), shot.get_height(), shot.get_byte_length())
    assert shot.get_width() <= 224 and shot.get_height() <= 126
    assert shot.get_pixels()[-4:-1] == bytes([236,52,18])
    key(b, ord("t"))
    page("/")
    second = b.web
    assert first != second and first.get_network_session() == second.get_network_session()
    assert first.get_wpe_view().get_toplevel() is None
    assert b.view.get_toplevel() == b.top and b.top.get_n_views() == 1
    assert first.can_go_back() and not second.can_go_back()
    key(b, P.KEY_Tab)
    assert b.web == first
    key(b, ord("w"))
    assert b.web == second and len(b.tabs) == 1
    key(b, ord("T"), True)
    page("/first")
    assert b.web.can_go_back()
    b.web.go_back()
    page("/")
    assert b.tabs[1] == second
    print("Session, toplevel, Ctrl+T / Tab / W / Shift+T, back OK")
    active = b.web
    for kind in (P.EventType.POINTER_ENTER, P.EventType.POINTER_MOVE):
        b.view.event(P.Event.pointer_move_new(kind, b.view, P.InputSource.MOUSE,
                     1, P.Modifiers(0), 16, 16, 0, 0))
    wait(lambda: b.hover == b.p.home + "second", "link hit test")
    for kind in (P.EventType.POINTER_DOWN, P.EventType.POINTER_UP):
        b.view.event(P.Event.pointer_button_new(kind, b.view, P.InputSource.MOUSE,
                     2, P.Modifiers(0), 2, 16, 16, int(kind == P.EventType.POINTER_DOWN)))
    assert b.web == active and len(b.tabs) == 3
    key(b, P.KEY_ISO_Left_Tab, True)
    page("/second")
    key(b, ord("2"))
    assert b.web == second
    # A page cannot open the trusted native settings dialog.
    second.evaluate_javascript("location.href='diyweb://config'", -1, None, None, None, None, None)
    until = time.monotonic() + .25
    wait(lambda: time.monotonic() > until, "internal navigation")
    assert b.center is None and second.get_uri() == b.p.home
    b.previews.clear()
    assert not b.previews.cache
    b.quit()
    print("Middle click, reverse cycle, Ctrl+2, cache clear OK")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, serve(Site) as port:
        folder = Path(tmp)
        init(folder)
        cfg = folder / "config.toml"
        cfg.write_text(cfg.read_text().replace(":8888/", f":{port}/"))
        profile = Profile(folder)
        with Gateway(profile) as gateway:
            run(Browser(profile, gateway, headless=True))
