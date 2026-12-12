"""Layout host. Page stack stays mounted while peripheral components change."""
from functools import partial

from studio import ZONES
from shortcuts import resolve
from ui import Gtk, Gdk, GLib, add, box, button, clear, icon, listen, style, text, window, apply_style, provider


def address(port, vertical):
    entry = Gtk.Entry(placeholder_text="Адрес или поиск", width_chars=14)
    entry.set_hexpand(True)
    entry.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY, "edit-find-symbolic")
    entry.get_accessible().set_name("Адрес или поиск")

    def sync(state):
        if not entry.is_focus():
            tab = next(t for t in state.tabs if t.id == state.active)
            entry.set_text(tab.uri)
            entry.set_position(0)

    def submit(*_):
        try:
            port.send("navigate", entry.get_text())
            entry.set_tooltip_text(None)
        except ValueError as exc:
            entry.set_tooltip_text(str(exc))
            entry.select_region(0, -1)

    entry.connect("activate", submit)
    def refresh():
        if entry.get_parent():
            sync(port.snapshot())
    def on_blur(*_):
        GLib.idle_add(refresh)
        return False
    entry.connect("focus-out-event", on_blur)
    return listen(entry, port, sync)


def nav(port, vertical):
    bar = box(vertical, 1)
    buttons = {}
    for command, name, title in (("back", "go-previous", "Назад"), ("forward", "go-next", "Вперёд"),
                                  ("reload", "view-refresh", "Обновить"), ("home", "go-home", "SearXNG")):
        buttons[command] = add(bar, icon(name, title, partial(port.send, command)))
    def sync(state):
        buttons["back"].set_sensitive(state.back)
        buttons["forward"].set_sensitive(state.forward)
    return listen(bar, port, sync)


def tabs(port, vertical):
    scroll = Gtk.ScrolledWindow()
    auto, never = Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER
    scroll.set_policy(*((never, auto) if vertical else (auto, never)))
    if vertical:
        scroll.set_min_content_width(170)
    else:
        scroll.set_min_content_width(88)
        scroll.set_propagate_natural_width(True)
        scroll.set_halign(Gtk.Align.START)
    strip = box(vertical, 5)
    scroll.add(strip)
    items = {}

    def reveal(widget):
        if scroll.get_parent() and widget.get_parent() == strip and strip.get_parent():
            adj = scroll.get_vadjustment() if vertical else scroll.get_hadjustment()
            rect = widget.get_allocation()
            pos, size = (rect.y, rect.height) if vertical else (rect.x, rect.width)
            adj.clamp_page(pos, pos + size)

    def sync(state):
        ids = [t.id for t in state.tabs]
        if list(items) != ids:
            clear(strip)
            items.clear()
            for uid in ids:
                row = add(strip, style(box(False, 0), "tab"))
                btn = add(row, button("", partial(port.send, "focus", uid)), True)
                title = btn.get_child()
                title.set_xalign(0)
                title.set_ellipsize(3)
                title.set_width_chars(13)
                title.set_max_width_chars(17)
                add(row, icon("window-close", "Закрыть", partial(port.send, "close", uid)))
                items[uid] = row, title
            strip.show_all()
        for tab in state.tabs:
            row, title = items[tab.id]
            title.set_text(tab.title)
            row.set_tooltip_text(tab.uri or tab.title)
            ctx = row.get_style_context()
            if tab.id == state.active:
                if not ctx.has_class("active"):
                    ctx.add_class("active")
                    GLib.idle_add(reveal, row, priority=GLib.PRIORITY_LOW)
            else:
                ctx.remove_class("active")
    return listen(scroll, port, sync)


def metrics(port, vertical):
    label = text("", "muted")
    def update():
        stats = port.send("stats")
        label.set_text(f'DoH {stats["queries"]} · Блок {stats["blocked"]}')
        return True
    update()
    timer = GLib.timeout_add_seconds(2, update)
    label.connect("destroy", lambda *_: GLib.source_remove(timer))
    return label


def standard(reg):
    reg.widgets.update(
        tabs=tabs, nav=nav, address=address, metrics=metrics,
        brand=lambda *_: text("DIYWEB", "mark"), spacer=lambda *_: box(),
        new=lambda p, v: icon("list-add", "Новая вкладка", partial(p.send, "new")),
        status=lambda p, v: style(icon("security-high", "Сеть и фильтры", partial(p.send, "center", "net")), "mark"),
        center=lambda p, v: icon("preferences-system", "Control Center", partial(p.send, "center")))


def shortcuts(keys, actions):
    bindings = {}
    for spec, command in keys.items():
        key, mods = Gtk.accelerator_parse(spec)
        pair = (Gdk.keyval_to_lower(key), int(mods))
        if (not key or pair in bindings or command not in actions
                or command in {"navigate", "focus", "stats", "shot", "refresh.shot"}):
            raise ValueError(f"Проверьте сочетание {spec} → {command}")
        bindings[pair] = command
    return bindings


def event_pair(event):
    key = event.keyval
    mods = event.state & Gtk.accelerator_get_default_mod_mask()
    if key == Gdk.KEY_ISO_Left_Tab:
        key = Gdk.KEY_Tab
        mods |= Gdk.ModifierType.SHIFT_MASK
    return Gdk.keyval_to_lower(key), int(mods)


