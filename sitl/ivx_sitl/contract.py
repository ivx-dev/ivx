"""Load the generated IVX-API types and the pinned host oracle.

Single source: the message types come from descriptors generated out of the
locked ivx-docs package.art by the locked Artheia (//sitl:ivxapi_contract).
Dial, Mirror and Service are the IVX-API-001 host oracle from the same
ivx-docs revision (test_protocol.py). Nothing here redefines either.
"""
import sys

from ivx_sitl.paths import CONTRACT, locate

_api = None


def load():
    """Import test_protocol once. It reads its descriptor directory from argv[1]."""
    global _api
    if _api is None:
        saved = sys.argv
        sys.argv = [saved[0], str(locate(CONTRACT))]
        try:
            import test_protocol
        finally:
            sys.argv = saved
        _api = test_protocol
    return _api
