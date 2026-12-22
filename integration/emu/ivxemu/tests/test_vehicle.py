"""The vehicle as VSS: signals through the FlexRay gateway's stand-in (ivx-flexgw-sim) into the
KUKSA Databroker (the seam where every platform's signal mapper hands over), the HMI's
actuator requests, the text console, the stand-in's TCP socket, and the CAN route through
the image's own CAN mapper."""
import json
import socket
import time

import pytest

from ivxemu.client import Console

SPEED, GEAR = "Vehicle.Speed", "Vehicle.Powertrain.Transmission.SelectedGear"
HVAC = "Vehicle.Cabin.HVAC.Station.Row1.Driver.Temperature"
LOW_BEAM = "Vehicle.Body.Lights.Beam.Low.IsOn"


@pytest.fixture(scope="module")
def veh(emu):
    v = emu.vehicle
    v.wait_connected(timeout=90)
    v.feed(True, 100)
    v.actuators(provide=True, echo=True)
    wait_claimed(v)
    yield v
    v.feed(True, 100)
    v.actuators(provide=True, echo=True)
    v.set({SPEED: 0.0, GEAR: 126, "Vehicle.Body.Lights.DirectionIndicator.Left.IsSignaling": False,
           "Vehicle.Cabin.Door.Row1.DriverSide.IsOpen": False})
    v.release()
    v.can.release()


def wait_claimed(v, timeout=30):
    """The stand-in claims the free actuators (after a restart, once the Databroker dropped the old claim)."""
    deadline = time.monotonic() + timeout
    while v.state().claimed < 500:
        assert time.monotonic() < deadline, f"the stand-in claimed {v.state().claimed} actuators"
        time.sleep(0.5)


def hmi(emu, api, path, value):
    emu.exec(f"python3 /root/ivxemu/hmi_actuate.py {api} {path} '{json.dumps(value)}'", check=True)


def test_catalog_is_the_databrokers(veh):
    cat = veh.catalog()
    assert len(cat) > 1000                       # VSS 6.0 (AGL): 1291 leaves
    s = cat[SPEED]
    assert (s.type, s.datatype, s.unit) == ("sensor", "float", "km/h")
    pw = cat["Vehicle.LowVoltageSystemState"]
    assert "ACC" in [a.string_value for a in pw.allowed]
    assert veh.state().vss_leaves == len(cat)


def test_signals_become_vss(veh):
    veh.set({SPEED: 42.5, "Vehicle.Body.Lights.DirectionIndicator.Left.IsSignaling": True,
             "Vehicle.LowVoltageSystemState": "ON", "Vehicle.Cabin.Door.Row1.DriverSide.IsOpen": True,
             "Vehicle.Powertrain.FuelSystem.SupportedFuelTypes": ["GASOLINE", "E85"]})
    veh.gear("R")
    assert veh.wait_vss(SPEED, lambda x: x == 42.5) == 42.5
    veh.wait_vss(GEAR, lambda x: x == -1)
    veh.wait_vss("Vehicle.Body.Lights.DirectionIndicator.Left.IsSignaling", lambda x: x is True)
    veh.wait_vss("Vehicle.LowVoltageSystemState", lambda x: x == "ON")
    veh.wait_vss("Vehicle.Cabin.Door.Row1.DriverSide.IsOpen", lambda x: x is True)
    veh.wait_vss("Vehicle.Powertrain.FuelSystem.SupportedFuelTypes", lambda x: x == ["GASOLINE", "E85"])


def test_unknown_rejected_clamped(veh):
    r = veh.set({"Vehicle.NoSuchThing": 1, "Vehicle.LowVoltageSystemState": "FLYING",
                 "Vehicle.Powertrain.FuelSystem.RelativeLevel": 150, "Vehicle.IsMoving": "maybe"}, check=False)
    assert list(r.unknown) == ["Vehicle.NoSuchThing"]
    assert set(r.rejected) == {"Vehicle.LowVoltageSystemState", "Vehicle.IsMoving"}
    assert r.clamped["Vehicle.Powertrain.FuelSystem.RelativeLevel"].int_value == 100
    veh.wait_vss("Vehicle.Powertrain.FuelSystem.RelativeLevel", lambda x: x == 100)


def test_steering_wheel_switch(veh):
    path = "Vehicle.Cabin.SteeringWheel.Switches.VolumeUp"
    veh.set({path: True})
    veh.wait_vss(path, lambda x: x is True)
    veh.set({path: False})
    veh.wait_vss(path, lambda x: x is False)


def test_hmi_requests_v2_and_v1(emu, veh):
    st = veh.state()
    assert st.claimed > 500 and st.provide and st.echo
    hmi(emu, "v2", HVAC, 22.5)                     # Actuate: to the provider, the stand-in
    assert veh.wait_target(HVAC, lambda x: x == 22.5) == 22.5
    veh.wait_vss(HVAC, lambda x: x == 22.5)        # echo: the vehicle follows
    hmi(emu, "v1", LOW_BEAM, True)                 # a v1 target, as AGL's Qt apps set one
    veh.wait_target(LOW_BEAM, lambda x: x is True)
    veh.wait_vss(LOW_BEAM, lambda x: x is True)


