"""Real GTK + headless WPE. Run in a graphical session with an isolated profile."""
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["WPE_PLATFORM"] = "headless"
from tabs_wpe import wait, key
from browser import Browser, P
from config import Profile, init
from network import Gateway
from ui import Gtk

if not Gtk.init_check()[0]:
    raise SystemExit("GTK display required")

with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    init(folder)
    p = Profile(folder)
    with Gateway(p) as g:
        b = Browser(p, g, headless=True)
        b.headless = False  # Native dialogs on the test display; page rendering remains headless.
        b.show_panel()
        b.panel.entry.set_text("diyweb://config")
        b.panel.submit()
        cc = b.center
        assert cc.win.get_visible() and cc.apply_btn.get_sensitive()
        cc.fields["browser.previews"].set_active(True)
        cc.fields["browser.zoom"].set_value(1.2)
        cc.editors["block.txt"].set_text("deny.test")
        cc.fields["dns.ip"].set_text("invalid")
        cc.apply_btn.clicked()
        assert not Profile(folder).previews and not p.previews
        cc.fields["dns.ip"].set_text("9.9.9.9")
        cc.apply_btn.clicked()
        assert Profile(folder).previews and p.previews and p.zoom == 1.2
        assert g.resolver.p.rules.denied("deny.test")
        assert p.ip == "1.1.1.1" and Profile(folder).ip == "9.9.9.9"
        cc.hide()
        assert not cc.timer
        for i in range(3):
            if i:
                b.new_tab(load=False)
            b.web.load_html(f"<title>page{i}</title>", None)
            wait(lambda: b.web.get_title() == f"page{i}", "page")
            wait(lambda: b.web in b.previews.cache, "capture")
        before = b.web
        key(b, P.KEY_Tab)
        assert b.carousel.selected == b.tabs[0] and b.web == before
        key(b, P.KEY_Escape)
        assert not b.carousel.win.get_visible() and b.web == before
        key(b, P.KEY_Tab)
        key(b, P.KEY_Tab)
        b.view.event(P.Event.keyboard_new(P.EventType.KEYBOARD_KEY_UP, b.view,
                     P.InputSource.KEYBOARD, 1, P.Modifiers(0), 0, P.KEY_Control_L))
        assert b.web == b.tabs[1] and not b.carousel.win.get_visible()
        b.show_center()
        cc.fields["browser.previews"].set_active(False)
        cc.apply_btn.clicked()
        assert not b.previews.cache and not b.p.previews
        cc.hide()
        b.quit()
        print("PASS: native config, rules, delayed DNS, previews, cancel, Ctrl-up, cache purge")
