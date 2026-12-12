"""Per-user application deployment. install.sh bootstraps the system Python."""
import argparse
import fcntl
import hashlib
import http.client
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

SRC = Path(__file__).resolve().parents[1]
APP_FILES = (
    "diyweb", "searxng", "browser.py", "center.py", "config.py", "network.py",
    "panel.py", "prefs.py", "previews.py", "ui.py",
    "profiles.py", "diagnostics.py", "manager.py", "shortcuts.py", "workspaces.py",
    "model.py", "studio.py", "defaults/composition.toml",
    "defaults/ui/layout.toml", "defaults/ui/behavior.toml", "defaults/ui/theme.css",
    "defaults/ui/keymap.toml", "defaults/ui/presets/Classic.toml", "defaults/ui/presets/Compact.toml",
    "defaults/ui/presets/Vertical.toml", "defaults/ui/presets/Zen.toml",
    "defaults/config.toml", "defaults/allow.txt", "defaults/block.txt",
)
OWNED = "X-DIYWEB-Managed=true"
LOCAL = "http://127.0.0.1:8888"
REV = re.compile(r"rev-[a-f0-9]{24}")


def xdg(kind, fallback):
    path = Path(os.environ.get(f"XDG_{kind}_HOME", ""))
    return path if path.is_absolute() else Path.home() / fallback


def run(*cmd):
    subprocess.run(cmd, check=True)