def test_hmi_request_without_echo(emu, veh):
    veh.actuators(provide=True, echo=False)
    try:
        hmi(emu, "v2", HVAC, 19.0)
        veh.wait_target(HVAC, lambda x: x == 19.0)
        time.sleep(1.0)
        assert veh.get(HVAC) == 22.5, "without echo the vehicle does not follow; a test answers itself"
        veh.set({HVAC: 19.0})
        veh.wait_vss(HVAC, lambda x: x == 19.0)
    finally:
        veh.actuators(provide=True, echo=True)


def test_gateway_loss(veh):
    veh.set({SPEED: 60.0})
    veh.wait_vss(SPEED, lambda x: x == 60.0)
    veh.feed(False)
    time.sleep(1.5)
    p0, t0 = veh.state().published, veh.vss(SPEED)[SPEED].timestamp_ms
    time.sleep(2.0)
    p1, t1 = veh.state().published, veh.vss(SPEED)[SPEED].timestamp_ms
    assert (p1, t1) == (p0, t0), "with the feed off nothing reaches the Databroker"
    veh.feed(True)
    time.sleep(1.5)
    assert veh.state().published > p1
    assert veh.vss(SPEED)[SPEED].timestamp_ms > t1


def test_gateway_restart_restores(emu, veh):
    veh.set({SPEED: 33.0})
    emu.exec("systemctl restart ivx-flexgw-sim", check=True)
    time.sleep(1.0)
    veh.wait_connected(timeout=30)
    deadline = time.monotonic() + 15
    while veh.state().vss.get(SPEED) is None and time.monotonic() < deadline:
        time.sleep(0.3)
    assert veh.state().vss[SPEED].double_value == 33.0
    veh.wait_vss(SPEED, lambda x: x == 33.0)
    wait_claimed(veh)                              # the claim back (after the Databroker's cleanup)


def test_console(veh):
    c = Console()
    try:
        assert c.cmd("vss set Vehicle.Speed 71.5 Vehicle.LowVoltageSystemState ACC") == []
        veh.wait_vss(SPEED, lambda x: x == 71.5)
        out = c.cmd("vss get Vehicle.Speed Vehicle.LowVoltageSystemState")
        assert out[0].startswith("Vehicle.Speed = 71.5") and out[1].startswith("Vehicle.LowVoltageSystemState = ACC")
        assert c.cmd("vss info Vehicle.Speed")[0].startswith("Vehicle.Speed sensor float km/h")
        with pytest.raises(AssertionError, match="unknown Vehicle.Nope"):
            c.cmd("vss set Vehicle.Nope 1")
        assert any(l.startswith("connected: yes") for l in c.cmd("gateway"))
    finally:
        c.close()
    s = socket.create_connection(("127.0.0.1", 50071), timeout=5)
    f = s.makefile("rwb")
    while f.readline().strip() != b"OK":
        pass
    f.write(b"vss get Vehicle.Speed\n")
    f.flush()
    assert f.readline().startswith(b"KO: authenticate first")
    s.close()


def test_tcp_socket_on_the_target(emu, veh):
    """The stand-in's JSON-lines socket, for tests that drive a target over the network."""
    emu.exec("echo 'IVX_FLEXGW_ARGS=\"--listen 0.0.0.0:4014\"' > /etc/default/ivx-flexgw-sim && "
             "systemctl restart ivx-flexgw-sim", check=True)
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                s = socket.create_connection(("127.0.0.1", 14014), timeout=5)
                f = s.makefile("rwb")
                hello = json.loads(f.readline())
                break
            except (OSError, ValueError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.5)
        assert hello["protocol"] == 2 and hello["catalog"]["vss"] > 1000
        f.write(b'{"op":"vss","seq":9,"values":{"Vehicle.Speed":12.5}}\n')
        f.flush()
        while True:
            m = json.loads(f.readline())
            if m.get("seq") == 9:
                break
        assert m["accepted"] == {SPEED: 12.5}
        veh.wait_vss(SPEED, lambda x: x == 12.5)
        s.close()
    finally:
        emu.exec("echo 'IVX_FLEXGW_ARGS=\"\"' > /etc/default/ivx-flexgw-sim && systemctl restart ivx-flexgw-sim",
                 check=True)
        veh.wait_connected(timeout=30)
        wait_claimed(veh)


def test_can_route_through_the_images_mapper(veh):
    veh.release(SPEED)
    cat = {s.name: s for s in veh.can.catalog().signals}
    assert "PT_VehicleSpeed" in cat
    veh.can.set(PT_VehicleSpeed=55.5)
    veh.wait_vss(SPEED, lambda x: abs(x - 55.5) < 0.05)
    veh.can.release()
