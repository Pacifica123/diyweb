"""Plain profile documents. No GUI imports, policy fields or executable presets."""
from dataclasses import dataclass
import hashlib
import json
from profiles import ancestors, inherited, write_atomic
import os
from pathlib import Path
import re
import tempfile
import tomllib

from config import DEFAULTS
from prefs import locked

FILES = ("layout.toml", "behavior.toml", "keymap.toml", "theme.css")
PRESETS = ("Classic", "Vertical", "Compact", "Zen")
ZONES = ("top", "left", "right", "bottom")
SECTIONS = ("layout", "components", "theme", "keys", "behavior", "net", "rules", "session", "stats")
WIDGETS = ("brand", "tabs", "new", "nav", "address", "status", "center", "metrics", "spacer")
IDENT = re.compile(r"[a-z][a-z0-9._-]{0,47}")


def plain_dir(path):
    if path.is_symlink():
        raise ValueError(f"Каталог-ссылка {path}. Восстановите вручную.")
    path.mkdir(mode=0o700, exist_ok=True)
    return path


def ensure(folder, factory=False):
    ui = plain_dir(folder / "ui")
    plain_dir(ui / "presets")
    for name in ("components", "scripts"):
        if not os.path.lexists(folder / name):
            plain_dir(folder / name)
    files = FILES if factory or not inherited(folder) else ()
    for name in ["composition.toml", *("ui/" + n for n in files),
                 *(f"ui/presets/{n}.toml" for n in PRESETS)]:
        try:
            with (folder / name).open("xb") as out:
                out.write((DEFAULTS / name).read_bytes())
        except FileExistsError:
            pass


def reset(folder):
    """Quarantine the whole shell, including broken links. Never load a plugin."""
    folder.mkdir(mode=0o700, exist_ok=True, parents=True)
    with locked(folder):
        backup = Path(tempfile.mkdtemp(prefix="ui-backup-", dir=folder))
        for name in ("ui", "composition.toml"):
            path = folder / name
            if os.path.lexists(path):
                path.rename(backup / name)
        manifest = folder / "profile.toml"
        if os.path.lexists(manifest):
            # Also break a cyclic or dangling UI parent. Keep the label if valid.
            try:
                from profiles import metadata
                label = metadata(folder)[0]
            except (OSError, ValueError, TypeError):
                label = folder.name
            manifest.rename(backup / manifest.name)
            write_atomic(manifest, f'name = {json.dumps(label, ensure_ascii=False)}\nparent = "factory"\n')
        ensure(folder, factory=True)
        return backup


MERGE = ("layout.toml", "behavior.toml")


def read(folder):
    docs = {}
    for layer in reversed(list(ancestors(folder))):
        ui = layer / "ui"
        if ui.is_symlink():
            raise ValueError("ui — ссылка")
        for name in FILES:
            path = ui / name
            if not os.path.lexists(path) and name in docs:
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Нужен обычный файл {path}")
            src = path.read_bytes().decode()
            if name in MERGE and name in docs:
                local = tomllib.loads(src)
                for key, val in tomllib.loads(docs[name]).items():
                    if key not in local:
                        src += f"\n{key} = {json.dumps(val, ensure_ascii=False)}\n"
            docs[name] = src
    return docs


def local_text(folder, name, src):
    if name not in MERGE or not inherited(folder):
        return src
    import tomlkit
    parent = list(ancestors(folder))[1]
    base = tomllib.loads(read(parent)[name])
    path = folder / "ui" / name
    old = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    doc = tomlkit.parse(src)
    # Preserve explicit pins even if the parent happens to have the same value.
    for key in list(doc):
        if key not in old and doc[key] == base.get(key):
            del doc[key]
    return tomlkit.dumps(doc)


def store(folder, original, docs):
    if set(docs) != set(FILES):
        raise ValueError("Неверный набор файлов UI")
    with locked(folder), tempfile.TemporaryDirectory(dir=folder) as tmp:
        if original != read(folder):
            raise ValueError("UI изменён извне. Перечитайте файлы.")
        ui, stage = folder / "ui", Path(tmp)
        names = [name for name in FILES if original[name] != docs[name]]
        for name in names:
            (stage / name).write_bytes(local_text(folder, name, docs[name]).encode())
            (stage / name).chmod(0o600)
            if (ui / name).exists():
                os.link(ui / name, stage / (name + ".old"))
        done = []
        try:
            if original != read(folder):
                raise ValueError("Родитель изменён извне")
            for name in names:
                os.replace(stage / name, ui / name)
                done.append(name)
        except OSError:
            for name in reversed(done):
                old = stage / (name + ".old")
                if old.exists():
                    os.replace(old, ui / name)
                else:
                    (ui / name).unlink()
            raise


