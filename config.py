"""DIYWEB — профиль, доменные правила и разбор адресной строки."""
import ipaddress
import os
from pathlib import Path
import re
import tomllib
from urllib.parse import urlsplit, urlencode

DEFAULTS = Path(__file__).resolve().parent / "defaults"


def xdg(kind, fallback):
    path = Path(os.environ.get("XDG_" + kind + "_HOME", ""))
    return (path if path.is_absolute() else Path.home() / fallback) / "diyweb"


def init(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in ("config.toml", "block.txt", "allow.txt"):
        try:
            with (folder / name).open("xb") as out:
                out.write((DEFAULTS / name).read_bytes())
        except FileExistsError:
            pass


def canonical(host):
    if not host or "%" in host:
        raise ValueError("Недопустимый хост")
    host = host.removesuffix(".").lower()
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    host = host.encode("idna").decode("ascii")
    if len(host) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", s)
                                  for s in host.split(".")):
        raise ValueError("Неверное имя домена")
    return host


def read_rules(path):
    rules = set()
    for i, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        name = line.partition("#")[0].strip()
        if name:
            try:
                rules.add(canonical(name))
            except ValueError as exc:
                raise ValueError(f"{path}:{i} — нужен один домен без маски") from exc
    return rules


class Rules:
    def __init__(self, folder):
        self.block = read_rules(folder / "block.txt")
        self.allow = read_rules(folder / "allow.txt")

    def denied(self, host):
        name = canonical(host)
        try:
            ipaddress.ip_address(name)
            parents = {name}
        except ValueError:
            parts = name.split(".")
            parents = {".".join(parts[i:]) for i in range(len(parts))}
        return self.allow.isdisjoint(parents) and not self.block.isdisjoint(parents)


def checked_url(raw):
    if not isinstance(raw, str) or "\\" in raw or re.search(r"[\s\x00-\x1f]", raw):
        raise ValueError("Некорректный URL")
    u = urlsplit(raw)
    if u.scheme not in ("http", "https") or not u.hostname or u.username is not None or u.port == 0:
        raise ValueError("Допустимы только HTTP(S) без логина и пароля")
    canonical(u.hostname)
    return u


def target(raw, home):
    value = raw.strip()
    if not value:
        return home
    if value.startswith("?"):
        value = value[1:].strip()
    elif re.match(r"(?i)^https?://", value):
        checked_url(value)
        return value
    elif not any(c.isspace() for c in value):
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", value) and not re.match(
                r"^[^/:]+:\d+(?:[/?#]|$)", value):
            raise ValueError("Поддерживаются только http:// и https://")
        if re.search(r"[.:]", re.split(r"[/#?]", value)[0]) or value == "localhost":
            address = ("http://" if re.match(r"^(localhost|127\.0\.0\.1|\[::1\])[:/]", value)
                       else "https://") + value
            checked_url(address)
            return address
    return home + "search?" + urlencode({"q": value})


class Profile:
    def __init__(self, folder):
        self.folder = folder
        with (folder / "config.toml").open("rb") as f:
            cfg = tomllib.load(f)
        self.home = cfg["search"]["base"].rstrip("/") + "/"
        u = checked_url(self.home)
        if u.query or u.fragment or (u.scheme == "http" and u.hostname not in ("127.0.0.1", "::1")):
            raise ValueError("search.base — HTTPS или локальный HTTP по IP, без параметров")
        self.home_host = canonical(u.hostname)
        self.home_port = u.port or (443 if u.scheme == "https" else 80)
        self.doh = checked_url(cfg["dns"]["url"])
        if self.doh.scheme != "https" or self.doh.fragment:
            raise ValueError("dns.url — только HTTPS без фрагмента")
        self.ip = str(ipaddress.ip_address(cfg["dns"]["ip"]))
        self.ipv6 = cfg["dns"]["ipv6"]
        self.ephemeral = cfg["browser"]["ephemeral"]
        self.previews = cfg["browser"].get("previews", False)
        if type(self.previews) is not bool:
            raise ValueError("browser.previews должен быть true или false")
        self.zoom = cfg["browser"]["zoom"]
        if type(self.ipv6) is not bool or type(self.ephemeral) is not bool:
            raise ValueError("ipv6 и ephemeral должны быть true или false")
        if type(self.zoom) not in (int, float) or not 0.5 <= self.zoom <= 3:
            raise ValueError("zoom вне диапазона 0.5–3")
        self.rules = Rules(folder)
