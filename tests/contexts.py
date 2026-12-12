"""One local origin, three separate processes. Includes WebKit termination and recovery."""
from http.server import BaseHTTPRequestHandler
from io import BytesIO
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_pilot import serve
from profiles import Catalog, instance


class Site(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(200)
        if self.path == "/sound":
            buf = BytesIO()
            with wave.open(buf, "wb") as stream:
                stream.setparams((1, 2, 8000, 0, "NONE", ""))
                stream.writeframes(bytes(8000))
            data = buf.getvalue()
            mime = "audio/wav"
        else:
            data = b'<title>local</title><audio preload="auto" src="/sound"></audio>'
            mime = "text/html"
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def child(uid, mode):
    from browser import Browser, GLib
    from diagnostics import Log, media_check
    from network import Gateway
    from tabs_gtk import wait
    p = Catalog().load(uid)
    p.log = Log(Path.home() / "logs")
    p.media = media_check(p.log)
    with instance(p), Gateway(p) as gateway:
        browser = Browser(p, gateway)
        browser.shell.win.show_all()
        browser.load(p.home)
        web = browser.web

        def evaluate(script):
            out = []
            def finish(view, result, *_):
                out.append(view.evaluate_javascript_finish(result).to_boolean())
            web.evaluate_javascript(script, -1, None, None, None, finish, None)
            wait(lambda: out, "JS")
            return out[0]

        wait(lambda: web.get_title() == "local" and not web.is_loading(), "page")
        assert p.media and web.get_settings().get_enable_media()
        wait(lambda: evaluate("document.querySelector('audio').readyState >= 1"), "WAV metadata")
        known = "localStorage.test==='owned' && document.cookie.includes('test=owned')"
        if mode == "save":
            assert evaluate("localStorage.test='owned';document.cookie='test=owned; Max-Age=600';" + known)
        elif mode == "other":
            assert evaluate("!localStorage.test && !document.cookie.includes('test=owned')")
            browser.new_tab(background=True)
            web.terminate_web_process()
            wait(lambda: browser.manager.active in browser.starts, "recovery")
            assert len(browser.views) == 2 and browser.shell.win.get_visible()
            assert browser.snapshot().tabs[0].uri == p.home
            browser.reload()
            wait(lambda: not browser.dead and web.get_title() == "local" and not web.is_loading(), "retry")
        else:
            assert evaluate(known)
        GLib.timeout_add(450, browser.quit)
        browser.loop.run()
        print("PASS", mode, "WAV, context", uid)


def main():
    with tempfile.TemporaryDirectory() as tmp, serve(Site) as port:
        os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/cfg", XDG_DATA_HOME=tmp + "/share",
                          XDG_CACHE_HOME=tmp + "/cache", XDG_STATE_HOME=tmp + "/state")
        catalog = Catalog()
        for uid in ("alpha", "beta"):
            cfg = catalog.create(uid, persistent=True) / "config.toml"
            cfg.write_text(cfg.read_text().replace(":8888/", f":{port}/"))
        for uid, mode in (("alpha", "save"), ("beta", "other"), ("alpha", "restore")):
            subprocess.run([sys.executable, "-B", __file__, uid, mode], check=True, timeout=30)
        events = (Path(tmp) / "logs/diyweb.jsonl").read_text()
        assert "web_killed" in events and "page_retry" in events and "owned" not in events


if __name__ == "__main__":
    if len(sys.argv) == 1:
        main()
    else:
        child(*sys.argv[1:])
