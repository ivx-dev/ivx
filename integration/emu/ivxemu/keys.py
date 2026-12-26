"""ivxemu.keys: from a key of this machine to the same key of the guest, by its number on a PC keyboard (set 1; with 0x80, the
ones that came later). The guest's own layout says what is printed on it. No Qt here."""

# Linux's input codes 1 to 88 are the numbers themselves, but for these.
_LATER = {96: 0x9c, 97: 0x9d, 98: 0xb5, 99: 0x54, 100: 0xb8, 102: 0xc7, 103: 0xc8, 104: 0xc9, 105: 0xcb, 106: 0xcd, 107: 0xcf,
          108: 0xd0, 109: 0xd1, 110: 0xd2, 111: 0xd3, 113: 0xa0, 114: 0xae, 115: 0xb0, 119: 0xc6, 125: 0xdb, 126: 0xdc,
          127: 0xdd, 163: 0x99, 164: 0xa2, 165: 0x90}

F = {n: 0x3a + n for n in range(1, 11)} | {11: 0x57, 12: 0x58}
SHIFT = 0x2a


def from_scancode(code):
    """Of a window system's scan code (X11, and Wayland's by Qt: Linux's code and 8); None: no such key."""
    code -= 8
    return code if 0 < code <= 88 and code not in (84, 85) else _LATER.get(code)


# Where there is no scan code (a test's key): by the character on an American keyboard.
_ROWS = ((0x02, "1234567890-=", "!@#$%^&*()_+"), (0x10, "qwertyuiop[]", "QWERTYUIOP{}"),
         (0x1e, "asdfghjkl;'`", 'ASDFGHJKL:"~'), (0x2b, "\\zxcvbnm,./", "|ZXCVBNM<>?"), (0x39, " ", " "))
_TYPED = {c: (first + i, False) for first, plain, _ in _ROWS for i, c in enumerate(plain)}
_TYPED |= {c: (first + i, True) for first, plain, shifted in _ROWS for i, c in enumerate(shifted) if c not in _TYPED}
_TYPED |= {"\n": (0x1c, False), "\t": (0x0f, False)}


def from_character(c):
    """(number, with Shift) or None"""
    return _TYPED.get(c)
