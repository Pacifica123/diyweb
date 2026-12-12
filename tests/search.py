"""Optional SearXNG integration. Uses its built-in 'random uuid' answerer."""
import os
from pathlib import Path
import re
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["WPE_PLATFORM"] = "headless"
from browser import Browser, GLib, WK
from config import Profile, xdg, target
from network import Gateway

p = Profile(xdg("CONFIG", ".config"))
if p.home_host not in ("127.0.0.1", "::1"):
    raise SystemExit("Для этого теста нужен локальный SearXNG")
passed = False


def check(web, result, *_):
    global passed
    text = web.evaluate_javascript_finish(result).to_string()
    passed = bool(re.search(r"\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b", text, re.I))
    browser.quit()


def loaded(web, event):
    if event == WK.LoadEvent.FINISHED:
        web.evaluate_javascript("document.body.innerText", -1, None, None, None, check, None)


with Gateway(p) as g:
    browser = Browser(p, g, headless=True)
    browser.web.connect("load-changed", loaded)
    GLib.timeout_add_seconds(25, browser.quit)
    code = browser.run(target("random uuid", p.home))
    print("SearXNG / random uuid:", "PASS" if passed else "FAIL", dict(g.resolver.stats))
    sys.exit(code or int(not passed))
