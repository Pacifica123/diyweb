"""Physical Linux XKB positions for browser commands, never for inserted text."""
# Physical rows shared by the X11 and Wayland GDK backends (evdev + 8).
BASE = {}
SHIFT = {}
for offset, normal, shifted in (
        (10, "1234567890-=", "!@#$%^&*()_+"),
        (24, "qwertyuiop[]", "qwertyuiop{}"),
        (38, "asdfghjkl;'", 'asdfghjkl:"'),
        (49, "\x60", "~"), (51, "\\", "|"),
        (52, "zxcvbnm,./", "zxcvbnm<>?")):
    BASE.update(enumerate(map(ord, normal), offset))
    SHIFT.update(enumerate(map(ord, shifted), offset))


def resolve(bindings, key, mods, code, ctrl_alt, shift):
    if ctrl_alt:
        physical = (SHIFT if shift else BASE).get(code)
        if physical is not None:
            action = bindings.get((physical, mods))
            if action is not None:
                return action
            # A different Latin layout must not trigger the wrong physical binding.
            if 32 <= key <= 126:
                return None
    return bindings.get((key, mods))
