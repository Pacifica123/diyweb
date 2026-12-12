"""One GTK window, tab manager and WebKitGTK adapter. Private WebViews stay here."""
from collections import deque
from functools import partial
import signal
import sys
from urllib.parse import urlsplit
import gi

gi.require_version("WebKit2", "4.1")
from ui import Gtk, Gdk, GLib, style, text, box, add
from gi.repository import WebKit2 as WK
from config import DEFAULTS, checked_url, target, xdg
from model import Registry, Port, State, Tab
from panel import Shell, standard
from previews import Previews
from diagnostics import Log
import studio


def version():
    return WK.get_major_version(), WK.get_minor_version(), WK.get_micro_version()


def safe_link(uri):
    try:
        checked_url(uri)
        return True
    except ValueError:
        return False


def context(profile, gateway):
    if profile.ephemeral:
        data = WK.WebsiteDataManager.new_ephemeral()
    else:
        # Select persistent cookies before the first WebView exists.
        data = WK.WebsiteDataManager(base_data_directory=str(profile.data_dir),
                                     base_cache_directory=str(profile.cache_dir))
        data.get_cookie_manager().set_persistent_storage(str(profile.data_dir / "cookies.sqlite"),
                                                         WK.CookiePersistentStorage.SQLITE)
    proxy = WK.NetworkProxySettings.new(gateway.url, None)
    data.set_network_proxy_settings(WK.NetworkProxyMode.CUSTOM, proxy)
    ctx = WK.WebContext.new_with_website_data_manager(data)
    ctx.set_sandbox_enabled(True)
    if not ctx.get_sandbox_enabled():
        raise RuntimeError("WebKitGTK не включил песочницу страниц")
    return ctx


