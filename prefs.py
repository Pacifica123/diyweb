"""Edit existing profiles without replacing unrelated keys or comments."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
import tomllib

from config import Profile

FILES = ("config.toml", "block.txt", "allow.txt")
KEYS = ("search.base", "dns.url", "dns.ip", "dns.ipv6",
        "browser.ephemeral", "browser.zoom", "browser.previews")


def read_profile(folder):
    return {name: (folder / name).read_bytes() for name in FILES}


def edit_toml(blob, fields):
    """Modify scalar keys in ordinary TOML tables. Verify the full round trip."""
    src = blob.decode("utf-8")
    cfg = tomllib.loads(src)
    changes = {}
    for key, val in fields.items():
        if key not in KEYS:
            raise ValueError(f"Неизвестный параметр {key}")
        group, name = key.split(".")
        if cfg[group].get(name) != val:
            cfg[group][name] = val
            changes[key] = json.dumps(val, ensure_ascii=False, allow_nan=False)
    group = ""
    lines = []
    for line in src.splitlines(keepends=True):
        header = re.match(r"^\s*\[([a-z]+)\]\s*(?:#.*)?$", line)
        if header:
            group = header[1]
        elif line.lstrip().startswith("["):
            group = ""
        match = re.fullmatch(r'''(\s*([a-z0-9_]+)\s*=\s*)(?:"(?:\\.|[^"\\])*"|'[^']*'|[^#\s]+)([ \t]*(?:#[^\r\n]*)?\r?\n?)''', line)
        if match and (key := f"{group}.{match[2]}") in changes:
            line = match[1] + changes.pop(key) + match[3]
        lines.append(line)
    if "browser.previews" in changes:
        for i, line in enumerate(lines):
            if re.match(r"^\s*\[browser\]\s*(?:#.*)?$", line):
                lines.insert(i + 1, "previews = " + changes.pop("browser.previews") + "\n")
                break
    result = "".join(lines)
    if changes or tomllib.loads(result) != cfg:
        raise ValueError("Нестандартная разметка TOML. Отредактируйте config.toml вручную.")
    return result.encode("utf-8")


@contextmanager
def locked(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def save(folder, original, fields, block, allow):
    """Validate all files before atomic individual replacements; roll back I/O errors."""
    new = {"config.toml": edit_toml(original["config.toml"], fields),
           "block.txt": block.encode(), "allow.txt": allow.encode()}
    with locked(folder), tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp)
        for name in FILES:
            (stage / name).write_bytes(new[name])
            (stage / name).chmod(0o600)
        profile = Profile(stage)
        profile.folder = folder
        if original != read_profile(folder):
            raise ValueError("Профиль изменён извне. Перечитайте файлы перед сохранением.")
        changed = [name for name in FILES if new[name] != original[name]]
        for name in changed:
            if (folder / name).is_symlink():
                raise ValueError(f"Символическая ссылка {name}. Измените файл вручную.")
            os.link(folder / name, stage / (name + ".old"))
        done = []
        try:
            for name in changed:
                os.replace(stage / name, folder / name)
                done.append(name)
        except OSError:
            for name in reversed(done):
                os.replace(stage / (name + ".old"), folder / name)
            raise
        return profile, new
