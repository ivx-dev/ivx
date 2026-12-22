"""Guest side of the dial tests: the head unit's view of a Godwit dial through hidraw.

    godwit_hid.py read  Left 5        print the dial's input reports for 5 s
    godwit_hid.py write Left Temp 21.5 C cabin    ring + text + face commit, then 3 s of heartbeat
"""
import glob, os, select, sys, time


def node(side):
    for d in glob.glob("/sys/class/hidraw/hidraw*"):
        if f"Godwit Dial {side}" in open(d + "/device/uevent").read():
            return "/dev/" + os.path.basename(d)
    sys.exit(f"no hidraw node for Godwit Dial {side}")


def out(f, rid, payload):
    os.write(f, bytes([rid]) + payload.ljust(63, b"\0"))


cmd, side = sys.argv[1], sys.argv[2]
f = os.open(node(side), os.O_RDWR | os.O_NONBLOCK)
if cmd == "read":
    end = time.time() + float(sys.argv[3])
    print("ready", flush=True)
    while time.time() < end:
        if select.select([f], [], [], 0.2)[0]:
            b = os.read(f, 64)
            print(b[:3].hex(), flush=True)
elif cmd == "write":
    ring = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0, 0, 255, 255])
    out(f, 0x10, ring)
    for i, t in enumerate(sys.argv[3:8]):
        out(f, 0x11, bytes([i]) + t.encode())
    out(f, 0x12, bytes([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]))
    end = time.time() + 3
    while time.time() < end:
        out(f, 0x10, ring)
        time.sleep(0.3)
    print("written", flush=True)