class Browser:
    def __init__(self, profile, gateway, safe=False):
        self.p, self.gateway = profile, gateway
        self.log = getattr(profile, "log", Log())
        self.media = getattr(profile, "media", True)
        self.profiles = None
        self.dead = set()
        self.last_uri = {}
        self.loop = GLib.MainLoop()
        self.exit_code = 0
        self.closed = deque(maxlen=8)
        self.previews = Previews(self)
        self.ctx = context(profile, gateway)
        self.warning = ""
        self.center = self.shell = None
        try:
            self.bootstrap(safe)
        except Exception as exc:
            if safe:
                raise
            if self.shell:
                self.shell.win.destroy()
            self.previews.clear()
            self.warning = f"Ошибка UI · {exc} · загружены заводские настройки. См. --reset-ui"
            self.log.emit("ui_fallback")
            print(self.warning, file=sys.stderr)
            self.bootstrap(True)

    def bootstrap(self, safe):
        from center import Center, Settings
        self.safe = safe
        reg = self.registry = Registry()
        standard(reg)
        reg.centers["standard"] = Center
        folder = DEFAULTS if safe else self.p.folder
        if not safe:
            studio.ensure(folder)
        use = studio.composition(folder, reg)
        self.manager = reg.managers[use["manager"]]()
        self.center_factory = reg.centers[use["center"]]
        self.pages = Gtk.Stack()
        self.pages.set_homogeneous(False)
        self.views = {}
        self.starts = {}
        self.shell = None
        self.settings = Settings(self.p, self.previews, self.apply_design, reg, safe)
        self.design = self.settings.design(self.settings.applied)
        actions = {
            "new": self.new_tab, "close": self.close_tab, "focus": self.activate,
            "reopen": self.reopen, "next": partial(self.cycle, 1),
            "previous": partial(self.cycle, -1), "commit": self.commit, "cancel": self.cancel,
            "back": lambda: self.web.go_back(), "forward": lambda: self.web.go_forward(),
            "reload": self.reload, "home": lambda: self.load(self.p.home),
            "navigate": self.navigate, "stop": self.stop, "quit": self.quit,
            "address": lambda: self.shell.focus(), "center": self.show_center,
            "stats": lambda: self.gateway.resolver.stats.copy(),
            "refresh.shot": lambda: self.previews.schedule(self.web),
            "shot": lambda uid: self.previews.cache.get(self.views.get(uid)),
            "zoom.in": partial(self.zoom, .1), "zoom.out": partial(self.zoom, -.1),
            "zoom.reset": partial(self.zoom, 0)
        }
        if hasattr(self.p, "catalog"):
            actions["profiles"] = self.show_profiles
        actions.update({f"tab.{i}": partial(self.by_number, i) for i in range(1, 10)})
        self.port = Port(actions, self.snapshot)
        for name, fn in reg.actions.items():
            if name in actions:
                raise ValueError(f"Команда занята · {name}")
            actions[name] = partial(fn, self.port)
        self.new_tab(load=False)
        self.shell = Shell(self.port, reg.widgets, self.pages)
        if hasattr(self.p, "name"):
            self.shell.profile_name = "  /  " + self.p.name
        self.apply_design(self.design)

    def apply_design(self, design):
        self.shell.render(design)
        self.design = design
        self.port.publish()

    @property
    def web(self):
        return self.views[self.manager.active]

    def snapshot(self):
        tabs = []
        for uid in self.manager.ids:
            web = self.views[uid]
            uri = self.last_uri.get(uid, "") if uid in self.dead else web.get_uri() or ""
            title = web.get_title() or ("SearXNG" if uid in self.starts else "Новая вкладка")
            if uri and not web.get_title() and safe_link(uri):
                title = urlsplit(uri).hostname
            if uid in self.dead:
                title = "Сбой страницы"
            tabs.append(Tab(uid, " ".join(title.split())[:160], uri))
        return State(tuple(tabs), self.manager.active, self.manager.selected, self.manager.sequence,
                     self.web.can_go_back(), self.web.can_go_forward())

    def changed(self, web, *_):
        for uid, view in self.views.items():
            if web == view:
                # WebKit clears its URI before web-process-terminated is emitted.
                if web.get_uri():
                    self.last_uri[uid] = web.get_uri()
                self.port.publish()
                return

    def make_view(self, uid):
        settings = WK.Settings(enable_webrtc=False, enable_media_stream=False,
                               javascript_can_open_windows_automatically=False)
        settings.set_enable_media(self.media)
        web = WK.WebView(web_context=self.ctx, settings=settings)
        web.set_zoom_level(self.p.zoom)
        web.set_background_color(Gdk.RGBA(.11, .14, .17, 1))
        for sig, fn in (("close", lambda *_: self.close_tab(uid)),
                        ("notify::title", self.changed), ("notify::uri", self.changed),
                        ("decide-policy", self.policy), ("load-changed", self.loaded),
                        ("load-failed", self.failed), ("web-process-terminated", self.crash),
                        ("permission-request", self.deny)):
            web.connect(sig, fn)
        return web

    def start_page(self, uid):
        page = style(box(True, 0), "start")
        col = box(True, 18, 18)
        col.set_halign(Gtk.Align.CENTER)
        col.set_valign(Gtk.Align.CENTER)
        add(page, col, True)
        title = add(col, text("SearXNG", "hero"))
        title.set_xalign(.5)
        entry = add(col, Gtk.Entry(placeholder_text="Поисковый запрос", width_chars=56))
        entry.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, "edit-find-symbolic")
        entry.connect("activate", lambda obj: self.port.send("navigate", "? " + obj.get_text()))
        entry.connect("icon-release", lambda obj, *_: obj.activate())
        self.starts[uid] = page
        self.pages.add_named(page, "start-" + str(uid))
        page.show_all()

    def new_tab(self, uri=None, background=False, load=True, index=None):
        uid = self.manager.add(background, index)
        web = self.views[uid] = self.make_view(uid)
        self.pages.add_named(web, str(uid))
        web.show()
        if load:
            self.initial(uri, uid)
        self.sync(not background)
        return web

    def initial(self, uri, uid):
        mode = self.design.behavior["new_tab"]
        if not uri and mode == "start":
            self.start_page(uid)
        else:
            self.views[uid].load_uri(uri or ("about:blank" if mode == "blank" else self.p.home))

    def load(self, uri):
        start = self.starts.pop(self.manager.active, None)
        if start:
            start.destroy()
        self.web.load_uri(uri)
        self.sync()

    def navigate(self, raw):
        if raw.strip().lower() in ("diyweb://config", "diyweb://config/"):
            self.show_center()
        else:
            self.load(target(raw, self.p.home))

    def sync(self, focus=True):
        page = self.starts.get(self.manager.active, self.web)
        self.pages.set_visible_child(page)
        if focus:
            if self.shell:
                self.shell.quick.hide()
            if page == self.web:
                self.web.grab_focus()
            else:
                page.child_focus(Gtk.DirectionType.TAB_FORWARD)
        self.port.publish()
        if self.manager.active not in self.dead:
            self.previews.schedule(self.web)

    def reload(self):
        if self.manager.active in self.dead:
            uri = self.last_uri.get(self.manager.active)
            if safe_link(uri):
                self.log.emit("page_retry")
                self.load(uri)
        else:
            self.web.reload()

    def stop(self):
        if self.shell.win.get_focus() == self.web and self.manager.active not in self.dead:
            self.web.stop_loading()
        self.sync()

    def activate(self, uid):
        self.manager.focus(uid)
        self.sync()

    def by_number(self, num):
        ids = self.manager.ids
        if num == 9 or num <= len(ids):
            self.activate(ids[-1 if num == 9 else num - 1])

    def cycle(self, step, held=False):
        behavior = self.design.behavior
        self.manager.move(step, behavior["order"])
        if held and behavior["carousel"]:
            self.port.publish()
        else:
            self.commit()

    def commit(self):
        if self.manager.selected is not None:
            self.manager.commit()
            self.sync()

    def cancel(self):
        if self.manager.selected is not None:
            self.manager.cancel()
            self.port.publish()
        return False

    def close_tab(self, uid=None, remember=True):
        uid = uid or self.manager.active
        if uid not in self.views:
            return
        if len(self.views) == 1:
            return self.quit()
        web = self.views[uid]
        uri = self.last_uri.pop(uid, None) or web.get_uri()
        if remember:
            data = None
            if safe_link(uri) and uid not in self.dead:
                try:
                    blob = web.get_session_state().serialize()
                    if blob.get_size() <= 1024 * 1024:
                        data = blob
                except (GLib.Error, ValueError, AttributeError):
                    pass
            self.closed.append((self.manager.ids.index(uid), uri if safe_link(uri) else None,
                                data, web.get_zoom_level()))
        self.manager.remove(uid)
        self.views.pop(uid)
        if uid in self.starts:
            self.starts.pop(uid).destroy()
        self.previews.drop(web)
        self.sync()
        if uid not in self.dead:
            web.stop_loading()
        self.dead.discard(uid)
        web.destroy()

    def reopen(self):
        if not self.closed:
            return
        idx, uri, data, zoom = self.closed.pop()
        web = self.new_tab(load=False, index=idx)
        web.set_zoom_level(zoom)
        if data:
            try:
                web.restore_session_state(WK.WebViewSessionState.new(data))
                item = web.get_back_forward_list().get_current_item()
                if item and safe_link(item.get_uri()):
                    web.go_to_back_forward_list_item(item)
                    return
            except (GLib.Error, TypeError, ValueError):
                pass
        self.initial(uri, self.manager.active)
        self.sync()

    def zoom(self, step):
        zoom = self.web.get_zoom_level() + step if step else self.p.zoom
        self.web.set_zoom_level(max(.5, min(3., round(zoom, 2))))

    def loaded(self, web, event):
        if event == WK.LoadEvent.STARTED:
            self.previews.drop(web)
            for uid in tuple(self.dead):
                if self.views.get(uid) == web:
                    self.dead.remove(uid)
                    if uid in self.starts:
                        self.starts.pop(uid).destroy()
                    self.sync(False)
        elif event == WK.LoadEvent.FINISHED:
            self.previews.schedule(web)
        self.changed(web)

    def deny(self, web, request):
        request.deny()
        return True

    def crash(self, web, reason):
        event = {1: "web_memory", 2: "web_killed"}.get(int(reason), "web_crash")
        self.log.emit(event)
        print("WebKit · процесс страницы остановлен ·", event, file=sys.stderr)
        uid = next((key for key, view in self.views.items() if view == web), None)
        if uid is None or uid in self.dead:
            return
        self.dead.add(uid)
        self.previews.drop(web)
        # WebKit is still unwinding this signal. Never destroy the view here.
        GLib.idle_add(self.recovery, uid)

    def recovery(self, uid):
        if uid not in self.dead or uid not in self.views:
            return
        uri = self.last_uri.get(uid)
        if uid in self.starts:
            self.starts.pop(uid).destroy()
        page = style(box(True, 12, 24), "start")
        page.set_valign(Gtk.Align.CENTER)
        page.set_halign(Gtk.Align.CENTER)
        add(page, text("Процесс страницы остановлен", "heading"))
        add(page, text("Остальные вкладки доступны. Автоповтор отключён.", "muted"))
        if safe_link(uri):
            retry = add(page, Gtk.Button(label="Загрузить заново"))
            def retry_page(*_):
                if uid in self.dead and uid == self.manager.active:
                    self.reload()
            retry.connect("clicked", retry_page)
        close = add(page, Gtk.Button(label="Закрыть вкладку"))
        close.connect("clicked", lambda *_: self.close_tab(uid))
        self.starts[uid] = page
        self.pages.add_named(page, "failed-" + str(uid))
        page.show_all()
        self.sync(False)

    def failed(self, web, event, uri, error):
        if error.matches(WK.network_error_quark(), WK.NetworkError.CANCELLED):
            return True
        self.log.emit("load_failed")
        print("Ошибка загрузки. Проверьте сеть, фильтры или diyweb-search status.", file=sys.stderr)
        return False

    def policy(self, web, decision, kind):
        if kind not in (WK.PolicyDecisionType.NAVIGATION_ACTION, WK.PolicyDecisionType.NEW_WINDOW_ACTION):
            return False
        action = decision.get_navigation_action()
        uri = action.get_request().get_uri() or ""
        if uri.lower().startswith("diyweb:"):
            decision.ignore()
            return True
        middle = action.get_mouse_button() == 2
        modified = action.get_modifiers() & Gdk.ModifierType.CONTROL_MASK
        if middle or modified or kind == WK.PolicyDecisionType.NEW_WINDOW_ACTION:
            user = action.is_user_gesture()
            decision.ignore()
            if web == self.web and user and safe_link(uri):
                def open_link():
                    if web in self.views.values():
                        self.new_tab(uri, background=bool(middle or modified))
                GLib.idle_add(open_link)
            return True
        return False

    def show_profiles(self):
        from manager import Manager
        if not self.profiles:
            self.profiles = Manager(self.p.catalog, self.p, self.port, safe=self.safe)
            self.profiles.win.set_transient_for(self.shell.win)
        self.profiles.show()

    def show_center(self, section=None):
        if not self.center:
            self.center = self.center_factory(self.port, self.settings)
            self.center.win.set_transient_for(self.shell.win)
        self.center.show(section)

    def quit(self, *_):
        self.cancel()
        self.previews.clear()
        self.loop.quit()
        return False

    def run(self, uri=None):
        def check_gateway():
            if self.gateway.thread.is_alive():
                return True
            self.log.emit("gateway_stopped")
            print("Локальный прокси остановлен, закрываю сеанс.", file=sys.stderr)
            self.exit_code = 1
            return self.quit()
        GLib.timeout_add_seconds(1, check_gateway)
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self.quit)
        self.initial(uri, self.manager.active)
        if not self.media:
            self.shell.notice("Медиа отключены · не найден autoaudiosink. Проверьте diyweb --doctor.")
        self.shell.win.show_all()
        self.sync()
        if self.warning:
            dialog = Gtk.MessageDialog(transient_for=self.shell.win, buttons=Gtk.ButtonsType.OK,
                                       message_type=Gtk.MessageType.WARNING, text=self.warning)
            dialog.connect("response", lambda obj, *_: obj.destroy())
            dialog.show()
        self.loop.run()
        if self.manager.active not in self.dead:
            self.web.stop_loading()
        return self.exit_code
