"""Where this machine keeps the emulator's files. This repository is public: no machine path is written in it.

IVXEMU_HOME, from the environment or from integration/emu/local.env (ignored by git), default ~/.local/share/ivxemu:

    vm/ivx-emu.wic, vm/bzImage-ivx-emu.bin   the shared emulator's image and kernel
    vm/run/                                  its overlay, sockets and logs
    pki/                                     the development CA (IVXEMU_PKI)
    images/, bundles/                        the car's images and its application's bundles (IVXEMU_IMAGES, IVXEMU_BUNDLES)
    units/                                   the packs of units, with their keys (IVXEMU_UNITS)
    guests                                   the guests that a fleet's register has (IVXEMU_GUESTS, see ivxemu.shell)
    ssh/                                     the key for guests whose image lets in nobody without one (IVXEMU_SSH_KEY)
    mender-admin.env, mender.crt             the local Mender server's token and certificate
                                             (IVXEMU_MENDER_ENV, IVXEMU_MENDER_CERT)

IVXEMU_VM names the vm directory alone. The rig sets every path of its own guests itself.
"""
import os
import pathlib

LOCAL_ENV = pathlib.Path(__file__).resolve().parent.parent / "local.env"


def settings(local_env=LOCAL_ENV, environ=os.environ):
    """The variables: of the environment; else of local.env."""
    got = {}
    if local_env.exists():
        for line in local_env.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not line.lstrip().startswith("#"):
                got[key.strip()] = value.strip()
    return got | dict(environ)


def place(name, *under_home, local_env=LOCAL_ENV, environ=os.environ):
    """The path in the variable name; else in local.env; else under_home inside IVXEMU_HOME."""
    got = settings(local_env, environ)
    if got.get(name):
        return pathlib.Path(got[name]).expanduser()
    return pathlib.Path(got.get("IVXEMU_HOME") or "~/.local/share/ivxemu").expanduser().joinpath(*under_home)
