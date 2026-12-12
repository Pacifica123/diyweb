"""Control Center. Independent commits for shell and system preferences."""
import re
import tomllib

from config import DEFAULTS
from shortcuts import resolve
from prefs import read_profile, save
from studio import save_preset, relocate, ZONES, SECTIONS, parse, change, layout, read, store
from ui import Gtk, Gdk, GLib, add, box, button, clear, icon, style, text, window

TITLES = dict(layout="Компоновка", components="Компоненты", theme="Оформление", keys="Управление",
              behavior="Поведение", net="Поиск и сеть", rules="Фильтры", session="Сеанс и данные",
              stats="Диагностика", edit="Редактор компоновки")
SYMBOLS = dict(layout="view-grid", components="view-list", theme="applications-graphics",
               keys="input-keyboard", behavior="preferences-system", net="network-wired",
               rules="security-high", session="folder", stats="utilities-system-monitor")
NAMES = dict(tabs="Вкладки", new="Новая вкладка", nav="Навигация", address="Адресная строка",
             brand="DIYWEB", status="Сеть", center="Control Center", metrics="Телеметрия", spacer="Отступ")
SYSTEM = ("net", "rules", "session")


class Settings:
    def __init__(self, profile, previews, render, registry, safe):
        self.profile = profile
        self.folder = profile.folder
        self.previews = previews
        self.render = render
        self.registry = registry
        self.safe = safe
        self.applied = read(DEFAULTS if safe else self.folder)

    def design(self, docs):
        return parse(docs, self.registry.widgets)

    def apply(self, src, docs):
        if self.safe:
            raise ValueError("Заводская оболочка. Используйте diyweb --reset-ui для восстановления.")
        self.render(self.design(docs))
        try:
            store(self.folder, src, docs)
        except Exception:
            self.render(self.design(self.applied))
            raise
        self.applied = read(self.folder)


def combo(options, current, on_change):
    obj = Gtk.ComboBoxText()
    for key, title in options.items():
        obj.append(key, title)
    obj.set_active_id(current)
    obj.connect("changed", lambda item: on_change(item.get_active_id()))
    return obj


def editor(page, src, height, update):
    sc = add(page, Gtk.ScrolledWindow(), True)
    sc.set_min_content_height(height)
    obj = Gtk.TextView(monospace=True, left_margin=10, top_margin=8, bottom_margin=8, accepts_tab=False)
    sc.add(obj)
    buf = obj.get_buffer()
    buf.set_text(src)
    buf.connect("changed", lambda current: update(current.get_text(*current.get_bounds(), True)))
    return obj


def diagram(data):
    frame = box(True, 4)
    def bar(parent, side):
        line = add(parent, style(box(), "wirebar"))
        line.set_size_request(32 if side else -1, -1 if side else 8)
    for row in data["top"][:3]:
        bar(frame, False)
    mid = add(frame, box(False, 4), True)
    for row in data["left"][:2]:
        bar(mid, True)
    web = add(mid, style(box(), "wire"), True)
    web.set_size_request(42, 48)
    if not any(data[key] for key in ZONES):
        floating = add(web, style(box(), "wirequick"), True)
        floating.set_halign(Gtk.Align.CENTER)
        floating.set_valign(Gtk.Align.START)
        floating.set_margin_top(5)
        floating.set_size_request(82, 12)
    for row in data["right"][:2]:
        bar(mid, True)
    for row in data["bottom"][:3]:
        bar(frame, False)
    return frame