def ready():
    conn = http.client.HTTPConnection("127.0.0.1", 8888, timeout=2)
    try:
        conn.request("GET", "/")
        reply = conn.getresponse()
        return reply.status == 200 and b'name="q"' in reply.read(512 * 1024)
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def docker_ok():
    try:
        return subprocess.run(["docker", "info"], timeout=10, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0
    except subprocess.TimeoutExpired:
        raise RuntimeError("Docker не ответил за 10 секунд.") from None


def search(app, deps):
    root = xdg("CONFIG", ".config") / "diyweb"
    cfg = root / "config.toml"
    if (root / "global.toml").is_file():
        options = tomllib.loads((root / "global.toml").read_text(encoding="utf-8"))
        uid = options.get("default", "personal")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", uid):
            raise ValueError("Проверьте default в global.toml")
        cfg = root / "profiles" / uid / "config.toml"
    base = tomllib.loads(cfg.read_text(encoding="utf-8"))["search"]["base"].rstrip("/")
    if base != LOCAL:
        print("Используется свой SearXNG. Локальный контейнер пропущен.")
        return
    if ready():
        print("SearXNG уже доступен на 127.0.0.1:8888.")
        return
    missing = [pkg for pkg in ("docker", "curl") if not shutil.which(pkg)]
    if missing:
        if not deps or not shutil.which("pacman"):
            raise RuntimeError("Для локального поиска нужны " + ", ".join(missing))
        run("sudo", "pacman", "-S", "--needed", *missing)
    helper = app / "searxng"
    if not docker_ok():
        if not deps or os.getenv("DOCKER_HOST") or os.getenv("DOCKER_CONTEXT"):
            raise RuntimeError("Выбранный Docker недоступен. Проверьте docker info.")
        ctx = subprocess.check_output(["docker", "context", "show"], text=True).strip()
        if ctx != "default":
            raise RuntimeError(f"Недоступен Docker-контекст {ctx}. Проверьте docker info.")
        if subprocess.run(["systemctl", "is-active", "--quiet", "docker"]).returncode:
            print("Запускаю системный Docker.", flush=True)
            run("sudo", "systemctl", "start", "docker")
        if not docker_ok():
            print("Для доступа к системному Docker нужен sudo. Группы пользователя сохраняются.", flush=True)
            run(helper, "--system", "up")
            return
    run(helper, "up")


def fingerprint(folder):
    digest = hashlib.sha256()
    for name in APP_FILES:
        path = folder / name
        if not path.is_file() or path.is_symlink():
            raise RuntimeError(f"Нужен обычный файл {path}")
        digest.update(name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return "rev-" + digest.hexdigest()[:24]


def stage_app(dst):
    for name in APP_FILES:
        path = dst / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SRC / name, path)
        path.chmod(0o755 if name in ("diyweb", "searxng") else 0o644)
        if name.endswith(".py") or name == "diyweb":
            compile(path.read_bytes(), name, "exec")
    run("bash", "-n", dst / "searxng")


def desktop_text(exe):
    # Exec has two escaping layers: desktop strings and quoted arguments.
    path = str(exe)
    if any(c in path for c in "\r\n\t"):
        raise RuntimeError("Каталог HOME содержит управляющие символы.")
    arg = "".join("\\" + c if c in '\\`"$' else c for c in path)
    arg = arg.replace("\\", "\\\\").replace("%", "%%")
    return f"""[Desktop Entry]
Type=Application
Name=DIYWEB
GenericName=Web Browser
GenericName[ru]=Веб-браузер
Exec="{arg}" -- %u
Icon=web-browser
Terminal=false
Categories=Network;WebBrowser;
MimeType=x-scheme-handler/http;x-scheme-handler/https;
{OWNED}
"""


def check_paths(root, links, desktop):
    for link, dest in links.items():
        if os.path.lexists(link) and (not link.is_symlink() or link.readlink() != dest):
            raise RuntimeError(f"Путь уже занят посторонним файлом: {link}")
    if os.path.lexists(desktop) and (desktop.is_symlink() or not desktop.is_file() or
                                    OWNED not in desktop.read_text(encoding="utf-8").splitlines()):
        raise RuntimeError(f"Существующий ярлык не принадлежит DIYWEB: {desktop}")
    current = root / "current"
    if os.path.lexists(current):
        if not current.is_symlink() or not REV.fullmatch(os.readlink(current)):
            raise RuntimeError(f"Посторонний путь {current}")
        return current.readlink().name
    return None


def publish(root, rev, links, desk, entry):
    # All public paths are stable. The final symlink swap selects the new code.
    created = []
    old_entry = desk.read_bytes() if desk.exists() else None
    changed = old_entry != entry.read_bytes()
    try:
        for path, target in links.items():
            if not path.is_symlink():
                path.symlink_to(target)
                created.append(path)
        if changed:
            os.replace(entry, desk)
        if not (root / "current").is_symlink() or os.readlink(root / "current") != rev:
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                new = Path(tmp) / "link"
                new.symlink_to(rev)
                os.replace(new, root / "current")
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        if changed and not entry.exists():
            if old_entry is None:
                desk.unlink(missing_ok=True)
            else:
                desk.write_bytes(old_entry)
        raise


def prune(root, keep):
    # Never remove a modified copy, a symlink, or a directory with extra files.
    for path in root.glob("rev-*"):
        if path.name in keep or path.is_symlink() or not REV.fullmatch(path.name):
            continue
        try:
            if (not (path / "defaults").is_symlink() and
                    {str(f.relative_to(path)) for f in path.rglob("*")} == {*APP_FILES, "defaults", "defaults/ui", "defaults/ui/presets"}
                    and fingerprint(path) == path.name):
                shutil.rmtree(path)
        except (OSError, RuntimeError) as err:
            print(f"Пропускаю очистку {path}: {err}", file=sys.stderr)


def install(args):
    data = xdg("DATA", ".local/share")
    root = data / "diyweb-app"
    bin_dir = Path.home() / ".local/bin"
    desk = data / "applications/diyweb.desktop"
    exe = bin_dir / "diyweb"
    links = {exe: root / "current/diyweb", bin_dir / "diyweb-search": root / "current/searxng"}
    for folder in (root, bin_dir, desk.parent):
        folder.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Установка DIYWEB уже выполняется.") from None
        old = check_paths(root, links, desk)
        rev = fingerprint(SRC)
        dest = root / rev
        exists = os.path.lexists(dest)
        if exists and (dest.is_symlink() or fingerprint(dest) != rev):
            raise RuntimeError(f"Установленная копия изменена вручную: {dest}")
        with tempfile.TemporaryDirectory(dir=root) as tmp, tempfile.TemporaryDirectory(dir=desk.parent) as menu:
            app = dest if exists else Path(tmp) / "app"
            if not exists:
                stage_app(app)
                if fingerprint(app) != rev:
                    raise RuntimeError("Исходники изменились во время копирования. Повторите запуск.")
            entry = Path(menu) / desk.name
            entry.write_text(desktop_text(exe), encoding="utf-8")
            if shutil.which("desktop-file-validate"):
                run("desktop-file-validate", entry)
            if args.log_dir is not None:
                run(app / "diyweb", "--set-log-dir", args.log_dir)
            elif args.no_logs:
                run(app / "diyweb", "--logs", "off")
            run(app / "diyweb", "--doctor")
            if not args.no_search:
                search(app, not args.no_deps)
            if not exists:
                app.rename(dest)
            publish(root, rev, links, desk, entry)
        if old != rev:
            prune(root, {rev, old})
        status = "установлен" if not old else "обновлён" if old != rev else "уже актуален"
        print(f"DIYWEB {status} · {rev[4:12]} · {exe}", flush=True)
        if str(bin_dir) not in os.environ.get("PATH", "").split(os.pathsep):
            print(f"{bin_dir} вне PATH. Используйте меню приложений или полный путь.", flush=True)
    return exe


def main():
    parser = argparse.ArgumentParser()
    for opt in ("deps", "search", "launch"):
        parser.add_argument("--no-" + opt, action="store_true")
    logs = parser.add_mutually_exclusive_group()
    logs.add_argument("--log-dir")
    logs.add_argument("--no-logs", action="store_true")
    args = parser.parse_args()
    if not os.getuid():
        raise RuntimeError("Запуск от root не поддерживается.")
    exe = install(args)
    if not args.no_launch:
        if os.getenv("WAYLAND_DISPLAY") or os.getenv("DISPLAY"):
            os.execv(exe, [str(exe)])
        print("Нет графического дисплея. Запустите DIYWEB из меню графического сеанса.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError, SyntaxError, ValueError, KeyError) as exc:
        sys.exit(f"DIYWEB · {exc}")
