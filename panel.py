"""Navigation and optional keyboard carousel in trusted native windows."""
from browser import host, label
from ui import Gtk, Gdk, GLib, add, box, button, clear, style, text, window


class Panel:
    def __init__(self, browser):
        self.b = browser
        self.win = window("DIYWEB   /   Адрес и вкладки", 730)
        self.win.set_default_size(730, 360)
        self.win.connect("delete-event", lambda w, e: w.hide_on_delete())
        self.win.connect("key-press-event", self.keys)
        root = box(True, 12, 18)
        self.win.add(root)
        row = add(root, box())
        self.caption = add(row, text("", "mark"), True)
        add(row, button("Control Center", lambda: self.go(browser.show_center)))
        row = add(root, box())
        self.entry = add(row, Gtk.Entry(), True)
        self.entry.set_placeholder_text("Адрес, запрос или diyweb://config")
        self.entry.connect("activate", self.submit)
        add(row, button("Открыть", self.submit, True))
        row = add(root, box())
        for title, fn in [("Назад", lambda: self.b.web.go_back()),
                          ("Вперёд", lambda: self.b.web.go_forward()),
                          ("Обновить", lambda: self.b.web.reload()),
                          ("SearXNG", self.b.home), ("+ Вкладка", self.b.new_tab)]:
            add(row, button(title, lambda f=fn: self.go(f)), True)
        scroll = add(root, Gtk.ScrolledWindow(), True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.items = box(True, 6)
        scroll.add(self.items)
        self.note = add(root, text("", "muted"))
        self.win.connect("hide", lambda *_: clear(self.items))

    def refresh(self):
        clear(self.items)
        self.caption.set_text(f"DIYWEB    /    ВКЛАДКИ   {len(self.b.tabs)}")
        for idx, web in enumerate(self.b.tabs, 1):
            row = add(self.items, box())
            choice = add(row, Gtk.Button(), True)
            if web == self.b.web:
                style(choice, "picked")
            content = box()
            choice.add(content)
            add(content, text(f"{idx:02d}", "mark"))
            add(content, text(label(web), clip=True), True)
            add(content, text(host(web), "muted", True))
            choice.connect("clicked", lambda _, w=web: self.go(lambda: self.b.activate(w)))
            close = add(row, button("×", lambda w=web: self.close(w)))
            close.set_tooltip_text("Закрыть вкладку")
        self.items.show_all()

    def close(self, web):
        self.b.close_tab(web)
        self.entry.set_text(self.b.web.get_uri() or "")

    def keys(self, win, event):
        key = event.keyval
        if key == Gdk.KEY_Escape:
            self.win.hide()
            return True
        if event.state & Gdk.ModifierType.CONTROL_MASK:
            shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
            if key == Gdk.KEY_l:
                self.entry.select_region(0, -1)
                self.entry.grab_focus()
                return True
            fn = {Gdk.KEY_q: self.b.quit, Gdk.KEY_w: self.b.close_tab,
                  Gdk.KEY_t: self.b.new_tab, Gdk.KEY_T: self.b.reopen,
                  Gdk.KEY_comma: self.b.show_center,
                  Gdk.KEY_Tab: lambda: self.b.cycle(-1 if shift else 1),
                  Gdk.KEY_ISO_Left_Tab: lambda: self.b.cycle(-1)}.get(key)
            if fn:
                self.go(fn)
                return True
        return False

    def go(self, fn):
        self.win.hide()
        fn()

    def submit(self, *_):
        try:
            self.b.navigate(self.entry.get_text())
        except ValueError as exc:
            self.note.set_text(str(exc))
            return
        self.win.hide()

    def show(self, message="", uri=None):
        self.refresh()
        self.entry.set_text(uri or self.b.web.get_uri() or "")
        self.note.set_text(message or "Ctrl+T   новая вкладка     ·     Ctrl+Shift+T   восстановить     ·     Ctrl+,   настройки")
        self.win.show_all()
        self.win.present()
        self.entry.grab_focus()
        self.entry.select_region(0, -1)


class Carousel:
    def __init__(self, browser):
        self.b = browser
        self.selected = None
        self.timer = 0
        self.win = window("DIYWEB   /   Ctrl+Tab", -1)
        self.win.set_decorated(False)
        self.win.set_resizable(False)
        self.win.set_accept_focus(False)
        self.win.set_focus_on_map(False)
        self.win.set_keep_above(True)
        self.win.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.win.connect("delete-event", lambda *_: self.finish(False) or True)
        self.win.connect("key-press-event", lambda _, e: self.key(e.keyval))
        self.win.connect("key-release-event", self.release)
        root = box(True, 12, 16)
        self.win.add(root)
        self.caption = add(root, text("", "mark"))
        self.cards = add(root, box(False, 10))
        add(root, text("Отпустите Ctrl для перехода    ·    Esc отменяет", "muted"))

    def move(self, step):
        tabs = self.b.tabs
        idx = tabs.index(self.selected or self.b.web)
        self.selected = tabs[(idx + step) % len(tabs)]
        self.draw()
        self.arm()

    def arm(self):
        if self.timer:
            GLib.source_remove(self.timer)
        # A compositor may deliver Ctrl-up to a different surface.
        self.timer = GLib.timeout_add(3500, self.fallback)

    def fallback(self):
        self.timer = 0
        self.finish(True)
        return False

    def draw(self):
        tabs = self.b.tabs
        idx = tabs.index(self.selected)
        self.caption.set_text(f"DIYWEB    /    {idx + 1} ИЗ {len(tabs)}")
        clear(self.cards)
        offsets = (-1, 0, 1) if len(tabs) > 2 else (-1, 0)
        for offset in offsets:
            web = tabs[(idx + offset) % len(tabs)]
            card = add(self.cards, Gtk.Button())
            card.set_can_focus(False)
            if not offset:
                style(card, "picked")
            card.connect("clicked", lambda _, w=web: self.pick(w))
            col = box(True, 6)
            card.add(col)
            image = self.b.previews.cache.get(web)
            if image:
                preview = Gtk.Image.new_from_pixbuf(image)
            else:
                preview = text(f"{tabs.index(web) + 1:02d}", "count")
                preview.set_xalign(.5)
            preview.set_size_request(224, 126)
            add(col, preview)
            for name, kind in [(label(web), ""), (host(web), "muted")]:
                line = text(name, kind, True)
                line.set_max_width_chars(21)
                add(col, line)
        self.win.show_all()

    def pick(self, web):
        self.selected = web
        self.finish(True)

    def key(self, key):
        if key in (Gdk.KEY_Tab, Gdk.KEY_Right):
            self.move(1)
        elif key in (Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Left):
            self.move(-1)
        elif key in (Gdk.KEY_Escape, Gdk.KEY_Return):
            self.finish(key == Gdk.KEY_Return)
        return True

    def release(self, _, event):
        if event.keyval in (Gdk.KEY_Control_L, Gdk.KEY_Control_R):
            self.finish(True)
        return True

    def finish(self, commit):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        web, self.selected = self.selected, None
        self.win.hide()
        clear(self.cards)
        if commit and web in self.b.tabs:
            self.b.activate(web)
