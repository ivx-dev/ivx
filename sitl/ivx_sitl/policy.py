"""ctypes binding to the real L8 selector built from locked ivx-experience.

The Claim layout mirrors ivx-experience src/policy.hpp (six uint64 fields), as
the owner's simulator/replay.py does. The C ABI is a private host control.
"""
import ctypes as c

from ivx_sitl.paths import POLICY, locate

# ivx::Rank in src/policy.hpp.
CALL, EXPLICIT, GESTURE, VOICE, FOREGROUND, NOTICE, BACKGROUND = range(7)


class Claim(c.Structure):
    _fields_ = [(name, c.c_uint64) for name in
                ("source", "id", "activity", "rank", "expires", "eligible")]


class Selector:
    def __init__(self):
        self.lib = c.CDLL(str(locate(POLICY)))
        self.lib.ivx_select.argtypes = [c.POINTER(Claim), c.c_size_t, c.c_uint64, c.c_uint64]
        self.lib.ivx_select.restype = c.c_int

    def select(self, claims, incumbent, now):
        array = (Claim * len(claims))(*claims)
        return self.lib.ivx_select(array, len(claims), incumbent, now)
