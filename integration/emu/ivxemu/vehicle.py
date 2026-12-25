"""ivxemu.vehicle: vehicle signals into the guest, and the VSS they become.

The Android Emulator's car-data page reaches the guest's VHAL over a pipe. Here the
receiving end is the FlexRay gateway's stand-in in the guest (ivx-flexgw-sim, image
package of meta-ivx-emu), over the virtio-serial port org.ivx.flexgw.0. Signals are
addressed by VSS path: the stand-in publishes them into the KUKSA Databroker as a
provider, the seam where the vehicle's gateway and signal mapper hand over (the mapper is
what changes from platform to platform). It also provides the actuators nobody else
does and reports the HMI's requests. A CAN route (DBC frames on can0, for a CAN-based
mapper) stays for testing such a mapper.

Readback goes to the Databroker directly (forwarded to 127.0.0.1:15555), with the image's
read-only dashboard token: it shows what the Databroker holds, not what was sent.

    FlexGateway   the host end of the link (ivxemu/gateway.py; QEMU's chardev connects to it)
    Vss           Databroker readback (KUKSA v2 GetValues)
    to_py/to_pb   VSS values between Python and ivxemu.v1.Value
"""
import json
import os
from pathlib import Path

from .gateway import FlexGateway, GatewayDown  # noqa: F401
from .v1 import emulator_pb2 as pb


# ---- values -------------------------------------------------------------------------

def to_pb(v):
    if isinstance(v, bool):
        return pb.Value(bool_value=v)
    if isinstance(v, int):
        return pb.Value(int_value=v)
    if isinstance(v, float):
        return pb.Value(double_value=v)
    if isinstance(v, (list, tuple)):
        if all(isinstance(x, bool) for x in v) and v:
            return pb.Value(bools=pb.Bools(values=v))
        if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v) and v:
            return pb.Value(numbers=pb.Numbers(values=[float(x) for x in v]))
        return pb.Value(strings=pb.Strings(values=[str(x) for x in v]))
    if v is None:
        return pb.Value()
    return pb.Value(string_value=str(v))


def to_py(m):
    k = m.WhichOneof("kind")
    if k is None:
        return None
    v = getattr(m, k)
    return list(v.values) if k in ("strings", "numbers", "bools") else v


def parse_text(s):
    """A value typed by a person or a console: JSON if it parses (true, 42, 1.5, [..]), else the text."""
    try:
        return json.loads(s)
    except ValueError:
        return s


def text(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, list):
        return json.dumps(v)
    return str(v)


class Vss:
    """The KUKSA Databroker in the guest, read with the read-only token the image made for this
    (an image from before 2026-12-23: AGL's published one)."""

    TOKEN = "cat /etc/ivx/vehicle/ivxemu.token 2>/dev/null || cat /etc/xdg/AGL/dashboard/dashboard.token"

    def __init__(self, vm, port=15555):
        self.vm, self.port = vm, port
        self.creds = None                 # (pid, ca bytes, token)
        self.stub = self.channel = None

    def _connect(self):
        import grpc
        from kuksa.val.v2 import val_pb2_grpc
        pid = self.vm.proc.pid if self.vm.proc else 0
        if not self.creds or self.creds[0] != pid:
            rc, out, err = self.vm.exec(f"cat /etc/kuksa-val/CA.pem; echo '@@token'; {self.TOKEN}",
                                        timeout=10)
            if rc != 0 or "@@token" not in out:
                raise RuntimeError(f"cannot read the Databroker's CA/token from the guest: {err.strip() or rc}")
            ca, token = out.split("@@token\n", 1)
            Path(os.path.join(self.vm.cfg.run_dir, "kuksa-ca.pem")).write_text(ca)
            self.creds = (pid, ca.encode(), token.strip())
            self.close()
        if not self.stub:
            self.channel = grpc.secure_channel(f"127.0.0.1:{self.port}", grpc.ssl_channel_credentials(self.creds[1]),
                                               options=[("grpc.ssl_target_name_override", "localhost")])
            self.stub = val_pb2_grpc.VALStub(self.channel)
        return self.stub

    def close(self):
        if self.channel:
            self.channel.close()
        self.stub = self.channel = None

    def get(self, paths):
        """[{path, value, timestamp_ms, available}] (available False: no value published yet)."""
        from kuksa.val.v2 import types_pb2, val_pb2
        try:
            stub = self._connect()
            md = [("authorization", f"Bearer {self.creds[2]}")]
            out = []
            # one GetValues per chunk; a path the Databroker does not know fails the whole call
            for i in range(0, len(paths), 200):
                chunk = list(paths[i:i + 200])
                r = stub.GetValues(val_pb2.GetValuesRequest(signal_ids=[types_pb2.SignalID(path=p) for p in chunk]),
                                   metadata=md, timeout=5)
                for p, dp in zip(chunk, r.data_points):
                    k = dp.value.WhichOneof("typed_value") if dp.HasField("value") else None
                    v = getattr(dp.value, k) if k else None
                    if k and k.endswith("_array"):
                        v = list(v.values)
                    ts = dp.timestamp.seconds * 1000 + dp.timestamp.nanos // 1000000 if dp.HasField("timestamp") else 0
                    out.append({"path": p, "value": v, "available": k is not None, "timestamp_ms": ts})
            return out
        except Exception:
            self.close()
            raise