class Center:
    def __init__(self, port, settings):
        self.port, self.cfg = port, settings
        self.win = window("DIYWEB   /   Control Center", 810)
        self.win.set_default_size(810, 670)
        self.win.connect("delete-event", self.hide)
        self.win.connect("key-press-event", self.key)
        root = box(True, 12, 16)
        self.win.add(root)
        row = add(root, box(False, 12))
        add(row, text("DIYWEB", "mark"))
        add(row, text("Control Center", "heading"), True)
        if hasattr(settings.profile, "catalog"):
            add(row, button("Профили", lambda: port.send("profiles")))
        add(row, button("Перечитать", self.reload))
        self.search = add(root, style(Gtk.SearchEntry(placeholder_text="Найти раздел или компонент"), "search"))
        self.search.connect("search-changed", self.filter)
        add(root, style(Gtk.Separator(), "line"))
        body = add(root, box(False, 16), True)
        nav = add(body, Gtk.ScrolledWindow())
        nav.set_size_request(188, -1)
        nav.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.links = {}
        self.sections = []
        self.sidebar = style(box(True, 4), "cc-nav")
        nav.add(self.sidebar)
        self.scroll = add(body, Gtk.ScrolledWindow(), True)
        self.content = box(True, 10, 4)
        self.scroll.add(self.content)
        add(root, style(Gtk.Separator(), "line"))
        self.note = add(root, text("", "muted"))
        self.note.set_max_width_chars(80)
        self.note.set_line_wrap(True)
        row = add(root, box(False, 8))
        self.reset = add(row, button("Сбросить UI", self.restore))
        self.preview = add(row, button("Предпросмотр", self.preview_ui))
        add(row, box(), True)
        add(row, button("Отменить", self.hide))
        self.apply_btn = add(row, button("Применить", self.apply, True))
        self.timer = 0
        self.previewing = False
        self.page_id = None
        self.fields, self.editors = {}, {}
        self.system_pages = {}
        self.network_page()
        self.rules_page()
        self.interface_page()

    def page(self, name, title):
        page = self.system_pages[name] = box(True, 12)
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
        profile = self.cfg.profile
        add(page, text(f"Активно    {profile.doh.hostname} · {profile.home_host}", "mark", True))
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
        page = self.page("session", "Сеанс и данные")
        self.field(page, "browser.ephemeral", "Временный сеанс", bool)
        self.field(page, "browser.zoom", "Масштаб по умолчанию", float)
        self.field(page, "browser.previews", "Снимки для карусели", bool)
        add(page, text("Снимки открытых страниц хранятся только в памяти. Отключение очищает кэш.", "muted"))
        add(page, text("До 12 миниатюр по 224 × 126. Крупные окна получают текстовые карточки.", "muted"))

    def message(self, msg, error=False):
        self.note.set_text(msg)
        ctx = self.note.get_style_context()
        (ctx.add_class if error else ctx.remove_class)("error")

    def sidebar_items(self):
        clear(self.sidebar)
        self.links = {}
        last = None
        for key in self.sections:
            group = "СИСТЕМА" if key in SYSTEM or key == "stats" else "КОНСТРУКТОР"
            if group != last:
                caption = add(self.sidebar, text(group, "muted"))
                caption.set_margin_top(10)
            last = group
            item = add(self.sidebar, button(TITLES[key], lambda name=key: self.select(name)))
            item.set_always_show_image(True)
            item.set_image(Gtk.Image.new_from_icon_name(SYMBOLS[key] + "-symbolic", Gtk.IconSize.MENU))
            item.get_child().set_halign(Gtk.Align.START)
            self.links[key] = item
        self.sidebar.show_all()
        self.filter()

    def filter(self, *_):
        query = self.search.get_text().strip().casefold()
        for key, btn in self.links.items():
            terms = TITLES[key] + " " + key
            if key in ("layout", "components"):
                terms += " " + " ".join(NAMES.values()) + " " + " ".join(self.cfg.registry.widgets)
            terms += {"net": " DNS DoH SearXNG", "keys": " клавиши keymap", "theme": " CSS цвет",
                      "behavior": " MRU карусель", "session": " снимки масштаб"}.get(key, "")
            btn.set_visible(query in terms.casefold())

    def select(self, key):
        for page in self.system_pages.values():
            if page.get_parent() == self.content:
                self.content.remove(page)
        clear(self.content)
        self.page_id = key
        for name, btn in self.links.items():
            ctx = btn.get_style_context()
            (ctx.add_class if name == key or (name == "layout" and key == "edit") else ctx.remove_class)("picked")
        system = key in SYSTEM
        self.apply_btn.set_label("Сохранить систему" if system else "Применить UI")
        self.apply_btn.set_sensitive(self.original is not None if system else not self.cfg.safe)
        self.preview.set_sensitive(not system and not self.cfg.safe)
        self.reset.set_sensitive(not system and not self.cfg.safe)
        add(self.content, text(TITLES[key], "heading"))
        self.message("Сохраняются только поиск, сеть, фильтры и сеанс." if system else
                     "Применение UI сохраняет все изменения конструктора. Страницы останутся открыты.")
        try:
            if system:
                add(self.content, self.system_pages[key], True)
            else:
                getattr(self, "show_" + key)()
        except Exception as exc:
            self.message(str(exc), True)
        if self.cfg.safe:
            self.message("Заводская оболочка · запись UI отключена. Для восстановления есть diyweb --reset-ui.")
        self.content.show_all()
        self.scroll.get_vadjustment().set_value(0)

    def set_doc(self, name, value):
        self.docs[name] = value

    def update_layout(self, **fields):
        self.docs["layout.toml"] = change(self.docs["layout.toml"], **fields)

    def show_layout(self):
        src = self.docs["layout.toml"]
        folder = (DEFAULTS if self.cfg.safe else self.cfg.folder) / "ui/presets"
        header = add(self.content, box(False, 8))
        label = add(header, text("Своя компоновка", "muted", True), True)
        if not self.cfg.safe:
            add(header, style(button("Сохранить как…", self.new_preset), "flat"))
        grid = add(self.content, Gtk.Grid(column_homogeneous=True, row_homogeneous=True,
                                         column_spacing=10, row_spacing=10), True)
        presets = sorted(folder.glob("*.toml"), key=lambda path: path.name.casefold())
        current = layout(src, self.cfg.registry.widgets)
        errors = []
        for i, path in enumerate(presets):
            try:
                if path.is_symlink() or not path.is_file():
                    raise ValueError("Нужен обычный файл")
                data = layout(path.read_text(encoding="utf-8"), self.cfg.registry.widgets)
            except (ValueError, OSError, TypeError) as exc:
                errors.append(f"{path.name} · {exc}")
                continue
            def choose(rows=data):
                self.update_layout(**rows)
                self.select("layout")
            tile = Gtk.Button()
            tile.connect("clicked", lambda _, fn=choose: fn())
            if current == data:
                style(tile, "picked")
                label.set_text("Выбрано   ·   " + path.stem)
            col = box(True, 7, 4)
            tile.add(col)
            add(col, diagram(data), True)
            add(col, text(path.stem, "", True))
            grid.attach(tile, i % 2, i // 2, 1, 1)
        if errors:
            self.message(errors[0], True)
        add(self.content, button("Редактировать компоновку", lambda: self.select("edit")))
        add(self.content, button("Открыть layout.toml", self.open_layout))

    def new_preset(self):
        dialog = style(Gtk.Dialog(title="Новый пресет", transient_for=self.win, modal=True), "diy")
        entry = Gtk.Entry(placeholder_text="Имя компоновки", activates_default=True)
        dialog.get_content_area().add(entry)
        dialog.add_button("Отмена", Gtk.ResponseType.CANCEL)
        dialog.add_button("Создать файл", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        dialog.show_all()
        result = dialog.run()
        name = entry.get_text().strip()
        dialog.destroy()
        if result == Gtk.ResponseType.OK:
            try:
                save_preset(self.cfg.folder, name, self.docs["layout.toml"], self.cfg.registry.widgets)
                self.select("layout")
                self.message("Создан файл пресета. Для смены активной компоновки нажмите «Применить UI».")
            except (OSError, ValueError) as exc:
                self.message(str(exc), True)

    def open_layout(self):
        clear(self.content)
        add(self.content, text("ui/layout.toml", "heading"))
        editor(self.content, self.docs["layout.toml"], 250, lambda value: self.set_doc("layout.toml", value))
        add(self.content, button("К пресетам", lambda: self.select("layout")))
        self.content.show_all()

    def show_edit(self):
        data = layout(self.docs["layout.toml"], self.cfg.registry.widgets)
        row = add(self.content, box())
        add(row, button("К пресетам", lambda: self.select("layout")))
        for key, name in (("gap", "Интервал"), ("pad", "Поля")):
            add(row, text(name, "muted"))
            spin = add(row, Gtk.SpinButton.new_with_range(0, 24, 1))
            spin.set_value(data[key])
            spin.connect("value-changed", lambda obj, k=key: self.update_layout(**{k: obj.get_value_as_int()}))
        visual = add(self.content, diagram(data))
        visual.set_size_request(-1, 96)
        used = {slot for zone in ZONES for row in data[zone] for slot in row}
        options = {k: NAMES.get(k, k) for k in self.cfg.registry.widgets if k not in used}
        add(self.content, text("Добавьте компонент кнопкой + или перетащите существующий", "muted"))
        available = add(self.content, combo(options, next(iter(options), ""), lambda *_: None))
        def modify(zone, index, pos=None, step=None):
            rows = data[zone]
            if pos is None:
                if not available.get_active_id():
                    return
                if index == len(rows):
                    rows.append([])
                rows[index].append(available.get_active_id())
            elif step is None:
                rows[index].pop(pos)
                if not rows[index]:
                    rows.pop(index)
            else:
                slots = rows[index]
                slots.insert((pos + step) % len(slots), slots.pop(pos))
            self.update_layout(**{zone: rows})
            self.select("edit")
        targets = [Gtk.TargetEntry.new("application/x-diyweb-slot", Gtk.TargetFlags.SAME_APP, 0)]
        def destination(obj, zone, index, before=None):
            def receive(widget, ctx, x, y, payload, info, time):
                name = bytes(payload.get_data()).decode()
                if name in used:
                    self.update_layout(**relocate(data, name, zone, index, before))
                    Gtk.drag_finish(ctx, True, False, time)
                    GLib.idle_add(self.select, "edit")
                else:
                    Gtk.drag_finish(ctx, False, False, time)
            obj.drag_dest_set(Gtk.DestDefaults.ALL, targets, Gdk.DragAction.MOVE)
            obj.connect("drag-data-received", receive)
            style(obj, "drop")
        for zone, name in zip(ZONES, ("Сверху", "Слева", "Справа", "Снизу")):
            header = add(self.content, box(False, 6))
            add(header, text(name, "mark"), True)
            destination(header, zone, len(data[zone]))
            new = "колонка" if zone in ("left", "right") else "ряд"
            add(header, button("+ " + new, lambda z=zone: modify(z, len(data[z])))).set_sensitive(bool(options))
            for idx, slots in enumerate(data[zone]):
                row = add(self.content, style(box(False, 3), "controls"))
                destination(row, zone, idx)
                for pos, slot in enumerate(slots):
                    def back(z=zone, i=idx, p=pos):
                        modify(z, i, p, -1)
                    def remove(z=zone, i=idx, p=pos):
                        modify(z, i, p)
                    obj = add(row, button(NAMES.get(slot, slot), back))
                    obj.set_tooltip_text("Перетащите на компонент, ряд или название зоны. Клик сдвигает к началу.")
                    obj.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, targets, Gdk.DragAction.MOVE)
                    def send(widget, ctx, payload, info, time, name=slot):
                        payload.set(payload.get_target(), 8, name.encode())
                    obj.connect("drag-data-get", send)
                    destination(obj, zone, idx, slot)
                    add(row, icon("window-close", "Убрать из ряда", remove))
                add(row, icon("list-add", "Добавить в конец", lambda z=zone, i=idx: modify(z, i))).set_sensitive(bool(options))

    def show_components(self):
        add(self.content, text("Разделы Control Center · порядок и видимость", "muted"))
        sections = list(tomllib.loads(self.docs["layout.toml"])["sections"])
        def edit(name, toggle):
            if name not in sections:
                sections.append(name)
            elif toggle:
                if len(sections) == 1:
                    return
                sections.remove(name)
            else:
                idx = sections.index(name)
                sections.insert((idx - 1) % len(sections), sections.pop(idx))
            self.update_layout(sections=sections)
            self.select("components")
        for key in sections + [k for k in SECTIONS if k not in sections]:
            row = add(self.content, style(box(False, 5), "controls"))
            add(row, text(TITLES[key]), True)
            if key in sections:
                add(row, icon("go-up", "Выше", lambda name=key: edit(name, False)))
            add(row, button("Скрыть" if key in sections else "Показать", lambda name=key: edit(name, True)))
        add(self.content, text("Реализации · composition.toml", "mark"))
        add(self.content, text(", ".join(self.cfg.registry.widgets), "muted", True))
        self.message("Состав меню обновится при новом открытии. Подключение кода вручную · doc/ui.md.")

    def show_theme(self):
        src = self.docs["theme.css"]
        controls = add(self.content, box())
        obj = editor(self.content, src, 180, lambda value: self.set_doc("theme.css", value))
        for name, caption in (("accent", "Акцент"), ("active", "Вкладка"), ("base", "Фон")):
            pattern = re.compile(r"(@define-color\s+" + name + r"\s+)(#[a-fA-F0-9]{6})(\s*;)")
            match = pattern.search(src)
            if match:
                color = Gdk.RGBA()
                color.parse(match[2])
                add(controls, text(caption))
                picker = add(controls, Gtk.ColorButton.new_with_rgba(color))
                def update(btn, regex=pattern):
                    rgba = btn.get_rgba()
                    value = "#" + "".join(f"{round(c*255):02x}" for c in (rgba.red, rgba.green, rgba.blue))
                    obj.get_buffer().set_text(regex.sub(lambda m: m[1]+value+m[3], self.docs["theme.css"], 1))
                picker.connect("color-set", update)

    def show_behavior(self):
        config = tomllib.loads(self.docs["behavior.toml"])
        def set_value(key, value):
            self.docs["behavior.toml"] = change(self.docs["behavior.toml"], **{key: value})
        for key, title, opts in (
                ("order", "Порядок переключения", dict(mru="Недавние · MRU", linear="По расположению")),
                ("new_tab", "При открытии", dict(start="Поисковая строка SearXNG", home="Сайт SearXNG", blank="Пустая страница"))):
            add(self.content, text(title))
            add(self.content, combo(opts, config[key], lambda v, k=key: set_value(k, v)))
        toggle = add(self.content, Gtk.CheckButton(label="Карусель до отпускания Ctrl"))
        toggle.set_active(config["carousel"])
        toggle.connect("toggled", lambda btn: set_value("carousel", btn.get_active()))
        add(self.content, text("Снимки страниц включаются отдельно в разделе «Сеанс и данные».", "muted"))

    def show_keys(self):
        add(self.content, text("ui/keymap.toml · сочетание GTK → команда", "muted"))
        editor(self.content, self.docs["keymap.toml"], 200, lambda value: self.set_doc("keymap.toml", value))
        label = add(self.content, text(", ".join(k for k in self.port.actions if k not in {"navigate", "focus", "stats", "shot", "refresh.shot"}), "muted"))
        label.set_line_wrap(True)
        label.set_max_width_chars(55)

    def show_stats(self):
        self.stats = add(self.content, text("", "mark"))
        self.tick()

    def tick(self):
        if self.page_id == "stats":
            stats = self.port.send("stats")
            self.stats.set_text(f"Вкладки    {len(self.port.snapshot().tabs)}\n\n"
                                f"DoH    {stats['queries']}\n\nСоединения    {stats['connected']}\n\n"
                                f"Заблокировано    {stats['blocked']}\n\nМиниатюры    {len(self.cfg.previews.cache)}")
        return True
    def undo_preview(self):
        if self.previewing:
            self.cfg.render(self.cfg.design(self.cfg.applied))
            self.previewing = False

    def preview_ui(self):
        try:
            self.cfg.render(self.cfg.design(self.docs))
            self.previewing = True
            self.message("Предпросмотр в основном окне. Esc вернёт применённый вид.")
        except Exception as exc:
            self.message(str(exc), True)

    def restore(self):
        self.docs = read(DEFAULTS)
        self.select("layout")
        self.message("Заводские файлы UI подготовлены. Сохраните или отмените.")

    def reload(self, section=None):
        self.undo_preview()
        try:
            self.src = read(DEFAULTS if self.cfg.safe else self.cfg.folder)
            self.docs = self.src.copy()
            self.sections = self.cfg.design(self.src).layout["sections"]
            self.sidebar_items()
            self.select(section if section in self.sections else self.sections[0])
            self.load_system()
            if self.page_id in SYSTEM:
                self.apply_btn.set_sensitive(True)
        except Exception as exc:
            self.original = None
            self.apply_btn.set_sensitive(False)
            self.message(f"{exc} · исправьте файлы и перечитайте", True)

    def load_system(self):
        src = read_profile(self.cfg.folder)
        cfg = tomllib.loads(src["config.toml"].decode())
        for key, obj in self.fields.items():
            group, name = key.split(".")
            val = cfg[group].get(name, False) if name == "previews" else cfg[group][name]
            if isinstance(obj, Gtk.SpinButton):
                obj.set_value(val)
            elif isinstance(obj, Gtk.Switch):
                obj.set_active(val)
            else:
                obj.set_text(val)
        for name, buf in self.editors.items():
            buf.set_text(src[name].decode())
        self.original = src

    def save_system(self):
        fields = {}
        for key, obj in self.fields.items():
            if isinstance(obj, Gtk.SpinButton):
                fields[key] = round(obj.get_value(), 3)
            elif isinstance(obj, Gtk.Switch):
                fields[key] = obj.get_active()
            else:
                fields[key] = obj.get_text().strip()
        rules = [buf.get_text(*buf.get_bounds(), True) for buf in self.editors.values()]
        new, self.original = save(self.cfg.folder, self.original, fields, *rules)
        profile = self.cfg.profile
        profile.rules, profile.zoom, profile.previews = new.rules, new.zoom, new.previews
        if not profile.previews:
            self.cfg.previews.clear()
        else:
            self.port.send("refresh.shot")
        pending = any(getattr(profile, key) != getattr(new, key)
                      for key in ("home", "doh", "ip", "ipv6", "ephemeral"))
        self.message("Сохранено. Перезапустите DIYWEB для смены поиска, DNS или режима сеанса."
                     if pending else "Сохранено. Правила действуют для новых соединений.")

    def apply(self):
        try:
            if self.page_id in SYSTEM:
                self.save_system()
            else:
                self.cfg.apply(self.src, self.docs)
                self.src = self.cfg.applied.copy()
                self.docs = self.src.copy()
                self.previewing = False
                self.message("UI сохранён. Изменения меню будут видны при новом открытии.")
        except Exception as exc:
            self.message(str(exc), True)

    def key(self, win, event):
        if event.keyval == Gdk.KEY_Escape:
            return self.hide()
        ctrl = Gdk.ModifierType.CONTROL_MASK
        mods = int(event.state & Gtk.accelerator_get_default_mod_mask())
        if resolve({(Gdk.KEY_s, int(ctrl)): "save"}, Gdk.keyval_to_lower(event.keyval),
                   mods, event.hardware_keycode, mods & ctrl, False):
            if self.apply_btn.get_sensitive():
                self.apply()
            return True
        return False

    def show(self, section=None):
        if not self.win.get_visible():
            self.original = None
            self.search.set_text("")
            self.reload(section)
            self.timer = GLib.timeout_add_seconds(1, self.tick)
            self.win.show_all()
        elif section in self.sections:
            self.select(section)
        self.win.present()

    def hide(self, *_):
        self.undo_preview()
        self.win.hide()
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        return True
