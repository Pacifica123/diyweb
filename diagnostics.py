"""Only structured local events. Never store stderr, URLs, exception text or user input."""
import datetime
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys

from prefs import locked
from profiles import private

LIMIT = 256 * 1024
EVENTS = frozenset(("start", "exit", "error", "ui_fallback", "media_disabled", "media_ready",
                    "gateway_stopped", "web_crash", "web_memory", "web_killed", "load_failed",
                    "page_retry", "doctor", "missing_audio_output", "missing_h264", "missing_aac"))


def documents():
    try:
        path = subprocess.check_output(["xdg-user-dir", "DOCUMENTS"], timeout=2,
                                       stderr=subprocess.DEVNULL, text=True).strip()
        if path and Path(path).is_absolute() and Path(path) != Path.home():
            return Path(path)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        pass
    local = Path.home() / "Документы"
    return local if local.is_dir() else Path.home() / "Documents"


def directory(value=""):
    if not value:
        return documents() / "diywebLogs"
    path = Path(value).expanduser()
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Для журнала нужен абсолютный путь к отдельному каталогу")
    return path


def prepare(path):
    if any(item.is_symlink() for item in (path, *path.parents)):
        raise ValueError("Ссылка в пути журнала")
    private(path)
    if path.stat().st_mode & 0o077:
        raise ValueError("Выберите отдельный каталог для журнала с правами 0700")
    return path


def checked_file(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1 or info.st_mode & 0o077):
        raise ValueError("Недопустимый файл журнала")
    return True


class Log:
    def __init__(self, path=None):
        self.path = path
        self.session = secrets.token_hex(4)
        self.warned = False

    def emit(self, event):
        if self.path is None or event not in EVENTS:
            return
        now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        line = json.dumps(dict(time=now, run=self.session, event=event), separators=(",", ":")) + "\n"
        try:
            with locked(prepare(self.path)):
                files = [self.path / f"diyweb{suffix}.jsonl" for suffix in ("", ".1", ".2")]
                exists = [checked_file(path) for path in files]
                if exists[0] and files[0].stat().st_size + len(line) > LIMIT:
                    if exists[1]:
                        os.replace(files[1], files[2])
                    os.replace(files[0], files[1])
                flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK
                fd = os.open(files[0], flags, 0o600)
                try:
                    info = os.fstat(fd)
                    if (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                            and info.st_nlink == 1 and not info.st_mode & 0o077):
                        os.write(fd, line.encode())
                finally:
                    os.close(fd)
        except (ValueError, OSError):
            if not self.warned:
                print("DIYWEB · запись журнала недоступна. Проверьте путь и права 0700.", file=sys.stderr)
                self.warned = True


def available(element):
    try:
        result = subprocess.run(["gst-inspect-1.0", "--exists", element], timeout=6,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def media_check(log, verbose=False):
    ready = available("autoaudiosink")
    log.emit("media_ready" if ready else "media_disabled")
    if not ready:
        print("Нет autoaudiosink или gst-inspect-1.0. Медиа отключены. Запустите sh install.sh "
              "и проверьте gst-inspect-1.0 autoaudiosink.", file=sys.stderr)
    if verbose:
        print("GStreamer · autoaudiosink", "OK" if ready else "FAIL")
        for label, event, candidates in (
            ("Аудиовыход", "missing_audio_output", ("pulsesink", "pipewiresink", "alsasink")),
            ("H.264", "missing_h264", ("avdec_h264", "openh264dec", "vah264dec")),
            ("AAC", "missing_aac", ("avdec_aac", "faad"))):
            found = next((name for name in candidates if available(name)), None)
            print(label, found or "не обнаружен среди проверенных")
            if not found:
                log.emit(event)
    return ready
