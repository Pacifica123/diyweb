"""Explicit workspace snapshots. Only ordinary HTTP(S) tabs, no session blobs."""
import json

import tomllib

from config import checked_url, xdg
from profiles import private, slug, write_atomic

MAX_TABS = 100


def folder(uid):
    return private(private(xdg("DATA", ".local/share") / "workspaces") / slug(uid))


def save(uid, name, state):
    urls = []
    active = 0
    for tab in state.tabs:
        try:
            checked_url(tab.uri)
        except ValueError:
            continue
        if tab.id == state.active:
            active = len(urls)
        urls.append(tab.uri)
    if not 1 <= len(urls) <= MAX_TABS:
        raise ValueError(f"Нужно от 1 до {MAX_TABS} вкладок HTTP(S)")
    body = f"active = {active}\nurls = {json.dumps(urls, ensure_ascii=False)}\n"
    if len(body.encode()) > 512 * 1024:
        raise ValueError("Слишком большой список адресов")
    path = folder(uid) / (slug(name) + ".toml")
    if path.exists() or path.is_symlink():
        raise ValueError("Имя уже занято. Выберите другое.")
    write_atomic(path, body)
    return len(urls)


def load(uid, name):
    path = folder(uid) / (slug(name) + ".toml")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 512 * 1024:
        raise ValueError("Проверьте файл пространства")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    urls, active = data["urls"], data["active"]
    if (not isinstance(urls, list) or not 1 <= len(urls) <= MAX_TABS
            or type(active) is not int or not 0 <= active < len(urls)):
        raise ValueError("Некорректное пространство")
    for uri in urls:
        checked_url(uri)
    return urls, active
