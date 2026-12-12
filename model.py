"""Browser commands, observable tab state and replaceable manager. No WebKit types."""
from dataclasses import dataclass
from itertools import count
from types import MappingProxyType


@dataclass(frozen=True)
class Tab:
    id: int
    title: str
    uri: str


@dataclass(frozen=True)
class State:
    tabs: tuple
    active: int
    selected: int | None
    sequence: tuple
    back: bool
    forward: bool


class Tabs:
    def __init__(self):
        self.ids = []
        self.recent = []
        self.active = None
        self.sequence = ()
        self.selected = None
        self.serial = count(1)

    def add(self, background=False, index=None):
        self.cancel()
        uid = next(self.serial)
        self.ids.insert(len(self.ids) if index is None else index, uid)
        self.recent.append(uid)
        if not background or not self.active:
            self.focus(uid)
        return uid

    def focus(self, uid):
        self.cancel()
        if uid in self.ids:
            self.active = uid
            self.recent.remove(uid)
            self.recent.insert(0, uid)

    def neighbor(self, index):
        return self.ids[min(index, len(self.ids) - 1)]

    def remove(self, uid):
        self.cancel()
        idx = self.ids.index(uid)
        self.ids.remove(uid)
        self.recent.remove(uid)
        if self.active == uid:
            self.active = None
            if self.ids:
                self.focus(self.neighbor(idx))

    def order(self, mode):
        return self.recent if mode == "mru" else self.ids

    def move(self, step, mode):
        if len(self.ids) < 2:
            return
        if not self.sequence:
            self.sequence = tuple(self.order(mode))
        pos = self.sequence.index(self.selected or self.active)
        self.selected = self.sequence[(pos + step) % len(self.sequence)]

    def cancel(self):
        self.sequence = ()
        self.selected = None

    def commit(self):
        if self.selected is not None:
            self.focus(self.selected)


class Registry:
    def __init__(self):
        self.managers = {"standard": Tabs}
        self.centers = {}
        self.widgets = {}
        self.actions = {}


class Port:
    """Commands and immutable snapshots shared by shortcuts, widgets and scripts."""
    def __init__(self, actions, snapshot):
        self.actions = MappingProxyType(actions)
        self.snapshot = snapshot
        self.listeners = []

    def send(self, name, *args):
        return self.actions[name](*args)

    def listen(self, callback):
        self.listeners.append(callback)
        def detach():
            if callback in self.listeners:
                self.listeners.remove(callback)
        return detach

    def publish(self):
        state = self.snapshot()
        for listener in tuple(self.listeners):
            listener(state)
