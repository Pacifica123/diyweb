"""One WPEPlatform toplevel, one WebView per tab, one shared network session."""
from collections import deque
import signal
import sys
from urllib.parse import urlsplit
import gi

gi.require_version("WPEWebKit", "2.0")
gi.require_version("WPEPlatform", "2.0")
from gi.repository import GLib, WPEPlatform as P, WPEWebKit as WK

from config import xdg, checked_url, target
from previews import Previews

MAX_HISTORY_BYTES = 1024 * 1024
MAX_CLOSED = 8


def version():
    return WK.get_major_version(), WK.get_minor_version(), WK.get_micro_version()


def host(web):
    return urlsplit(web.get_uri() or "").hostname or "DIYWEB"


def label(web):
    return " ".join((web.get_title() or host(web)).split())[:160]


def safe_link(uri):
    try:
        checked_url(uri)
        return True
    except ValueError:
        return False


class Browser:
    def __init__(self, profile, gateway, headless=False):
        self.p = profile
        self.gateway = gateway
        self.loop = GLib.MainLoop()
        self.headless = headless
        self.panel = self.center = self.carousel = None
        self.exit_code = 0
        self.tabs = []
        self.closed = deque(maxlen=MAX_CLOSED)
        self.hooks = {}
        self.hover = None
        self.middle = False
        self.web = self.top = None
        self.previews = Previews(self)
        if version() < (2, 54, 0):
            raise RuntimeError("Нужен WPE WebKit ≥ 2.54 с WPEPlatform")
        if profile.ephemeral:
            self.session = WK.NetworkSession.new_ephemeral()
        else:
            self.session = WK.NetworkSession.new(str(xdg("DATA", ".local/share")),
                                                 str(xdg("CACHE", ".cache")))
        proxy = WK.NetworkProxySettings.new(gateway.url, None)
        self.session.set_proxy_settings(WK.NetworkProxyMode.CUSTOM, proxy)
        self.new_tab(load=False)

    @property
    def view(self):
        return self.web.get_wpe_view()

    def make_view(self):
        settings = WK.Settings(enable_webrtc=False, enable_media_stream=False,
                               javascript_can_open_windows_automatically=False)
        opts = dict(network_session=self.session, settings=settings)
        if self.top is None:
            web = WK.WebView(**opts)
            self.top = web.get_wpe_view().get_toplevel()
            if not self.headless:
                self.top.resize(1200, 800)
        else:
            display = self.web.get_display()
            prefs = display.get_settings()
            key = P.SETTING_CREATE_VIEWS_WITH_A_TOPLEVEL
            original = prefs.get_boolean(key)
            try:
                prefs.set_boolean(key, False, P.SettingsSource.APPLICATION)
                web = WK.WebView(display=display, **opts)
            finally:
                prefs.set_boolean(key, original, P.SettingsSource.APPLICATION)
            view = web.get_wpe_view()
            view.set_visible(False)
            if view.get_toplevel() is not None:
                view.set_toplevel(None)
        web.set_zoom_level(self.p.zoom)
        view = web.get_wpe_view()
        self.hooks[web] = [(obj, obj.connect(sig, fn)) for obj, sig, fn in [
            (view, "closed", self.quit), (view, "event", self.on_event),
            (web, "close", self.close_tab), (web, "notify::title", self.title),
            (web, "notify::uri", self.title), (web, "decide-policy", self.policy),
            (web, "mouse-target-changed", self.mouse_target),
            (web, "load-changed", self.loaded), (web, "load-failed", self.failed),
            (web, "web-process-terminated", self.crash), (web, "permission-request", self.deny)]]
        return web

    def new_tab(self, uri=None, background=False, load=True):
        self.cancel_cycle()
        web = self.make_view()
        self.tabs.append(web)
        if not background or not self.web:
            self.activate(web)
        if load:
            web.load_uri(uri or self.p.home)
        self.title()
        return web

    def activate(self, web):
        if web not in self.tabs or web == self.web:
            return
        if self.web:
            self.view.set_visible(False)
            self.view.set_toplevel(None)
        self.web = web
        self.hover = None
        self.middle = False
        if self.view.get_toplevel() != self.top:
            self.view.set_toplevel(self.top)
        self.view.set_visible(True)
        self.title()
        self.previews.schedule(web)

    def close_tab(self, web=None, remember=True):
        if web is None:
            web = self.web
        if web not in self.tabs:
            return
        self.cancel_cycle()
        idx = self.tabs.index(web)
        uri = web.get_uri()
        if remember and safe_link(uri):
            data = None
            try:
                blob = web.get_session_state().serialize()
                if blob.get_size() <= MAX_HISTORY_BYTES:
                    data = blob
            except (GLib.Error, ValueError, AttributeError):
                pass
            self.closed.append((idx, uri, data, web.get_zoom_level()))
        if len(self.tabs) == 1:
            self.quit()
            return
        if web == self.web:
            self.activate(self.tabs[idx + 1] if idx + 1 < len(self.tabs) else self.tabs[idx - 1])
        self.tabs.remove(web)
        if self.panel and self.panel.win.get_visible():
            self.panel.refresh()
        self.previews.drop(web)
        for obj, ident in self.hooks.pop(web):
            obj.disconnect(ident)
        web.stop_loading()
        self.title()

    def reopen(self):
        if not self.closed:
            return
        idx, uri, data, zoom = self.closed.pop()
        web = self.new_tab(load=False)
        self.tabs.insert(idx, self.tabs.pop())
        web.set_zoom_level(zoom)
        self.title()
        if data:
            try:
                state = WK.WebViewSessionState.new(data)
                web.restore_session_state(state)
                item = web.get_back_forward_list().get_current_item()
                if item and safe_link(item.get_uri()):
                    web.go_to_back_forward_list_item(item)
                    return
            except (GLib.Error, TypeError, ValueError):
                pass
        web.load_uri(uri)

    def title(self, web=None, *_):
        if not self.headless and self.web and (web is None or web == self.web):
            idx = self.tabs.index(self.web) + 1
            self.top.set_title(f"[{idx}/{len(self.tabs)}]  {host(self.web)}   ·   DIYWEB   /   Ctrl+L")

    def loaded(self, web, event):
        if event == WK.LoadEvent.STARTED:
            self.previews.drop(web)
            if web == self.web:
                self.hover = None
        elif event == WK.LoadEvent.FINISHED:
            self.previews.schedule(web)

    def quit(self, *_):
        self.cancel_cycle()
        self.previews.clear()
        self.loop.quit()
        return False

    def crash(self, web, reason):
        print("WPE завершил процесс страницы:", reason, file=sys.stderr)
        if len(self.tabs) == 1:
            self.exit_code = 1
        self.close_tab(web, remember=False)

    def failed(self, web, event, uri, error):
        if error.matches(WK.network_error_quark(), WK.NetworkError.CANCELLED):
            return True
        msg = ("SearXNG недоступен. Проверьте SearXNG в Control Center или запустите diyweb-search up" if uri == self.p.home
               else "Страница недоступна. Проверьте адрес, сеть, DoH и правила.")
        print(msg, file=sys.stderr)
        if not self.headless and web == self.web:
            def report():
                if web == self.web and not (self.center and self.center.win.get_visible()):
                    self.show_panel(msg, uri)
            GLib.idle_add(report)
        return False

    def deny(self, web, request):
        request.deny()
        return True

    def mouse_target(self, web, hit, mods):
        if web == self.web:
            self.hover = hit.get_link_uri() if hit.context_is_link() else None

    def policy(self, web, decision, kind):
        if kind not in (WK.PolicyDecisionType.NAVIGATION_ACTION, WK.PolicyDecisionType.NEW_WINDOW_ACTION):
            return False
        action = decision.get_navigation_action()
        uri = action.get_request().get_uri() or ""
        if uri.lower().startswith("diyweb:"):
            decision.ignore()
            return True
        middle = action.get_mouse_button() == 2
        if middle or kind == WK.PolicyDecisionType.NEW_WINDOW_ACTION:
            user = action.is_user_gesture()
            decision.ignore()
            if web == self.web and user and safe_link(uri):
                def open_link():
                    if web in self.tabs:
                        self.new_tab(uri, background=middle)
                GLib.idle_add(open_link)
            return True
        return False

    def zoom(self, step):
        z = self.web.get_zoom_level() + step if step else self.p.zoom
        self.web.set_zoom_level(max(0.5, min(3.0, round(z, 2))))

    def home(self):
        self.web.load_uri(self.p.home)

    def navigate(self, raw):
        if raw.strip().lower() in ("diyweb://config", "diyweb://config/"):
            self.show_center()
        else:
            self.web.load_uri(target(raw, self.p.home))

    def cancel_cycle(self):
        if self.carousel:
            self.carousel.finish(False)

    def cycle(self, step):
        if len(self.tabs) < 2:
            return
        if self.p.previews and not self.headless:
            if not self.carousel:
                from panel import Carousel
                self.carousel = Carousel(self)
            self.carousel.move(step)
        else:
            self.activate(self.tabs[(self.tabs.index(self.web) + step) % len(self.tabs)])

    def on_event(self, view, event):
        if view != self.view:
            return False
        kind = event.get_event_type()
        if kind == P.EventType.POINTER_LEAVE:
            self.hover = None
        if kind in (P.EventType.POINTER_DOWN, P.EventType.POINTER_UP) and event.pointer_button_get_button() == 2:
            if kind == P.EventType.POINTER_DOWN and safe_link(self.hover):
                self.middle = True
                self.new_tab(self.hover, background=True)
                return True
            if kind == P.EventType.POINTER_UP and self.middle:
                self.middle = False
                return True
        if kind not in (P.EventType.KEYBOARD_KEY_DOWN, P.EventType.KEYBOARD_KEY_UP):
            return False
        key = event.keyboard_get_keyval()
        if kind == P.EventType.KEYBOARD_KEY_UP:
            if self.carousel and key in (P.KEY_Control_L, P.KEY_Control_R):
                self.carousel.finish(True)
            return False
        mods = event.get_modifiers()
        shift = bool(mods & P.Modifiers.KEYBOARD_SHIFT)
        ctrl = bool(mods & P.Modifiers.KEYBOARD_CONTROL)
        if ctrl and key in (P.KEY_Tab, P.KEY_ISO_Left_Tab):
            self.cycle(-1 if shift or key == P.KEY_ISO_Left_Tab else 1)
            return True
        if self.carousel and self.carousel.selected is not None:
            return self.carousel.key(key)
        if ctrl:
            if ord("A") <= key <= ord("Z"):
                key += 32
            if key in (ord("t"), 0x06C5, 0x06E5):
                action = self.reopen if shift else self.new_tab
            elif ord("1") <= key <= ord("9"):
                idx = key - ord("1")
                if idx == 8:
                    idx = len(self.tabs) - 1
                if idx < len(self.tabs):
                    self.activate(self.tabs[idx])
                return True
            else:
                action = {ord("l"): self.show_panel, ord("r"): self.web.reload,
                          ord("q"): self.quit, ord("w"): self.close_tab,
                          ord(","): self.show_center, 0x06C2: self.show_center,
                          ord("+"): lambda: self.zoom(.1), ord("="): lambda: self.zoom(.1),
                          ord("-"): lambda: self.zoom(-.1), ord("0"): lambda: self.zoom(0),
                          0x06C4: self.show_panel, 0x06CB: self.web.reload,
                          0x06CA: self.quit, 0x06C3: self.close_tab}.get(key)
        elif mods & P.Modifiers.KEYBOARD_ALT:
            action = {P.KEY_Left: self.web.go_back, P.KEY_Right: self.web.go_forward,
                      P.KEY_Home: self.home}.get(key)
        else:
            action = {P.KEY_F5: self.web.reload, P.KEY_F6: self.show_panel,
                      P.KEY_Escape: self.web.stop_loading}.get(key)
        if not action:
            return False
        action()
        return True

    def show_panel(self, message="", uri=None):
        if not self.headless:
            if not self.panel:
                from panel import Panel
                self.panel = Panel(self)
            self.panel.show(message, uri)
        return False

    def show_center(self):
        if not self.headless:
            if not self.center:
                from center import Center
                self.center = Center(self)
            self.center.show()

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
