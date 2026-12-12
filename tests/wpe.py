"""Real WPE NetworkSession, page, blocked third party and key event."""
import os
import sys
import tempfile
from pathlib import Path
from http.server import BaseHTTPRequestHandler
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["WPE_PLATFORM"] = "headless"
from test_pilot import serve
from browser import Browser, GLib, P, version
from config import Profile, init
from network import Gateway


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"""<title>start</title><img src="http://pixel.doubleclick.net/test"
        onerror="document.title='denied'" onload="document.title='leak'">""")

    def log_message(self, *_):
        pass


with tempfile.TemporaryDirectory() as tmp, serve(Page) as port:
    folder = Path(tmp)
    init(folder)
    f = folder / "config.toml"
    f.write_text(f.read_text().replace(":8888/", f":{port}/"))
    p = Profile(folder)
    with Gateway(p) as g, patch.object(g.resolver, "query", side_effect=OSError) as dns_call:
        b = Browser(p, g, headless=True)
        b.web.connect("notify::title", lambda w, _: b.quit() if w.get_title() in ("denied", "leak") else None)
        GLib.timeout_add_seconds(12, b.quit)
        code = b.run(p.home)
        stats = g.resolver.stats
        print("WPE", version(), "title", b.web.get_title(), dict(stats))
        if (code or b.web.get_title() != "denied" or stats["blocked"] < 1
                or stats["connected"] < 1 or dns_call.called or b.web.get_settings().get_enable_webrtc()):
            raise SystemExit("FAIL: WPE → SOCKS5 → policy")
        event = P.Event.keyboard_new(P.EventType.KEYBOARD_KEY_DOWN, b.view, P.InputSource.KEYBOARD,
                                     0, P.Modifiers.KEYBOARD_CONTROL, 0, ord("+"))
        b.view.event(event)
        if abs(b.web.get_zoom_level() - 1.1) > 0.001:
            raise SystemExit("FAIL: Ctrl++")
        print("PASS: WPE → SOCKS5 → policy, Ctrl++")
