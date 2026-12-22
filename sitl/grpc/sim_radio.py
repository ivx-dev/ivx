"""A simulated endpoint for AGL's automotivegradelinux.Radio (PLT-COM-T02).

Serves the pinned upstream schema on a unix socket; it is not AGL's service
and has no tuner behind it. Every request is traced by this process when it
RECEIVES it (one JSON line per receipt, with its pid). A client may ask a
read to stall with the metadata x-ivx-sim-stall-ms, to show its deadline.

Usage: sim_radio.py <stubs dir> <socket path> <trace file>
"""
import json
import os
import signal
import sys
import threading
import time
from concurrent import futures

sys.path.insert(0, sys.argv[1])
import grpc  # noqa: E402
import radio_pb2 as pb  # noqa: E402
import radio_pb2_grpc as rpc  # noqa: E402

SOCKET, TRACE = sys.argv[2], sys.argv[3]
lock = threading.Lock()
stop = threading.Event()


def trace(event, **kw):
    line = json.dumps({"t_ns": time.clock_gettime_ns(time.CLOCK_BOOTTIME), "pid": os.getpid(),
                       "side": "endpoint", "event": event, **kw})
    with lock, open(TRACE, "a") as f:
        f.write(line + "\n")


class Radio(rpc.RadioServicer):
    def __init__(self):
        self.frequency = 101100000

    def GetFrequency(self, request, context):
        stall = dict(context.invocation_metadata()).get("x-ivx-sim-stall-ms")
        trace("recv_GetFrequency", stall_ms=int(stall) if stall else 0)
        if stall:
            time.sleep(int(stall) / 1000)
        return pb.GetFrequencyResponse(frequency=self.frequency)

    def SetFrequency(self, request, context):
        trace("recv_SetFrequency", frequency=request.frequency)
        self.frequency = request.frequency
        return pb.SetFrequencyResponse(frequency=self.frequency)

    def GetStatusEvents(self, request, context):
        trace("recv_GetStatusEvents")
        yield pb.StatusResponse(frequency=pb.FrequencyStatus(frequency=self.frequency))
        while context.is_active() and not stop.is_set():
            time.sleep(0.05)


def main():
    if os.path.exists(SOCKET):
        os.unlink(SOCKET)
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=8))
    rpc.add_RadioServicer_to_server(Radio(), server)
    server.add_insecure_port(f"unix:{SOCKET}")
    server.start()
    trace("listening", endpoint=f"unix:{os.path.basename(SOCKET)}")
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    stop.wait()
    server.stop(0)


main()
