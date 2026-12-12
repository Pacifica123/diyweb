"""Local profile and workspace manager. Standalone mode never imports profile code."""
from functools import partial
from pathlib import Path
import subprocess
import sys
import tomllib

from ui import Gtk, Gdk, GLib, add, box, button, clear, style, text, window, provider, apply_style
from config import DEFAULTS, Profile
from profiles import metadata, running
from diagnostics import directory, prepare
import studio
import workspaces


def choose(options):
    obj = Gtk.ComboBoxText()
    for key, name in options:
        obj.append(key, name)
    obj.set_active(0)
    return obj


def description(folder):
    layout = tomllib.loads(studio.read(folder)["layout.toml"])
    preset = "Своя компоновка"
    for name in studio.PRESETS:
        src = DEFAULTS / "ui/presets" / (name + ".toml")
        if layout == tomllib.loads(src.read_text(encoding="utf-8")):
            preset = name
            break
    count = sum(len(row) for area in studio.ZONES for row in layout[area])
    return f"{preset}  ·  WebKitGTK  ·  элементов {count}"


class Manager:
    def __init__(self, catalog, profile=None, port=None, safe=False):
        self.catalog, self.profile, self.port, self.safe = catalog, profile, port, safe
        self.win = window("DIYWEB   /   Профили", 748)
        self.win.set_default_size(748, 642)
        self.win.connect("delete-event", self.hide)
        self.win.connect("key-press-event", lambda _, event: self.hide() if event.keyval == Gdk.KEY_Escape else False)
        root = box(True, 12, 16)
        self.win.add(root)
        row = add(root, box())
        add(row, text("DIYWEB", "mark"))
        add(row, text("Профили", "heading"), True)
        add(row, button("Обновить", self.refresh))
        add(row, button("+  Создать", self.create_dialog, True))
        sc = add(root, Gtk.ScrolledWindow(), True)
        self.cards = box(True, 10, 3)
        sc.add(self.cards)
        self.note = add(root, text("", "muted"))
        self.note.set_max_width_chars(84)
        self.note.set_line_wrap(True)
        footer = add(root, box())
        add(footer, button("Конфигурации", self.files))
        add(footer, button("Перенос UI", self.transfer_dialog))
        add(footer, button("Журналы", self.log_dialog))
        if profile and port:
            add(footer, button("Пространства", self.workspace_dialog)).set_sensitive(not profile.ephemeral)
        add(footer, box(), True)
        add(footer, button("Закрыть", self.hide))

    def show(self):
        self.refresh()
        self.win.show_all()
        self.win.present()

    def hide(self, *_):
        self.win.hide()
        if self.profile is None:
            Gtk.main_quit()
        return True

    def files(self):
        try:
            Gtk.show_uri_on_window(self.win, self.catalog.base.as_uri(), Gdk.CURRENT_TIME)
        except GLib.Error:
            self.note.set_text(str(self.catalog.base))

    def refresh(self):
        clear(self.cards)
        default = self.catalog.default()
        self.note.set_text("У каждого профиля свои настройки, фильтры и данные сайтов.")
        current_id = self.profile.uid if self.profile else default
        for uid in sorted(self.catalog.ids(), key=lambda key: (key != current_id, key != default, key)):
            folder = self.catalog.folder(uid)
            current = self.profile and self.profile.uid == uid
            card = add(self.cards, style(box(True, 4, 6), "card"))
            if current:
                style(card, "active")
            row = add(card, box())
            label = add(row, text(uid, "heading", True), True)
            if current:
                add(row, text("Текущий", "mark"))
            if uid == default:
                add(row, text("По умолчанию", "muted"))
            try:
                name, parent = metadata(folder)
                label.set_text(name)
                profile = Profile(folder)
                count = running(uid)
                storage = "временный" if profile.ephemeral else "постоянный"
                add(card, text(f"{uid}   ·   {storage}   ·   UI от {parent}   ·   окон {count}", "muted", True))
                buttons = add(card, box())
                detail = add(buttons, text("", "muted", True), True)
                if uid != default:
                    add(buttons, button("По умолчанию", partial(self.set_default, uid)))
                add(buttons, button("Открыть", partial(self.launch, uid))).set_sensitive(
                    not count or profile.ephemeral)
                detail.set_text(description(folder))
            except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                add(card, text(str(exc), "error", True))
        self.cards.show_all()

    def launch(self, uid):
        path = Path(__file__).resolve().with_name("diyweb")
        cmd = [sys.executable, "-B", str(path), "--profile", uid]
        if self.safe:
            cmd.append("--safe-mode")
        try:
            child = subprocess.Popen(cmd, start_new_session=True)
            self.note.set_text("Запуск · " + uid)
            def poll():
                result = child.poll()
                if result is None:
                    return True
                if self.win.get_visible():
                    self.refresh()
                    if result:
                        self.note.set_text(f"Ошибка запуска или завершения · {uid} · код {result}")
                return False
            GLib.timeout_add_seconds(1, poll)
            GLib.timeout_add(850, self.refresh)
        except OSError as exc:
            self.note.set_text(str(exc))

    def set_default(self, uid):
        try:
            self.catalog.change(uid=uid)
            self.refresh()
        except (ValueError, OSError) as exc:
            self.note.set_text(str(exc))

    def dialog(self, title, action):
        dlg = style(Gtk.Dialog(title=title, transient_for=self.win, modal=True), "diy")
        dlg.set_default_size(480, -1)
        body = box(True, 9, 15)
        dlg.get_content_area().add(body)
        dlg.add_button("Отмена", Gtk.ResponseType.CANCEL)
        style(dlg.add_button(action, Gtk.ResponseType.OK), "primary")
        return dlg, body

    def submit(self, dlg, body, fn):
        note = add(body, text("", "error"))
        note.set_line_wrap(True)
        note.set_max_width_chars(58)
        dlg.show_all()
        try:
            while True:
                result = dlg.run()
                if result not in (Gtk.ResponseType.OK, Gtk.ResponseType.APPLY):
                    return
                try:
                    msg = fn(result)
                    self.refresh()
                    self.note.set_text(msg)
                    return
                except (KeyError, TypeError, OSError, ValueError, RuntimeError) as exc:
                    note.set_text(str(exc))
        finally:
            dlg.destroy()

    def create_dialog(self):
        dlg, body = self.dialog("Создать профиль", "Создать")
        uid = add(body, Gtk.Entry(placeholder_text="ID · work, dev, private"))
        name = add(body, Gtk.Entry(placeholder_text="Название · необязательно"))
        add(body, text("Наследовать интерфейс", "muted"))
        parents = [("factory", "Заводской")] + [(k, k) for k in self.catalog.ids()]
        parent = add(body, choose(parents))
        add(body, text("Начальная компоновка", "muted"))
        preset = add(body, choose([("inherit", "Как у родителя")] + [(k, k) for k in studio.PRESETS]))
        keep = add(body, Gtk.CheckButton(label="Сохранять cookies и хранилища сайтов"))
        add(body, text("Сеть, правила и модули начинаются с заводских настроек.", "muted"))
        def create(_):
            selected = preset.get_active_id()
            self.catalog.create(uid.get_text().strip(), name.get_text().strip(), parent.get_active_id(),
                                None if selected == "inherit" else selected, keep.get_active())
            return "Профиль создан. Выберите «Открыть»."
        self.submit(dlg, body, create)

    def transfer_dialog(self):
        dlg, body = self.dialog("Перенос интерфейса", "Экспорт")
        add(body, text("Экспорт из профиля в новый каталог", "muted"))
        source = add(body, choose([(uid, uid) for uid in self.catalog.ids()]))
        if self.profile:
            source.set_active_id(self.profile.uid)
        path = add(body, Gtk.Entry(placeholder_text="Полный путь к каталогу UI"))
        add(body, text("Импорт из каталога в новый временный профиль", "muted"))
        name = add(body, Gtk.Entry(placeholder_text="Новый ID"))
        add(body, text("Только оформление, компоновка, поведение и клавиши.", "muted"))
        dlg.add_button("Импорт", Gtk.ResponseType.APPLY)
        def transfer(response):
            folder = Path(path.get_text()).expanduser()
            if not folder.is_absolute():
                raise ValueError("Укажите полный путь")
            if response == Gtk.ResponseType.OK:
                self.catalog.export_ui(source.get_active_id(), folder)
                return "Экспорт завершён"
            self.catalog.import_ui(name.get_text().strip(), folder)
            return "Профиль создан. Перед запуском проверьте его файлы."
        self.submit(dlg, body, transfer)

    def log_dialog(self):
        dlg, body = self.dialog("Диагностика", "Сохранить")
        prefs = self.catalog.options().get("logging", {})
        enabled = add(body, Gtk.CheckButton(label="Вести журнал событий"))
        enabled.set_active(prefs.get("enabled", True) is True)
        path = add(body, Gtk.Entry(placeholder_text=str(directory())))
        path.set_text(prefs.get("directory", ""))
        add(body, text("Для всех профилей со следующего запуска. Пустое поле — путь по умолчанию.", "muted"))
        add(body, text("Только время UTC, код события и случайный номер запуска.", "muted"))
        def save(_):
            value = path.get_text().strip()
            if enabled.get_active():
                prepare(directory(value))
            self.catalog.change(directory=value, enabled=enabled.get_active())
            return "Настройки журналов сохранены."
        self.submit(dlg, body, save)

    def workspace_dialog(self):
        uid = self.profile.uid
        dlg, body = self.dialog("Пространства · " + self.profile.name, "Сохранить вкладки")
        add(body, text("Адреса HTTP(S) с параметрами попадут в локальный TOML открытым текстом.", "muted"))
        name = add(body, Gtk.Entry(placeholder_text="Имя нового пространства · research"))
        names = sorted((p.stem, p.stem) for p in workspaces.folder(uid).glob("*.toml"))
        saved = add(body, choose(names))
        dlg.add_button("Открыть выбранное", Gtk.ResponseType.APPLY).set_sensitive(bool(names))
        add(body, text("При открытии страницы загрузятся заново рядом с текущими.", "muted"))
        def act(response):
            if response == Gtk.ResponseType.OK:
                count = workspaces.save(uid, name.get_text().strip(), self.port.snapshot())
                return f"Сохранено вкладок · {count}"
            urls, active = workspaces.load(uid, saved.get_active_id())
            ids = []
            for uri in urls:
                self.port.send("new", uri, True)
                ids.append(self.port.snapshot().tabs[-1].id)
            self.port.send("focus", ids[active])
            return f"Открыто вкладок · {len(urls)}"
        self.submit(dlg, body, act)


def standalone(catalog):
    if not Gtk.init_check()[0]:
        raise RuntimeError("Нужен дисплей. Список в терминале · diyweb --list-profiles")
    apply_style(provider(studio.read(DEFAULTS)["theme.css"]))
    manager = Manager(catalog)
    manager.show()
    Gtk.main()
    return 0
