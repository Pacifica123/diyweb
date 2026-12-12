"""Native GTK widgets shared by the address panel and Control Center."""
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Pango

CSS = b"""
.diy { background: #10161d; color: #eef4fa; font-family: sans-serif; font-size: 14px; }
.diy label { color: #e7eef6; text-shadow: none; }
.diy .muted { color: #a7b6c6; font-size: 12px; }
.diy .mark { color: #7ee8c5; font-weight: bold; letter-spacing: 1.5px; font-size: 12px; }
.diy .heading { font-size: 19px; font-weight: bold; }
.diy .count { font-size: 23px; font-weight: bold; }
.diy .card { background: #1b2530; border-radius: 9px; }
.diy button, .diy entry, .diy spinbutton, .diy textview text {
  background-image: none; background-color: #1b2530; color: #e7eef6;
  border: 1px solid #354455; box-shadow: none; text-shadow: none;
  padding: 7px 11px; border-radius: 7px; min-height: 21px;
}
.diy entry, .diy textview text { background-color: #101922; }
.diy entry:focus, .diy button:focus, .diy textview text:focus { border-color: #70dcba; }
.diy button:hover { background: #2b3b4e; }
.diy button:checked, .diy .picked { border-color: #72dfbd; background: #193a39; }
.diy button.picked, .diy button.picked:hover { background: #193a39; border-color: #72dfbd; box-shadow: inset 0 3px #72dfbd; }
.diy button.primary { background: #83e9c7; border-color: #83e9c7; font-weight: bold; }
.diy button.primary:hover { background: #9ff5d7; }
.diy button.primary label { color: #102726; }
.diy switch { background: #405162; border: 0; min-height: 22px; min-width: 42px; }
.diy switch:checked { background: #3ab392; }
.diy switch slider { background: #edf4fa; border: 0; min-width: 20px; min-height: 20px; }
.diy spinbutton entry { border: 0; }
.diy spinbutton button { padding: 2px 6px; border: 0; }
.diy spinbutton { padding: 0; }
.diy .error { color: #ffac9f; }
.diy selection { background: #28665c; color: white; }
"""
_provider = None


def style(widget, name):
    widget.get_style_context().add_class(name)
    return widget


def window(title, width):
    global _provider
    win = style(Gtk.Window(title=title), "diy")
    if _provider is None:
        _provider = Gtk.CssProvider()
        _provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(win.get_screen(), _provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    win.set_default_size(width, -1)
    win.set_position(Gtk.WindowPosition.CENTER)
    return win


def box(vertical=False, gap=8, pad=0):
    obj = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                  spacing=gap)
    obj.set_border_width(pad)
    return obj


def add(parent, child, expand=False):
    parent.pack_start(child, expand, True, 0)
    return child


def text(value, kind="", clip=False):
    obj = Gtk.Label(label=value, xalign=0)
    if clip:
        obj.set_ellipsize(Pango.EllipsizeMode.END)
        obj.set_max_width_chars(40)
    if kind:
        style(obj, kind)
    return obj


def button(title, fn, primary=False):
    obj = Gtk.Button(label=title)
    if primary:
        style(obj, "primary")
    obj.connect("clicked", lambda _: fn())
    return obj


def clear(parent):
    for child in parent.get_children():
        child.destroy()
