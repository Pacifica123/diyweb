"""User module example. Explicitly enable via composition.toml after review."""
from model import Tabs
from ui import Gtk, listen, text


class Recent(Tabs):
    """Closing the active tab returns to the previous one."""
    def neighbor(self, index):
        return self.recent[0]


def counter(port, vertical):
    label = text("", "mark")
    def update(state):
        label.set_text(f"{len(state.tabs)} шт.")
    return listen(label, port, update)


def command_bar(port, vertical):
    """Type :new or :close, pass everything else to the normal address parser."""
    entry = Gtk.Entry(placeholder_text=":new  /  :close  /  URL", width_chars=14)
    def submit(obj):
        raw = obj.get_text()
        if raw in (":new", ":close"):
            port.send(raw[1:])
        else:
            port.send("navigate", raw)
    entry.connect("activate", submit)
    return entry


def register(registry):
    registry.managers["recent"] = Recent
    registry.widgets.update(counter=counter, commands=command_bar)
    registry.actions["previous.used"] = lambda port: port.send("next")
