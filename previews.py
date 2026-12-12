"""Bounded in-memory snapshots. Nothing runs periodically."""
from collections import OrderedDict
import gi
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import GdkPixbuf as Pix, Gdk, Gio, GLib, WebKit2 as WK

MAX_SHOTS = 12
MAX_PIXELS = 4_000_000
WIDTH, HEIGHT = 224, 126


def shrink(image):
    w, h = image.get_width(), image.get_height()
    if not w or not h or w * h > MAX_PIXELS:
        return None
    scale = min(WIDTH / w, HEIGHT / h, 1)
    buf = Gdk.pixbuf_get_from_surface(image, 0, 0, w, h)
    return buf.scale_simple(max(1, int(w * scale)), max(1, int(h * scale)), Pix.InterpType.BILINEAR)


class Previews:
    def __init__(self, browser):
        self.b = browser
        self.cache = OrderedDict()
        self.timer = 0
        self.busy = self.cancel = None

    def drop(self, web):
        self.cache.pop(web, None)
        if self.busy == web:
            self.cancel.cancel()

    def clear(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if self.cancel:
            self.cancel.cancel()
        self.cache.clear()

    def schedule(self, web):
        if not self.b.p.previews or web != self.b.web:
            return
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if web in self.cache:
            self.cache.move_to_end(web)
        elif not web.is_loading() and web.get_uri() and self.busy is None:
            self.timer = GLib.timeout_add(450, self.capture, web)

    def capture(self, web):
        self.timer = 0
        if (web != self.b.web or not self.b.p.previews or self.busy is not None
                or web.is_loading() or not web.get_uri()):
            return False
        view = web
        pixels = view.get_allocated_width() * view.get_allocated_height() * max(1, view.get_scale_factor()) ** 2
        if not 0 < pixels <= MAX_PIXELS or not view.get_mapped():
            return False
        self.cancel = Gio.Cancellable()
        self.busy = web
        web.get_snapshot(WK.SnapshotRegion.VISIBLE, WK.SnapshotOptions.NONE,
                         self.cancel, self.ready, None)
        return False

    def ready(self, web, result, *_):
        try:
            image = web.get_snapshot_finish(result)
            if (self.cancel.is_cancelled() or web not in self.b.views.values()
                    or not self.b.p.previews or not image):
                return
            shot = shrink(image)
            if shot:
                self.cache[web] = shot
                if len(self.cache) > MAX_SHOTS:
                    self.cache.popitem(last=False)
        except (GLib.Error, TypeError, ValueError, AttributeError):
            pass  # Text cards remain usable on unsupported renderers.
        finally:
            self.busy = self.cancel = None
            if web != self.b.web:
                self.schedule(self.b.web)
