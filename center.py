"""Only reachable through native UI actions. No web content or JS bridge."""
import tomllib

from browser import version
from prefs import read_profile, save
from ui import Gtk, Gdk, GLib, add, box, button, style, text, window


class Center:
    def __init__(self, browser):
        self.b = browser
        self.win = window("DIYWEB   /   Control Center", 780)
        self.win.set_default_size(780, 640)
        self.win.connect("delete-event", self.hide)
        self.win.connect("key-press-event", self.key)
        self.timer = 0
        self.original = None
        self.fields = {}
        root = box(True, 16, 22)
        self.win.add(root)
        row = add(root, box(False, 12))
        add(row, text("DIYWEB    /    0.2", "mark"))
        add(row, text("Control Center", "heading"), True)
        add(row, text("diyweb://config", "muted"))
        self.metrics = {}
        strip = add(root, box(False, 10))
        strip.set_homogeneous(True)
        for key, name in (("tabs", "Вкладок"), ("queries", "Запросов DoH"),
                          ("connected", "Соединений"), ("blocked", "Заблокировано")):
            card = add(strip, style(box(True, 3), "card"), True)
            self.metrics[key] = add(card, text("0", "count"))
            self.metrics[key].set_margin_start(14)
            self.metrics[key].set_margin_top(10)
            caption = add(card, text(name, "muted"))
            caption.set_margin_start(14)
            caption.set_margin_bottom(10)
        self.stack = Gtk.Stack()
        self.stack.set_homogeneous(False)
        chooser = add(root, Gtk.StackSwitcher(stack=self.stack))
        chooser.set_halign(Gtk.Align.START)
        scroll = add(root, Gtk.ScrolledWindow(), True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.stack)
        self.network_page()
        self.rules_page()
        self.interface_page()
        self.note = add(root, text("", "muted"))
        self.note.set_line_wrap(True)
        self.note.set_max_width_chars(76)
        row = add(root, box(False, 12))
        add(row, button("Перечитать файлы", self.reload))
        self.state = add(row, text("", "muted", True), True)
        add(row, button("Закрыть", self.hide))
        self.apply_btn = add(row, button("Сохранить", self.apply, True))

    def page(self, name, title):
        page = box(True, 12, 4)
        self.stack.add_titled(page, name, title)
        return page

    def field(self, page, key, title, kind=str):
        row = add(page, box())
        caption = add(row, text(title))
        caption.set_size_request(185, -1)
        if kind is str:
            obj = add(row, Gtk.Entry(), True)
        else:
            add(row, box(), True)
            obj = add(row, Gtk.Switch() if kind is bool else Gtk.SpinButton.new_with_range(.5, 3, .1))
            obj.set_valign(Gtk.Align.CENTER)
        self.fields[key] = obj
        obj.get_accessible().set_name(title)
        return obj

    def network_page(self):
        page = self.page("net", "Поиск и сеть")
        self.live = add(page, text("", "mark", True))
        self.field(page, "search.base", "Главная SearXNG")
        self.field(page, "dns.url", "Сервер DoH · URL")
        self.field(page, "dns.ip", "Адрес сервера · IP")
        self.field(page, "dns.ipv6", "Запрашивать AAAA", bool)
        add(page, text("Для TLS используется имя из URL. Укажите IP того же провайдера.", "muted"))
        add(page, text("Собственные запросы SearXNG идут через сеть сервиса.", "muted"))

    def rules_page(self):
        page = self.page("rules", "Фильтры")
        add(page, text("Один домен на строку, включая поддомены. Исключения имеют приоритет.", "muted"))
        row = add(page, box(False, 14), True)
        row.set_homogeneous(True)
        self.editors = {}
        for name, title in (("block.txt", "БЛОКИРОВАТЬ"), ("allow.txt", "РАЗРЕШАТЬ")):
            col = add(row, box(True), True)
            add(col, text(title + "    /    " + name, "mark"))
            sc = add(col, Gtk.ScrolledWindow(), True)
            sc.set_min_content_height(180)
            editor = Gtk.TextView(monospace=True, left_margin=10, right_margin=10,
                                  top_margin=10, bottom_margin=10, accepts_tab=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
            editor.get_accessible().set_name(title)
            sc.add(editor)
            self.editors[name] = editor.get_buffer()

    def interface_page(self):
        page = self.page("ui", "Сеанс и вид")
        engine = ".".join(map(str, version()))
        add(page, text(f"WPE WEBKIT  {engine}    /    GTK 3", "mark"))
        self.field(page, "browser.ephemeral", "Временный сеанс", bool)
        self.field(page, "browser.zoom", "Масштаб по умолчанию", float)
        self.field(page, "browser.previews", "Карусель Ctrl+Tab", bool)
        add(page, text("Снимки открытых страниц хранятся только в памяти. Отключение очищает кэш.", "muted"))
        add(page, text("До 12 миниатюр по 224 × 126. Крупные окна получают текстовые карточки.", "muted"))
        self.usage = add(page, text("", "muted"))

    def tick(self):
        stats = self.b.gateway.resolver.stats
        for key, metric in self.metrics.items():
            val = len(self.b.tabs) if key == "tabs" else stats[key]
            metric.set_text(str(val))
        p = self.b.p
        self.live.set_text(f"АКТИВНО    /    {p.doh.hostname}    ·    {p.home_host}")
        self.state.set_text(f"Правил {len(p.rules.block)}   ·   Исключений {len(p.rules.allow)}")
        cache = self.b.previews.cache
        size = sum(shot.get_byte_length() for shot in cache.values())
        self.usage.set_text(f"Кэш миниатюр    {len(cache)} из 12    ·    {size / 1024:.0f} КиБ пикселей")
        return True

    def message(self, msg, error=False):
        self.note.set_text(msg)
        ctx = self.note.get_style_context()
        (ctx.add_class if error else ctx.remove_class)("error")

    def reload(self):
        try:
            src = read_profile(self.b.p.folder)
            cfg = tomllib.loads(src["config.toml"].decode())
            for key, obj in self.fields.items():
                group, name = key.split(".")
                val = cfg[group].get(name, False) if name == "previews" else cfg[group][name]
                if isinstance(obj, Gtk.Entry) and not isinstance(obj, Gtk.SpinButton):
                    obj.set_text(val)
                elif isinstance(obj, Gtk.Switch):
                    obj.set_active(val)
                else:
                    obj.set_value(val)
            for name, buf in self.editors.items():
                buf.set_text(src[name].decode())
            self.original = src
            self.apply_btn.set_sensitive(True)
            self.message("Правила и карусель применяются сразу. Поиск, DNS и режим сеанса — после перезапуска.")
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            self.apply_btn.set_sensitive(False)
            self.message(str(exc), True)

    def apply(self):
        fields = {}
        for key, obj in self.fields.items():
            if isinstance(obj, Gtk.Entry) and not isinstance(obj, Gtk.SpinButton):
                fields[key] = obj.get_text().strip()
            elif isinstance(obj, Gtk.Switch):
                fields[key] = obj.get_active()
            else:
                fields[key] = round(obj.get_value(), 3)
        rules = [buf.get_text(*buf.get_bounds(), True) for buf in self.editors.values()]
        try:
            new, self.original = save(self.b.p.folder, self.original, fields, *rules)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.message(str(exc), True)
            return
        p = self.b.p
        p.rules = new.rules
        p.zoom = new.zoom
        p.previews = new.previews
        if p.previews:
            self.b.previews.schedule(self.b.web)
        else:
            self.b.cancel_cycle()
            self.b.previews.clear()
        pending = any(getattr(p, key) != getattr(new, key)
                      for key in ("home", "doh", "ip", "ipv6", "ephemeral"))
        self.message("Сохранено. Перезапустите DIYWEB для смены поиска, DNS или режима сеанса."
                     if pending else "Сохранено. Правила действуют для новых соединений. Масштаб — для новых вкладок и Ctrl+0.")
        self.tick()

    def key(self, win, event):
        if event.keyval == Gdk.KEY_Escape:
            return self.hide()
        if event.state & Gdk.ModifierType.CONTROL_MASK and event.keyval == Gdk.KEY_s:
            if self.apply_btn.get_sensitive():
                self.apply()
            return True
        return False

    def show(self):
        if not self.win.get_visible():
            self.reload()
            self.tick()
            self.timer = GLib.timeout_add_seconds(1, self.tick)
            self.win.show_all()
        self.win.present()

    def hide(self, *_):
        self.win.hide()
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        return True
