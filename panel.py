"""Trusted GTK3 address panel, created only for interactive use."""
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk
from config import target


class Panel:
    def __init__(self, browser):
        self.browser = browser
        self.win = Gtk.Window(title="DIYWEB  /  Навигация")
        self.win.set_default_size(660, -1)
        self.win.connect("delete-event", lambda w, e: w.hide_on_delete())
        self.win.connect("key-press-event", self.keys)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_border_width(18)
        self.win.add(box)
        self.caption = Gtk.Label(xalign=0)
        box.pack_start(self.caption, False, False, 0)
        row = Gtk.Box(spacing=8)
        box.pack_start(row, False, False, 0)
        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Адрес или запрос в SearXNG")
        self.entry.connect("activate", self.submit)
        row.pack_start(self.entry, True, True, 0)
        go = Gtk.Button(label="Открыть")
        go.get_style_context().add_class("suggested-action")
        go.connect("clicked", self.submit)
        row.pack_start(go, False, False, 0)
        controls = Gtk.Box(spacing=6)
        box.pack_start(controls, False, False, 0)
        web = browser.web
        for label, fn in [("Назад", web.go_back), ("Вперёд", web.go_forward),
                          ("Обновить", web.reload), ("SearXNG", browser.home),
                          ("Закрыть браузер", browser.quit)]:
            button = Gtk.Button(label=label)
            button.connect("clicked", self.navigate, fn)
            controls.pack_start(button, True, True, 0)
        self.note = Gtk.Label(xalign=0)
        self.note.set_line_wrap(True)
        box.pack_start(self.note, False, False, 0)

    def keys(self, win, event):
        if event.state & Gdk.ModifierType.CONTROL_MASK:
            if event.keyval in (Gdk.KEY_q, Gdk.KEY_w):
                self.browser.quit()
                return True
            if event.keyval == Gdk.KEY_l:
                self.entry.grab_focus()
                self.entry.select_region(0, -1)
                return True
        if event.keyval == Gdk.KEY_Escape:
            self.win.hide()
            return True
        return False

    def navigate(self, button, fn):
        self.win.hide()
        fn()

    def submit(self, *_):
        try:
            uri = target(self.entry.get_text(), self.browser.p.home)
        except ValueError as exc:
            self.note.set_text(str(exc))
            return
        self.win.hide()
        self.browser.web.load_uri(uri)

    def show(self, message, uri):
        stats = self.browser.gateway.resolver.stats
        name = self.browser.p.doh.hostname
        self.caption.set_text(f"DIYWEB     /     DoH  {name}     ·     запросов {stats['queries']}"
                              f"     ·     блокировок {stats['blocked']}")
        self.entry.set_text(uri or self.browser.web.get_uri() or "")
        self.note.set_text(message or "Enter открывает адрес     ·     ? принудительно ищет     ·     Esc закрывает панель")
        self.win.show_all()
        self.win.present()
        self.entry.grab_focus()
        self.entry.select_region(0, -1)
