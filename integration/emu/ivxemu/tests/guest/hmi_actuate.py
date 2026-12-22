#!/usr/bin/env python3
"""An HMI's actuator request, in the guest: hmi_actuate.py v1|v2 <path> <json value>.

v2: KUKSA v2 Actuate (goes to the actuator's provider); v1: a v1 Set of actuator_target
(what AGL's Qt apps do; stored, and told to v1 subscribers). Uses the gateway stand-in's
development token, which may actuate."""
import json
import sys

import grpc
from kuksa.val.v1 import types_pb2 as t1, val_pb2 as v1, val_pb2_grpc as g1
from kuksa.val.v2 import types_pb2 as t2, val_pb2 as v2, val_pb2_grpc as g2

api, path, value = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
md = [("authorization", "Bearer " + open("/etc/ivx-flexgw-sim/ivx-flexgw-sim.token").read().strip())]
ch = grpc.secure_channel("127.0.0.1:55555", grpc.ssl_channel_credentials(open("/etc/kuksa-val/CA.pem", "rb").read()),
                         options=[("grpc.ssl_target_name_override", "localhost")])
field = "bool" if isinstance(value, bool) else "float" if isinstance(value, float) else \
        "string" if isinstance(value, str) else "uint32"
if api == "v2":
    g2.VALStub(ch).Actuate(v2.ActuateRequest(signal_id=t2.SignalID(path=path), value=t2.Value(**{field: value})),
                           metadata=md, timeout=5)
else:
    g1.VALStub(ch).Set(v1.SetRequest(updates=[v1.EntryUpdate(
        entry=t1.DataEntry(path=path, actuator_target=t1.Datapoint(**{field: value})),
        fields=[t1.FIELD_ACTUATOR_TARGET])]), metadata=md, timeout=5)
print("ok")
