"""One WPEPlatform window. Native navigation panel is separate from site DOM."""
import signal
import sys
import gi

gi.require_version("WPEWebKit", "2.0")
gi.require_version("WPEPlatform", "2.0")
from gi.repository import GLib, WPEPlatform as P, WPEWebKit as WK

from config import xdg, checked_url


def version():
    return WK.get_major_version(), WK.get_minor_version(), WK.get_micro_version()


class Browser:
    def __init__(self, profile, gateway, headless=False):
        self.p = profile
        self.gateway = gateway
        self.loop = GLib.MainLoop()
        self.headless = headless
        self.panel = None
        self.exit_code = 0
        if version() < (2, 54, 0):
            raise RuntimeError("Нужен WPE WebKit ≥ 2.54 с WPEPlatform")
        if profile.ephemeral:
            session = WK.NetworkSession.new_ephemeral()
        else:
            session = WK.NetworkSession.new(str(xdg("DATA", ".local/share")),
                                            str(xdg("CACHE", ".cache")))
        proxy = WK.NetworkProxySettings.new(gateway.url, None)
        session.set_proxy_settings(WK.NetworkProxyMode.CUSTOM, proxy)
        settings = WK.Settings(enable_webrtc=False, enable_media_stream=False,
                               javascript_can_open_windows_automatically=False)
        self.web = WK.WebView(network_session=session, settings=settings)
        self.web.set_zoom_level(profile.zoom)
        self.view = self.web.get_wpe_view()
        self.top = self.view.get_toplevel()
        if not headless:
            self.top.resize(1200, 800)
            self.title()
        self.view.connect("closed", self.quit)
        self.view.connect("event", self.on_event)
        self.web.connect("close", self.quit)
        self.web.connect("notify::title", self.title)
        self.web.connect("notify::uri", self.title)
        self.web.connect("decide-policy", self.policy)
        self.web.connect("load-failed", self.failed)
        self.web.connect("web-process-terminated", self.crash)
        self.web.connect("permission-request", self.deny)

    def title(self, *_):
        if not self.headless:
            from urllib.parse import urlsplit
            host = urlsplit(self.web.get_uri() or "").hostname or "DIYWEB"
            self.top.set_title(f"{host}   ·   DIYWEB   /   Ctrl+L")

    def quit(self, *_):
        self.loop.quit()
        return False

    def crash(self, web, reason):
        print("WPE завершил процесс страницы:", reason, file=sys.stderr)
        self.exit_code = 1
        self.quit()

    def failed(self, web, event, uri, error):
        if error.matches(WK.network_error_quark(), WK.NetworkError.CANCELLED):
            return True
        msg = ("SearXNG недоступен. Проверьте ./searxng up" if uri == self.p.home
               else "Страница недоступна. Проверьте адрес, сеть, DoH и правила.")
        print(msg, file=sys.stderr)
        if not self.headless:
            GLib.idle_add(self.show_panel, msg, uri)
        return False

    def deny(self, web, request):
        request.deny()
        return True

    def policy(self, web, decision, kind):
        if kind == WK.PolicyDecisionType.NEW_WINDOW_ACTION:
            action = decision.get_navigation_action()
            uri = action.get_request().get_uri()
            gesture = action.is_user_gesture()
            decision.ignore()
            if gesture:
                try:
                    checked_url(uri)
                except ValueError:
                    return True
                GLib.idle_add(web.load_uri, uri)
            return True
        return False

    def zoom(self, step):
        z = self.web.get_zoom_level() + step if step else self.p.zoom
        self.web.set_zoom_level(max(0.5, min(3.0, round(z, 2))))

    def home(self):
        self.web.load_uri(self.p.home)

    def on_event(self, view, event):
        if event.get_event_type() != P.EventType.KEYBOARD_KEY_DOWN:
            return False
        key = event.keyboard_get_keyval()
        mods = event.get_modifiers()
        # XKB keysyms. F6 also works with a non-Latin layout.
        if mods & P.Modifiers.KEYBOARD_CONTROL:
            action = {ord("l"): self.show_panel, ord("r"): self.web.reload,
                      ord("q"): self.quit, ord("w"): self.quit,
                      ord("+"): lambda: self.zoom(.1), ord("="): lambda: self.zoom(.1),
                      ord("-"): lambda: self.zoom(-.1), ord("0"): lambda: self.zoom(0),
                      0x06C4: self.show_panel, 0x06CB: self.web.reload,
                      0x06CA: self.quit}.get(key)
        elif mods & P.Modifiers.KEYBOARD_ALT:
            action = {0xff51: self.web.go_back, 0xff53: self.web.go_forward,
                      0xff50: self.home}.get(key)
        else:
            action = {0xffc2: self.web.reload, 0xffc3: self.show_panel,
                      0xff1b: self.web.stop_loading}.get(key)
        if not action:
            return False
        action()
        return True

    def show_panel(self, message="", uri=None):
        if self.headless:
            return False
        if not self.panel:
            from panel import Panel
            self.panel = Panel(self)
        self.panel.show(message, uri)
        return False

    def run(self, uri):
        def check_gateway():
            if self.gateway.thread.is_alive():
                return True
            print("Локальный прокси остановлен, закрываю сеанс.", file=sys.stderr)
            self.exit_code = 1
            return self.quit()
        GLib.timeout_add_seconds(1, check_gateway)
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self.quit)
        self.web.load_uri(uri)
        self.loop.run()
        self.web.stop_loading()
        return self.exit_code