def change(src, **fields):
    import tomlkit
    doc = tomlkit.parse(src)
    for key, val in fields.items():
        if doc.get(key) != val:
            doc[key] = val
    return tomlkit.dumps(doc)


def layout(src, widgets):
    data = tomllib.loads(src)
    if set(data) != {*ZONES, "gap", "pad", "sections"}:
        raise ValueError("layout.toml · проверьте зоны, gap, pad, sections")
    for key in ("gap", "pad"):
        if type(data[key]) is not int or not 0 <= data[key] <= 24:
            raise ValueError(f"{key} вне диапазона 0–24")
    sections = data["sections"]
    if (not isinstance(sections, list) or not sections or
            any(name not in SECTIONS for name in sections) or len(set(sections)) != len(sections)):
        raise ValueError("Неверные разделы Control Center")
    used = set()
    for zone in ZONES:
        rows = data[zone]
        if not isinstance(rows, list) or len(rows) > 12:
            raise ValueError(f"{zone} · нужен список рядов")
        for row in rows:
            if not isinstance(row, list) or not row:
                raise ValueError("Пустой ряд или колонка")
            for name in row:
                if not isinstance(name, str) or name not in widgets or name in used:
                    raise ValueError(f"Неизвестный или повторный компонент {name}")
                used.add(name)
    return data


def relocate(rows, name, zone, index, before=None):
    """Move a single slot, including between rows that can disappear."""
    result = {key: [row.copy() for row in rows[key]] for key in ZONES}
    if name == before:
        return result
    if index == len(result[zone]):
        result[zone].append([])
    target = result[zone][index]
    for group in result.values():
        for row in group:
            if name in row:
                row.remove(name)
    target.insert(len(target) if before is None else target.index(before), name)
    return {key: [row for row in group if row] for key, group in result.items()}


def save_preset(folder, name, src, widgets):
    layout(src, widgets)
    if not re.fullmatch(r"[\w-]{1,36}", name):
        raise ValueError("Имя пресета · до 36 букв, цифр, подчёркиваний или дефисов")
    with locked(folder):
        presets = plain_dir(plain_dir(folder / "ui") / "presets")
        with (presets / (name + ".toml")).open("x", encoding="utf-8") as out:
            out.write(src)


@dataclass
class Design:
    layout: dict
    behavior: dict
    keys: dict
    css: str


def parse(docs, widgets):
    rows = layout(docs["layout.toml"], widgets)
    behavior = tomllib.loads(docs["behavior.toml"])
    if (set(behavior) != {"order", "carousel", "new_tab"} or
            behavior["order"] not in ("mru", "linear") or
            type(behavior["carousel"]) is not bool or
            behavior["new_tab"] not in ("start", "home", "blank")):
        raise ValueError("Проверьте behavior.toml")
    keys = tomllib.loads(docs["keymap.toml"])
    if not all(isinstance(v, str) and IDENT.fullmatch(v) for v in keys.values()):
        raise ValueError("Неверная команда в keymap.toml")
    css = docs["theme.css"]
    if re.search(r"@import|url\s*\(|\\|\x00", re.sub(r"/\*.*?\*/", "", css, flags=re.S), re.I):
        raise ValueError("В теме разрешены только локальные стили без импортов, URL и экранирования")
    return Design(rows, behavior, keys, css)


def composition(folder, registry):
    path = folder / "composition.toml"
    if path.is_symlink() or not path.is_file():
        raise ValueError("Нужен обычный composition.toml")
    spec = tomllib.loads(path.read_text(encoding="utf-8"))
    if set(spec) != {"modules", "use", "widgets"} or set(spec["use"]) != {"manager", "center"}:
        raise ValueError("Проверьте composition.toml")
    modules = []
    for name, digest in spec["modules"].items():
        if not re.fullmatch(r"(components|scripts)/[a-zA-Z0-9_-]+\.py", name):
            raise ValueError(f"Неверное имя модуля {name}")
        src = folder / name
        if src.is_symlink() or src.parent.is_symlink() or not src.is_file():
            raise ValueError(f"Нужен обычный файл {name}")
        code = src.read_bytes()
        if hashlib.sha256(code).hexdigest() != digest:
            raise ValueError(f"Изменён SHA-256 {name}. Проверьте код и composition.toml.")
        modules.append((src, compile(code, str(src), "exec")))
    # Full local privileges. Run the exact bytes that the owner selected.
    for src, code in modules:
        scope = {"__file__": str(src), "__name__": "diyweb_" + src.stem}
        exec(code, scope)
        scope["register"](registry)
    for slot, factory in spec["widgets"].items():
        if slot not in WIDGETS:
            raise ValueError(f"Нет слота {slot}")
        registry.widgets[slot] = registry.widgets[factory]
    return spec["use"]