class Shell:
    def __init__(self, port, widgets, pages):
        self.port = port
        self.profile_name = ""
        self.widgets = widgets
        self.win = window("DIYWEB", 1180)
        self.win.set_default_size(1180, 770)
        self.win.connect("delete-event", lambda *_: port.send("quit") or True)
        self.win.connect("key-press-event", self.key)
        self.win.connect("key-release-event", self.release)
        self.win.connect("focus-out-event", lambda *_: port.send("cancel"))
        root = box(True, 0)
        self.win.add(root)
        self.root = root
        self.mounts = {}
        self.mounts["top"] = add(root, box(True, 0))
        mid = add(root, box(False, 0), True)
        self.mounts["left"] = add(mid, box(False, 0))
        overlay = add(mid, Gtk.Overlay(), True)
        overlay.add(pages)
        self.mounts["right"] = add(mid, box(False, 0))
        self.mounts["bottom"] = add(root, box(True, 0))
        self.popup = style(box(False, 8, 10), "switcher")
        self.popup.set_halign(Gtk.Align.CENTER)
        self.popup.set_valign(Gtk.Align.CENTER)
        self.popup.set_no_show_all(True)
        overlay.add_overlay(self.popup)
        self.quick = style(box(False, 4, 6), "bar")
        self.quick.set_halign(Gtk.Align.CENTER)
        self.quick.set_valign(Gtk.Align.START)
        self.quick.set_no_show_all(True)
        overlay.add_overlay(self.quick)
        self.fallback = add(self.quick, address(port, False))
        self.fallback.set_width_chars(38)
        add(self.quick, widgets["center"](port, False))
        self.quick.get_children()[-1].show_all()
        self.fallback.show()
        self.entry = None
        self.signature = None
        listen(self.win, port, self.sync)

    def render(self, design):
        sheet = provider(design.css)
        keys = shortcuts(design.keys, self.port.actions)
        layout = design.layout
        tree = {}
        entry = None
        try:
            for zone in ZONES:
                side = zone in ("left", "right")
                group = tree[zone] = style(box(not side, 0), "bar")
                for row in layout[zone]:
                    bar = add(group, box(side, layout["gap"], layout["pad"]))
                    for name in row:
                        widget = self.widgets[name](self.port, side)
                        if name == "address":
                            entry = widget
                            if not side and "tabs" in row:
                                entry.set_size_request(195, -1)
                        add(bar, widget, (name == "tabs" and (side or "address" in row)) or name == "spacer" or (name == "address" and not side))
        except Exception:
            for group in tree.values():
                group.destroy()
            raise
        self.port.send("cancel")
        self.entry, self.keys = entry, keys
        self.quick.hide()
        apply_style(sheet)
        for zone, mount in self.mounts.items():
            clear(mount)
            add(mount, tree[zone])
            mount.show_all()

    def notice(self, title):
        row = add(self.root, box(False, 6, 6))
        add(row, text(title, "error"), True)
        add(row, icon("window-close", "Скрыть", row.destroy))

    def focus(self):
        obj = self.entry
        if obj is None:
            self.quick.show()
            obj = self.fallback
        obj.grab_focus()
        if isinstance(obj, Gtk.Entry):
            obj.select_region(0, -1)

    def key(self, win, event):
        key, mods = event_pair(event)
        cmd = resolve(self.keys, key, mods, event.hardware_keycode,
                      mods & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK),
                      mods & Gdk.ModifierType.SHIFT_MASK)
        if self.port.snapshot().selected is not None:
            if key == Gdk.KEY_Escape:
                self.port.send("cancel")
                return True
            if key in (Gdk.KEY_Left, Gdk.KEY_Right):
                self.port.send("next" if key == Gdk.KEY_Right else "previous", True)
                return True
            if key == Gdk.KEY_Return:
                self.port.send("commit")
                return True
            if cmd not in ("next", "previous"):
                return True
        if cmd:
            if cmd in ("next", "previous"):
                self.port.send(cmd, bool(mods & Gdk.ModifierType.CONTROL_MASK))
            else:
                self.port.send(cmd)
            return True
        return False

    def release(self, win, event):
        if event.keyval in (Gdk.KEY_Control_L, Gdk.KEY_Control_R):
            self.port.send("commit")
        return False

    def sync(self, state):
        active = next(t for t in state.tabs if t.id == state.active)
        self.win.set_title(active.title + "  ·  DIYWEB" + self.profile_name)
        sig = (state.sequence, state.selected)
        if self.signature == sig:
            return
        self.signature = sig
        clear(self.popup)
        if state.selected is None:
            self.popup.hide()
            return
        seq = state.sequence
        n = min(len(seq), max(1, min(5, (self.win.get_allocated_width() - 70) // 218)))
        index = seq.index(state.selected)
        for i in range(n):
            uid = seq[(index + i - n // 2) % len(seq)]
            tab = next(t for t in state.tabs if t.id == uid)
            card = add(self.popup, button("", partial(self.port.send, "focus", uid)))
            card.remove(card.get_child())
            col = box(True, 5, 3)
            card.add(col)
            shot = self.port.send("shot", uid)
            if shot:
                add(col, Gtk.Image.new_from_pixbuf(shot))
            title = add(col, text(tab.title, "", True))
            title.set_max_width_chars(19)
            title.set_width_chars(16)
            if uid == state.selected:
                style(card, "picked")
            card.show_all()
        self.popup.show()
