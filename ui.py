"""Native GTK widgets shared by the address panel and Control Center."""
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Pango

_provider = None


def style(widget, name):
    widget.get_style_context().add_class(name)
    return widget


def window(title, width):
    win = style(Gtk.Window(title=title), "diy")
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


def provider(css):
    obj = Gtk.CssProvider()
    errors = []
    obj.connect("parsing-error", lambda _, sec, err: errors.append(
        f"theme.css · {sec.get_start_line() + 1} · {err.message}"))
    try:
        obj.load_from_data(css.encode())
    except GLib.Error as err:
        if not errors:
            errors.append(str(err))
    if errors:
        raise ValueError(errors[0])
    return obj


def apply_style(obj):
    global _provider
    screen = Gdk.Screen.get_default()
    Gtk.StyleContext.add_provider_for_screen(screen, obj, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    if _provider:
        Gtk.StyleContext.remove_provider_for_screen(screen, _provider)
    _provider = obj


def icon(name, title, fn):
    obj = Gtk.Button.new_from_icon_name(name + "-symbolic", Gtk.IconSize.MENU)
    obj.set_tooltip_text(title)
    obj.get_accessible().set_name(title)
    obj.connect("clicked", lambda _: fn())
    return obj


def listen(widget, port, callback):
    detach = port.listen(callback)
    widget.connect("destroy", lambda *_: detach())
    callback(port.snapshot())
    return widget
