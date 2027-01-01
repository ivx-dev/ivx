# ivx-emu: the IVX emulator's window, control service and test library

## For who tests the car's screen: the emulator's window

    ./demo start          # in integration/emu: the window, the guest in it, the maps' disk of this machine, a simulated car in Cluj-Napoca
    ./demo stop           # or close the window: the guest ends with it; its disk stays for the next start
    ./demo start --fresh  # a new disk with the newest software. What was in the old one goes, Nina's key too
    ./demo start --bundle FILE.mender     # that software and not the newest (with --fresh when there is a disk with another)

![The window: the car's screen with its Navigation guiding, the toolbar with both dials at its side, and the extended controls with the drive that is played](window.jpg)

The window is there at once and says how far the guest is. The first start also lays the software on the disk, which takes a
minute or two more than a later one; how long, is by the machine's load.
The first time the command makes a Python with what the window needs (`requirements.txt`, some 350 MB, once).

| | |
|---|---|
| the car's screen | the mouse is a finger. Click it once and what you type goes there; no button of the toolbar takes the keyboard away. **Ctrl and a drag** is two fingers. Make the window larger and the picture grows with it |
| power, restart | off and on (its disk is kept; after a second press the power is cut), and again |
| the two loudspeakers | the volume in the car, which is the left dial turned (in a page that has asked for both dials, the page's) |
| the loudspeaker struck out | this machine does not play the car's sound; grey when it never does |
| the camera | a picture of the car's screen, into `~/Pictures/ivx-emu` |
| ← → | the pane at the left one size smaller or larger, as by two fingers. For nothing while no pane is open |
| Nina | a sentence to her, typed |
| ⋯ | the extended controls, a list of pages: Location (below), the car's data, the steering wheel, the motion sensors, VSS, the dials, the VM, the guest's shell, the trace |
| **Left**, **Right** | the car's dials: the mouse wheel over one, or a drag round it, turns it; a click presses it. Or its three buttons: back, press, forward |
| the last lines | whether the car's computer runs, and whether the simulated car stands or drives |

**A drive: ⋯, Location.** Search for a town, a street or a place, or click on the map: the way from where the car is comes at once.
Or press "The route that Navigation has now", when a destination was chosen in the car. Then play, pause, stop, x1 to x10 (also on the
way), and again from the start. With "Navigation in the car guides there" the car's Navigation is given the place at Play, which takes
some five seconds. The bar at the bottom says what the car is told: DRIVING, and it lets nobody
type; PARKED, and it does. At the end and after stop it is parked where it came to. "Car there" puts it at the chosen place without a drive;
the way can be saved as GPX, and a GPX or KML file loaded. Pause holds all signals as they are, the speed too. x10 is ten times
the way in the same time: `Vehicle.Speed` says what the car would drive, not ten times that.

`./demo start --headless` runs a guest without a window; `./demo window` puts the window to it later, and closing that one leaves the
guest. A guest that was started with QEMU's own window, before 26 December 2026, cannot be taken over.

**Its logs** (`/data/ivx-log`, Theia's log service and every program that logs through it) are copied to `logs/` in the run directory while the
guest runs, about every 10 s, by a process of their own (`logcopy.py`, its own lines in `logcopy.log`): the guest's kernel mounts no share, so the copy
goes over ssh, one connection kept for every pass, and in the guest it only reads (find, tar). `logs/` is a mirror, as big as the guest's folder: what
the guest rotated away goes here too. It stays when the guest is off or unreachable, and a guest without the folder is no error. Folders are 0700,
files 0600, for this machine's account; links, and names with `..`, are never taken or written through. `start --no-logs` starts without it;
`demo logs` starts it for a guest that runs already (with IVXEMU_DEMO_RUN and IVXEMU_DEMO_PORT of that guest; the owner's guest only with --owner),
`demo logs --stop` ends it. It ends with the guest.

**Which software it is** is said in the first line of `start` and in the window's title. An image is a base without the application, and
the application is a bundle for it (`software.py`). `start` takes the newest whole bundle, `first-STAMP`, and the base with its stamp, else the newest
base with its Theia; it is laid by the unit's own update module from a file, with no server, and committed. A disk whose bundle was not laid to its
end is not gone on with. When the module takes a bundle out again or refuses it, the guest goes on empty, `start` says why in one line and ends with code 4; all the module said is
in `bundle.log` in the run directory. Each failed laying leaves its logs and the reason there in a folder of its own, `failed-DATE-TIME`, which
no later start touches. The bundles up to first-20261226101427 are held back, since the last one's Navigation crashes when its window is made wider: until there is a newer one, the newest whole image starts, as it was built each
time. A newer bundle than the disk has is said at the start and not laid by itself. The folders are `IVXEMU_IMAGES` and `IVXEMU_BUNDLES`
(`places.py`). With software that has no wake word (package `nina-wake`) the microphone is off, and `start` says so: Nina would listen to the room all the time.
`IVXEMU_RTC_BASE=2026-01-01` (an ISO date, or a date and time, in UTC or with its offset, which is turned into UTC) starts the guest's hardware clock there, and it runs on only while the guest
runs (`-rtc base=…,clock=vm`); with KVM the guest then has no kvm-clock (`-cpu host,-kvmclock`), which would give it this
machine's time and leave the hardware clock unread. This is for a test of a cold start without a clock, as a Pi has none. Unset, the clock is this machine's; a word that is no date is refused (`vm.py`).

How it is made: `window.py` (PySide6) is one process with the toolbar, the extended controls and the control service (on a socket
file in the run directory, on no port). QEMU has no window: `-display egl-headless` leaves it the graphics card, and `rfb.py` takes the
picture from its VNC server, on a socket file too. QEMU 6.2 gives a picture every 30 ms at most. Measured on 26 December 2026
(1280x400, a load of 25 to 50 on 32 cores): 33 pictures a second drawn, 59 ms from the end of a click to the changed picture on the
window (median of 20, 79 the worst).

The Location page: `maps.py` reads the maps' disk that the guest has too, and only reads it: names, roads and the map are copied once, 0.9 GB,
to `~/.cache/ivx-emu/maps`. The way is worked out by Valhalla's own program on the same tiles, of the release that made them and that the
guest's Navigation has (`engine.txt`; 40 MB, fetched at the first route into `~/.local/share/ivxemu`, the only thing it asks of the network).
`mapview.py` draws the map, `journey.py` plays the drive with `player.py` through the simulated car into the Databroker, two samples a second,
and tells the guest "driving" and "parked". Navigation has no operation to be given a place: the file of what it goes on with after
a crash is written and its process killed, as case E17 does. A window that is killed in a drive: the signals end by their term, and the
next window says "parked". `demo car gpx` is refused while a guest has a window.

The icons are Google's Material icons (Apache-2.0, `icons/LICENSE`). Of the Android Emulator only the manner was taken: its toolbar's
source (`tool-window.cpp`) is GPL-2.0, not Apache-2.0, so no line of it is here.

## The service and its older toolbar

Modelled on the Android Emulator: the guest display is QEMU's own window, with a narrow
toolbar docked beside it and an extended-controls window behind its "⋯" button (signals
only). The panel and the tests both drive the emulator through one gRPC service
(`proto/ivxemu/v1/emulator.proto`; this directory is the Python package `ivxemu`).

    .venv/bin/python -m ivxemu.service --start      # QEMU, the dials, the gateway link, the console, the toolbar
    .venv/bin/python -m ivxemu.panel [--extended]   # the toolbar again (if closed); --no-toolbar: only extended
    IVXEMU_KEEP=1 .venv/bin/python -m pytest -q ivxemu/tests     # tests (start the VM fresh without KEEP)

Run from `integration/emu`. The machine's own places (image, PKI, Mender server) come from `IVXEMU_HOME`,
in the environment or in `integration/emu/local.env`: see `places.py`.

The venv: `python3 -m venv .venv && .venv/bin/pip install grpcio grpcio-tools PySide6 kuksa-client pytest`;
the toolbar follows the guest's window with `xdotool` (X11).

| Android Emulator | here |
| --- | --- |
| toolbar: power, volume, back/home, screenshot, "⋯" | toolbar: power, reset, volume up/down/mute, voice, previous/next (the steering-wheel switches), screenshot, snapshot, the two rotary knobs, "⋯" |
| Car data (VHAL over the "car" pipe) | Car data (VSS): power state, gear, speed, engine, pedals, steering, indicators, lights, doors, belts, fuel, battery, range, temperatures, telltales; the gateway's feed on/off (gateway loss) and cycle |
| — | Steering wheel: every `Vehicle.Cabin.SteeringWheel.Switches.*` leaf, on while held |
| Location (point, GPX/KML route), Virtual sensors | Location & motion: GNSS point and heading, GPX/KML route playback (with the speed), the IMU |
| VHAL properties | VSS: every leaf of the Databroker's catalog (filter, by type), its value and age, the HMI's request per actuator; set or release any leaf; the actuator provider and echo |
| — | CAN mapper: the image's DBC route (signals, raw frames) |
| Car rotary | Rotary: the two Godwit dials (knob, turn, press, hold, plug), what the head unit shows on them |
| Snapshots, Bug report | VM (start, stop, reset, snapshots), Guest (a shell), Trace (every event, recordable) |
| console (telnet localhost 5554) | console: `nc localhost 50071` (`console.py`), token in `~/.ivx_emu_console_auth_token` |

`--page VSS` opens the extended controls on a page.

- `vm.py`: QEMU (qcow2 overlay on the base image, QMP, serial log), and the
  console display: one size/refresh for the virtio-gpu and the kernel mode, the same
  numbers as the image's `IVX_DISPLAY_*` (meta-ivx-emu weston-ini-conf).
- `demo.py`: the image in a window with this machine's speaker and microphone, to show it to a
  person: `integration/emu/demo start | window | key | say | crash | status | stop`, a guest of its own.
  **Agents and scripts:** a whole image named by `--image` or `IVXEMU_DEMO_IMAGE` starts as it was built each time, and `stop` deletes its disk; a
  disk with a bundle stays in the run directory, some 1.1 GB, until `--fresh` or until it is deleted. With nothing set it is the owner's guest. Set
  both `IVXEMU_DEMO_RUN` (a run directory of your own) and `IVXEMU_DEMO_PORT` (not 2272) for every call. Without them
  `start` and `stop` refuse unless typed at a terminal or given `--owner`, which is for who acts on the owner's word.
- `window.py`, `rfb.py`, `keys.py`: the emulator's window, above; `location.py`, `maps.py`, `mapview.py`, `journey.py`: its Location page.
- `godwit.py`: an emulated Godwit dial (USB HID 303a:4005 over usb-redir).
- `service.py`: the service; `client.py`: the test library;
  `console.py`: the text console.
- `pki.py`: the emulator's development fleet CA and the factory step that gives a
  guest its identity (key made in the guest, CSR signed here, theia's certificate contract)
  and starts the Theia base. `fleet.py`: the local Mender server (accept the device,
  upload artifacts, deploy, wait).
- `gateway.py`: the gateway link (the stand-in's host end); `vehicle.py`: the VSS readback.
- `drive.py`, `player.py`: a GPX file reckoned into the car's signals, and the player of it.
- `tests/`: the vehicle (the catalog, VSS of every kind including arrays and enums,
  unknown/rejected/clamped values, a steering-wheel switch, the HMI's v2 and v1 actuator
  requests with and without echo, gateway loss, a gateway restart, the console, the
  stand-in's TCP socket, the CAN route through the image's mapper), dials (enumeration,
  knob input, head-unit face, replug), the display chain (kernel mode, compositor mode,
  usable area, shell surface, pixels), and the factory base (theia packages, provisioning,
  the services staying up, com's mutual TLS, the agent enrolled, a side package installed
  through it).

## Vehicle signals: the FlexRay gateway's stand-in

In the car the FlexRay gateway hands the signals to the signal mapper, which puts them
into the KUKSA Databroker as VSS. The mapper is the one part that changes from platform to
platform; above it everything speaks VSS. So the emulator injects at that seam: the panel,
the console and the tests address signals by VSS path, and the gateway's stand-in in the
guest (`ivx-flexgw-sim`, meta-ivx-emu) publishes them into the Databroker as a provider
(KUKSA v2 `PublishValue`), as the Android Emulator's car-data page sets VHAL properties
over its "car" pipe:

    panel / tests ──gRPC──▶ service ──virtio-serial org.ivx.flexgw.0──▶ ivx-flexgw-sim ──▶ KUKSA Databroker (VSS)
    console (nc :50071) ──▶ service                       tests on a target ──TCP :4014──▶ ivx-flexgw-sim

- **Every leaf.** The catalog is the Databroker's own (`ListMetadata`): the 1291 leaves of
  VSS 6.0 (AGL), sensors, actuators and attributes, any datatype (enums by their allowed
  values, arrays). The stand-in converts a value to the leaf's datatype, limits it to the
  leaf's range (reported as clamped), refuses what cannot be that leaf (wrong type, not an
  allowed value) and reports unknown paths. Another platform's catalog comes with its
  Databroker; nothing here lists signals.
- **Like a gateway.** What was set is published again every cycle (100 ms) until it is
  released; the feed can be stopped (gateway loss: nothing is published, the Databroker's
  timestamps stop); a restarted stand-in gets the emulator's values back.
- **The vehicle for the actuators.** The stand-in provides (KUKSA v2 provider stream) the
  actuators no other provider claims (640 of 646 here; AGL's own providers keep theirs),
  and reads the targets written through the v1 API (what AGL's Qt apps do; read-only, so
  AGL's v1 services still get them). Every request the HMI makes is reported (`targets`,
  the VSS page, trace `gateway actuate`); with echo on the vehicle follows it, with echo
  off a test answers itself.
- **Readback** reads the Databroker itself (127.0.0.1:15555, the image's TLS CA and its
  read-only dashboard token), so it shows what the Databroker holds, not what was sent.
- **The CAN route** stays for testing a CAN-based mapper: DBC signals and raw frames on
  can0, mapped by the image's kuksa-can-provider (`emu.vehicle.can`, the CAN mapper page).
  It is off on a platform without a DBC or a CAN interface.
- The stand-in's token (`/etc/ivx-flexgw-sim/`, scope read provide actuate) is signed with
  KUKSA's public development key, which the AGL image's Databroker trusts: emulator and
  development images only.

```python
emu.vehicle.set({"Vehicle.Speed": 50.0, "Vehicle.LowVoltageSystemState": "ON"}); emu.vehicle.gear("D")
emu.vehicle.wait_vss("Vehicle.Speed", lambda v: v == 50.0)
emu.vehicle.wait_target("Vehicle.Cabin.HVAC.Station.Row1.Driver.Temperature")   # the HMI asked
emu.vehicle.feed(False)                                                          # gateway loss
emu.vehicle.can.set(PT_VehicleSpeed=50)                                          # the CAN route
```

The console, for scripts and tests in any language (as Android's on 5554; `help` lists
the commands; an empty token file switches authentication off):

    $ nc localhost 50071
    auth <token from ~/.ivx_emu_console_auth_token>
    vss set Vehicle.Speed 50 Vehicle.Powertrain.Transmission.SelectedGear 127
    vss get Vehicle.Cabin.Door.Row1.*
    vss targets
    gateway feed off
    dial left turn 3

**Tests on a target** (where there is no virtio-serial port) reach the stand-in itself:
with `IVX_FLEXGW_ARGS="--listen 0.0.0.0:4014"` in `/etc/default/ivx-flexgw-sim` it accepts
the same JSON-lines protocol over TCP (in the emulator: host 127.0.0.1:14014). Off by
default: it lets anyone on the network set vehicle signals.

## A drive from a GPX file

`./demo car gpx` plays a drive into a guest of one's own (`IVXEMU_DEMO_RUN`, `IVXEMU_DEMO_PORT`; the owner's guest, by its port or its
run directory, is refused). The place, the speed and the heading are one reckoning along the file's line, one sample a second,
and a sample reaches the Databroker's readers whole.

```
./demo car gpx FILE [SCENARIO] [--rate 4] [--hz 1] [--from T | --at METRES] [--seed N] [--kmh 50] [--epoch file|now]
./demo car gpx FILE [SCENARIO] --dry        every sample as a line, nothing is sent
./demo car gpx status                       state= t= sample= of= m= fault= car=      never a place
./demo car gpx wait t=60 | m=1200 | mark=tunnel | ended  [--timeout S]     0 reached, 1 never will be, 2 not yet
./demo car gpx pause | resume | stop        the car stands still where it is; goes on; parked and released
```

It returns when the Databroker has the first sample; from then on the car is `driving`, and after the end `parked` (`end ready`
in the scenario). `./demo car parked` ends a drive too. The same file, scenario, `--hz` and seed are the same samples; with
`--epoch now` only the timestamps differ. A scenario is a text file; `drive.py` begins with all of its words:

```
seed 7
scatter 4                               # metres, over the whole drive
at t=60  lost for=20 name=tunnel        # no fix: no place, the wheels go on
at t=95  stand for=30 name=light        # speed 0, and still 'driving'
at t=200 gone for=15                    # nobody says the receiver's signals
at m=1200 leave track=wrong.gpx         # another way
```

Beside a Databroker on a developer's machine there is no guest: `ivx-flexgw-sim --port "" --listen 127.0.0.1:4090 --no-actuators`
there, and `./demo car gpx FILE --to 127.0.0.1:4090`, in the foreground. One signal has one provider: the player listens for a
second first, and says nothing where somebody else says them. Only invented or computed routes: a drive that somebody drove is a
person's data and belongs in no repository.

A player that is killed leaves no car that drives: a second process releases and parks, and each value has a term of 3 s in the
stand-in (protocol 3; an older image is refused).

## The factory base and the software installation agent

The image carries the Theia base (IVX-PLT-003): the supervisor and services
(theia-runtime/theia-services, theia's own RPMs built with the image's SDK), the master
role's executor tree, etcd, and the Mender client with the update modules theia-release,
theia-app, theia-swp (Theia releases and apps) and rpm (side packages). The device's
identity is not in the image, so the supervisor waits for it:

    .venv/bin/python -m ivxemu.pki provision        # identity + start the base
    .venv/bin/python -m ivxemu.fleet devices        # the agent asks the local server
    .venv/bin/python -m ivxemu.fleet accept <id>

The server tells devices apart by their network address, so each guest has one of its own, made from its run directory
(`VmConfig.address`; `mac` sets another). Started afresh it is the same device with a new key, to be accepted again.

That is a unit without a pack. A unit that nobody has to accept gets its identity before its first start, on this machine:

    .venv/bin/python -m ivxemu.unit make car-1 car-2 --server 10.0.2.2 --ssh-key KEY.pub       # or --list FILE
    .venv/bin/python -m ivxemu.unit image IMAGE.wic car-1                # IMAGE-car-1.wic, the pack on its boot partition
    # after its first start: its certificate for Theia, and its key for the server
    .venv/bin/python -m ivxemu.unit certify car-1 --ssh root@UNIT -i KEY
    ssh ... cat /security-zone/certs/update.pub | .venv/bin/python -m ivxemu.unit announce car-1 --key -

The image needs meta-ivx-emu's packages `ivx-unit` and `ivx-zone`: its first start takes the pack (device id, a one-use enrolment code, who enters by SSH, the
server's address and certificate) and removes it. No private key is in it: the unit makes its own in its security zone, and they stay
there. `announce` tells the server the public half of the one, and the server lets the unit in. `certify` reads the unit's request for
the other, has it signed and lays the certificate on the unit, whose zone looks at it and starts Theia; asked again it goes on where it
stopped. Only a request with the one-use code of the unit's own pack is signed, so whoever else answers at its address gets nothing.
It keeps the host key of the first answer and refuses another one later; it prints the fingerprint to compare. The unit is
named by its device id, not its network address. `--server` is this machine's address as the unit sees it.

A guest of an image whose zone makes Theia's key ("identity": "station" in the `.sources.json` beside it) is such a unit too, called
`guest-` and its run directory. The demo makes its pack with the disk and has it certified after the first start, by the station that
`IVXEMU_STATION` names; without one the guest runs without Theia, and says why. It then stands in the fleet's register until it is revoked
there, which a deleted disk does not do:

    .venv/bin/python -m ivxemu.shell gone             # guests in the register that no disk has any more
    .venv/bin/python -m ivxemu.shell revoked ID...    # they were revoked: off the list

A real ground station serves only units whose certificate its own vault issued. For those this machine is a station of the fleet:
`IVXEMU_STATION=FOLDER` (its key, its certificate, the fleet's CA) and `IVXEMU_STATION_PAGE=https://...`; `certify` then asks the
fleet, which enters the unit into its register (`ivxemu/station.py`). Without them it refuses, but for a unit of this machine's own
tests: `--local-ca` takes the emulator's CA, which no fleet knows.

#### A tester's machine

An image trusts one CA, and the zone in it refuses every other certificate. A fleet's image is therefore of no use where no station of that
fleet is, and no tester's machine gets a fleet's or a station's key. Such a machine gets an image of its own: the same recipes, with another
folder of public files. It trusts nothing of a fleet, no fleet trusts it, and `-lab-` is in its name.

On the tester's machine, in a folder outside every checkout (the private halves stay there, 0600, and go nowhere):

    umask 077; mkdir -p ~/ivx-lab/release && cd ~/ivx-lab
    (cd IVX/integration/emu && python3 -c "from ivxemu import pki; print(pki.ensure_ca())")      # says where ca.crt is; ca.key stays beside it
    for k in release spare; do
        openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out $k.key
        openssl pkey -in $k.key -pubout -out release/$k.pem
    done
    cp THE-CA.CRT fleet-ca.crt && sha256sum fleet-ca.crt release/release.pem release/spare.pem

Those three files go to who builds, with their sums. There they are a folder of their own, `IVX_FLEET_TRUST_DIR` in the settings of the file
that `IVX_PRIVATE_LAYERS` names, and the image is built with `scripts/build-image emu --build --lab`. That refuses a file that a fleet uses
(what the fleets trust is in `/etc/ivx/fleet-trust` or `IVX_FLEET_TRUST`), and without `--lab` it refuses a CA that is no fleet's.

Back on the tester's machine, with the image, its `.sources.json`, its `.manifest` and the kernel in one folder:

    integration/emu/demo start --fresh --image FOLDER/IMAGE.wic.vmdk --local-ca

`--local-ca` signs with this machine's CA and asks no station. It is never taken by itself, and it refuses an image that trusts another CA.
What is to be installed in such a guest is signed with `release.key` of that folder. Each further machine gets its own image in this way; with
what was built before, only the trust package and the image's last steps are made anew.

One unit that nobody can reach at its first start is made by its name with `--far`: its key for Theia is made here and goes in its pack
with the certificate, and the unit notes where the key came from.
A pack waits in `IVXEMU_UNITS` (default `units/`, 0700) until
`image` has written it and read it back; then the pack, and a far unit's key, are removed there. The image has the one copy: keep it
secret until the unit has started, then delete it. A card written anew after that is a new unit, with another name.

The application comes as a bundle (meta-ivx-emu's `ivx-bundle`; `ivx-bundle-list` writes its list, for a whole one or for one
with only the packages that changed). A single package cannot be sent: it would have no way back.

    mender-artifact write module-image -T ivx-bundle --compatible-types ivx-emu -n NAME -f NAME/bundle -f NAME/ivx-system-ui.rpm ... -o NAME.mender
    .venv/bin/python -m ivxemu.fleet upload NAME.mender
    .venv/bin/python -m ivxemu.fleet deploy NAME <device id>

The server is Mender OSS from ground-station's `mender/server/up.sh` at https://localhost
(docker.mender.io; the guest reaches it at 10.0.2.2); the admin token comes from
`mender-admin.env` in `IVXEMU_HOME` (`places.py`). com's gRPC (mutual TLS) is forwarded to
127.0.0.1:17700; tool certificates: `python -m ivxemu.pki client operator <name>`.

Regenerate the stubs after changing the proto:

    .venv/bin/python -m grpc_tools.protoc -Iivxemu/proto --python_out=. --grpc_python_out=. ivxemu/proto/ivxemu/v1/emulator.proto

## The demo dashboard (`dash.py`)

A page on the laptop beside the car: the car's doors, windows, climate and road as the car
holds them, moments to set (a cold cabin, rain, a busy road, a door open, a tunnel), and a
drive along a route (the car's planned route, or a GPX file) on a map.

- **The ride** (`ride.py`): the route resampled at 5 m; a forward-backward velocity
  profile: a corner's speed from the side acceleration it allows (sqrt(a_lat / curvature)),
  a forward pass that accelerates no faster than the car can, a backward pass that brakes in
  time, with the slope where the route has heights; from standing to standing. "max speed"
  is the cruise speed on a straight.
- **The map**: Leaflet and leaflet-gpx from `dash-vendor/` (their licences beside them).
  The tiles come from OpenStreetMap, so OpenStreetMap sees the area the route lies in
  (the owner's choice).
- **Its safeguards**: it answers only on 127.0.0.1 and only as 127.0.0.1:PORT or
  localhost:PORT (a page elsewhere that points its own name there gets 403); a POST's
  Origin is one of those two; the page runs only its own script (Content-Security-Policy,
  no frames); it sends only its fixed list of signals and gives every one back at the
  start; it logs nothing of the route or the car.

### Starting it on a fresh laptop

Linux, Python 3.10 or newer, a browser; nothing to install (Python's own library only).
The map's tiles need the internet; everything else is between the laptop and the car.

```sh
git clone https://github.com/ivx-dev/ivx && cd ivx/integration/emu
python3 -m unittest tests.test_dash tests.test_ride tests.test_drive   # a minute's check: OK
```

**With the stand-in** (no car: to learn the page, or to show it without a unit).
Two terminals in `integration/emu`:

```sh
python3 -m ivxemu.probe_standin --listen 127.0.0.1:7798       # a made-up car
python3 -m ivxemu.dash --standin 127.0.0.1:7798               # opens http://127.0.0.1:8788/
```

**With the unit by Wi-Fi, or by cable.** The unit's probe (the `ivx-probe` package) is
reached by ssh with the probe's own key, which lets that key do nothing but talk to the
probe. The unit's host key is pinned on the cable's first use; after that Wi-Fi and cable
are checked against it. Wi-Fi is tried first and the cable second:

```sh
python3 -m ivxemu.dash --wifi UNIT.local --cable 192.0.2.10 \
    --key ~/.ssh/ivx-probe --known-hosts ~/.ssh/ivx-probe.known
```

`UNIT.local` is the unit's name on the Wi-Fi, and `192.0.2.10` stands for its address
on the laptop's cable. Both, and the key file, come with the unit from whoever set it up:
never in this repository. Without a link the head line says why ("the car's key is not
the one pinned for it", "no answer on the cable", ...), says what to do, and the buttons
stay off.

**Before the probe is on a unit**, a unit's gateway reached through a tunnel on the laptop
(`--pi-today 127.0.0.1:PORT`, with `--car-tool` for the car's parked, ready or driving word
and `--route-command` for its planned route) does the same. Whoever keeps that unit sets
up the tunnel and those two tools.

**Using it**: "Take the car's route" (or "Open a GPX file"), then Play. The car stands
parked for two seconds at its place, then drives. A second Play at the destination drives
the way back. After a restart the taken route is gone ("no route yet"): take it again.
"The car as at the start" stops the drive, ends every moment and gives back every value the
dashboard changed. End with it, then close the dashboard (Ctrl-C does the same).
