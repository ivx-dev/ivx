"""The emulator for tests: a running control service (IVXEMU_ADDRESS, default 127.0.0.1:50070)
with the guest booted. If the VM is off, the session starts it (fresh unless IVXEMU_KEEP=1)."""
import os
import pathlib

import pytest

from ivxemu.client import Emulator

GUEST = pathlib.Path(__file__).parent / "guest"


@pytest.fixture(scope="session")
def emu():
    e = Emulator(os.environ.get("IVXEMU_ADDRESS", "127.0.0.1:50070"))
    st = e.status()
    if st.state == 1:  # VM_OFF
        e.start(fresh=os.environ.get("IVXEMU_KEEP") != "1")
    e.wait_guest(timeout=240)
    for name in ("godwit_hid.py", "hmi_actuate.py"):
        e.put_file(f"/root/ivxemu/{name}", (GUEST / name).read_text())
    for d in (e.left, e.right):
        if not d.state().plugged:
            d.plug()
    return e
