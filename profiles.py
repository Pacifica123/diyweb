"""Named local builds. Configuration has an identity independent of its label."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import tomllib

from config import DEFAULTS, Profile, init, xdg
from prefs import locked

GLOBAL = '''# DIYWEB · общие параметры установки
default = "personal"

[logging]
enabled = true
# Пустая строка выбирает системную папку документов и diywebLogs.
directory = ""
'''


def slug(value):
    if (not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", value)
            or value == "factory"):
        raise ValueError("ID · 1–48 символов a–z, 0–9, дефис или подчёркивание. factory зарезервирован.")
    return value


def private(path):
    if path.is_symlink():
        raise ValueError(f"Недопустимая ссылка {path}")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ValueError(f"Нужен собственный каталог без посторонней записи {path}")
    return path


def metadata(folder):
    path = folder / "profile.toml"
    if folder.is_symlink() or path.is_symlink():
        raise ValueError("Ссылка в пути профиля")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    parent = data.get("parent", "factory")
    if parent != "factory":
        slug(parent)
    name = data.get("name", folder.name)
    if not isinstance(name, str) or not name.isprintable() or not 1 <= len(name.strip()) <= 60:
        raise ValueError("Нужно имя профиля до 60 символов")
    return name, parent


def ancestors(folder):
    """The child wins. Only presentation files traverse this chain."""
    seen = set()
    while True:
        if folder in seen or len(seen) >= 32:
            raise ValueError("Цикл наследования или больше 32 уровней")
        seen.add(folder)
        yield folder
        if folder == DEFAULTS:
            return
        if not (folder / "profile.toml").exists() and len(seen) == 1:
            return
        _, parent = metadata(folder)
        if parent == "factory":
            yield DEFAULTS
            return
        folder = folder.parent / parent


def inherited(folder):
    return (folder / "profile.toml").is_file() and metadata(folder)[1] != "factory"


def write_atomic(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(text.encode())
    os.replace(out.name, path)


class Catalog:
    def __init__(self, root=None):
        self.root = private(root or xdg("CONFIG", ".config"))
        self.base = private(self.root / "profiles")
        self.global_file = self.root / "global.toml"
        with locked(self.root):
            if self.global_file.is_symlink():
                raise ValueError("global.toml должен быть обычным файлом")
            if not self.global_file.exists():
                if not os.path.lexists(self.base / "personal"):
                    self._create("personal", "Personal", legacy=True)
                write_atomic(self.global_file, GLOBAL)

    def options(self):
        return tomllib.loads(self.global_file.read_text(encoding="utf-8"))

    def default(self):
        return slug(self.options().get("default", "personal"))

    def folder(self, uid):
        path = self.base / slug(uid)
        if path.is_symlink() or not path.is_dir() or not (path / "profile.toml").is_file():
            raise ValueError(f"Профиль {uid} не найден")
        return path

    def ids(self):
        for path in sorted(self.base.iterdir()):
            if path.name.startswith("."):
                continue
            try:
                self.folder(path.name)
            except ValueError:
                continue
            yield path.name

    def change(self, uid=None, directory=None, enabled=None):
        import tomlkit
        with locked(self.root):
            doc = tomlkit.parse(self.global_file.read_text(encoding="utf-8"))
            if uid is not None:
                self.folder(uid)
                doc["default"] = uid
            if directory is not None or enabled is not None:
                if "logging" not in doc:
                    doc["logging"] = tomlkit.table()
                if directory is not None:
                    doc["logging"]["directory"] = str(directory)
                if enabled is not None:
                    doc["logging"]["enabled"] = bool(enabled)
            write_atomic(self.global_file, tomlkit.dumps(doc))

    def export_ui(self, uid, dest):
        import studio
        docs = studio.read(self.folder(uid))
        dest.mkdir(mode=0o700)
        for key in studio.FILES:
            with (dest / key).open("x", encoding="utf-8") as file:
                file.write(docs[key])

    def import_ui(self, uid, src):
        import studio
        if src.is_symlink() or not src.is_dir():
            raise ValueError("Нужен каталог с четырьмя файлами UI")
        docs = {}
        for key in studio.FILES:
            path = src / key
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 512 * 1024:
                raise ValueError(f"Проверьте {key}")
            docs[key] = path.read_text(encoding="utf-8")
        studio.parse(docs, studio.WIDGETS)
        with locked(self.root):
            return self._create(uid, uid, docs=docs)

    def create(self, uid, name=None, parent="factory", preset=None, persistent=False):
        with locked(self.root):
            return self._create(uid, name or uid, parent, preset, persistent)

    def _create(self, uid, name, parent="factory", preset=None, persistent=False, legacy=False, docs=None):
        import studio
        dest = self.base / slug(uid)
        if os.path.lexists(dest):
            raise ValueError("Этот ID уже занят")
        if parent != "factory":
            chain = list(ancestors(self.folder(parent)))
            if len(chain) > 32:
                raise ValueError("Слишком глубокое наследование")
        if preset is not None and preset not in studio.PRESETS:
            raise ValueError("Неизвестная стартовая компоновка")
        with tempfile.TemporaryDirectory(dir=self.base, prefix=".new-") as tmp:
            stage = Path(tmp) / "build"
            stage.mkdir(mode=0o700)
            if legacy:
                # Take a one-time copy. Old releases still see the original profile.
                for part in ("config.toml", "block.txt", "allow.txt", "ui", "composition.toml",
                             "components", "scripts"):
                    src = self.root / part
                    if src.is_symlink():
                        raise ValueError(f"Проверьте ссылку старого профиля {src}")
                    if src.is_dir():
                        shutil.copytree(src, stage / part, symlinks=True)
                    elif src.is_file():
                        shutil.copyfile(src, stage / part)
            (stage / "profile.toml").write_text(
                f'name = {json.dumps(name, ensure_ascii=False)}\nparent = "{parent}"\n', encoding="utf-8")
            metadata(stage)
            init(stage)
            if persistent:
                cfg = stage / "config.toml"
                cfg.write_bytes(cfg.read_bytes().replace(b"ephemeral = true", b"ephemeral = false"))
            if not legacy:
                studio.ensure(stage)
                if preset:
                    shutil.copyfile(DEFAULTS / "ui/presets" / (preset + ".toml"), stage / "ui/layout.toml")
                if docs is not None:
                    for key in studio.FILES:
                        (stage / "ui" / key).write_text(docs[key], encoding="utf-8")
                Profile(stage)
            stage.rename(dest)
        return dest

    def load(self, uid, safe=False):
        folder = self.folder(uid)
        name = uid if safe else metadata(folder)[0]
        init(folder)
        p = Profile(folder)
        p.uid, p.name, p.catalog = uid, name, self
        p.data_dir = context_path("DATA", ".local/share", uid)
        p.cache_dir = context_path("CACHE", ".cache", uid)
        return p


def context_path(kind, fallback, uid):
    root = xdg(kind, fallback)
    legacy = root / "gtk"
    if uid == "personal" and legacy.is_dir():
        return legacy
    return root / "contexts" / slug(uid)


def state_dir(uid):
    return private(private(xdg("STATE", ".local/state")) / "instances") / slug(uid)


@contextmanager
def instance(p):
    directory = private(state_dir(p.uid))
    with tempfile.NamedTemporaryFile(dir=directory, prefix="run-") as mark:
        fcntl.flock(mark, fcntl.LOCK_EX)
        if p.ephemeral:
            yield
        else:
            for path in (p.data_dir, p.cache_dir):
                private(path.parent)
                private(path)
            # Lock the data directory itself even if two processes have different STATE_HOME.
            with exclusive(p.data_dir):
                yield


@contextmanager
def exclusive(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Постоянное хранилище уже открыто в другом процессе.") from None
        yield
    finally:
        os.close(fd)


def running(uid):
    total = 0
    for mark in state_dir(uid).glob("run-*"):
        try:
            with mark.open("rb") as stream:
                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    total += 1
        except FileNotFoundError:
            pass
    return total
