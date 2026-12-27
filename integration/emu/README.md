# IVX system tests on the emulator image

One command runs a queue of cases against a named image build, or against the bench board. It leaves a checkable
result for each case. Subject s-223d3b6a (ivx-sitl-emu).

```sh
scripts/ci emu --image agl-ivi-demo-qt-ivx-emu-20261222152314 \
    --artifact aud-graph-check=/path/to/aud-graph-check@5a7e267
scripts/ci emu --image NAME --cases E01,E02 --boots 3
scripts/ci emu --image NAME --target board:USER@HOST --cases E01,E04
python3 -m unittest discover -s integration/emu/tests      # the rig's own logic, no VM
```

It runs only on Pascal, because it needs KVM and the image builds. It is not part of GitHub CI.


Where this machine keeps the image builds and the built tools is never written in
this public repository. Set `IVX_DEPLOY` and `IVX_ARTIFACTS` in the environment, or as `KEY=VALUE` lines in
`integration/emu/local.env` (ignored by git); the environment wins. Unset, a VM run is NOT_RUNNABLE and says which.

## What a run does

- **The image** is found by its build name: `<deploy>/<name>.wic.vmdk`, where `--deploy` defaults to the emulator
  build's deploy directory. A short name links to a stamped build, and the stamped name is the one recorded. The
  kernel is the one built beside it. A name that doesn't resolve makes every case NOT_RUN.
- **Each boot is its own VM.** The rig uses the emulator's own library (`ivxemu.vm`, in [ivxemu/](ivxemu/README.md),
  at its recorded commit), with:
  - a fresh qcow2 overlay, the image as its read-only backing file;
  - no display (headless);
  - the sound card written to a WAV;
  - the slot's ports (PORTS.md), no forwards and no dials.

  The shared `ivxemu.service` is never touched. The run directory lives in `$XDG_RUNTIME_DIR/ivx-sitl/` and is removed
  after its logs are copied.
- **Artifacts** (such as `aud-graph-check`) are given as `--artifact NAME=PATH@COMMIT`. Without that, the rig takes
  the newest `artifacts/ivx-hmi/<commit>/NAME`, and only if its `NAME.sha256` matches. Each one goes into the guest's
  `/tmp/ivx-sitl/` and is checked there by its sha256. A case whose artifact is missing is NOT_RUN.
- **The way in** is the target's, not the case's:
  - The emulator's guest takes root over ssh with no password (the AGL demo image's development setting, acceptable
    on the emulator only). Host-key checking is off for that throwaway guest on 127.0.0.1.
  - The board keeps normal host-key checking: accepted on first use.
- **`--prepare "shell line"`** runs on the target after each boot, before the cases, for at most `--prepare-timeout` seconds (default 120). It is a deliberate alteration,
  used for the demonstration that the rig can go red. It is recorded in `run.json`, and the run's folder ends in
  `-ALTERED`.

## Results

| Status | Meaning |
|---|---|
| PASS | every one of `--boots` boots in a row passed (default 3) |
| FAIL | some boot failed; the result gives the counts and the first reason |
| BLOCKED | every boot found what the case needs absent from the target. The absence is checked, never assumed, and the result says what was looked for |
| NOT_RUN | the case couldn't run on some boot (target not up, artifact missing, the rig's own error, the build machine too busy for a sound case). Never a PASS |

The exit code is 0 only when every case is PASS or BLOCKED. When a boot has a FAIL, its disk overlay is kept in
`reports/emu/last-failed-overlay/` (the last failing boot only; `FROM` names the run), and the result names its path.

**The build machine's load.** A sound case on the VM is timed against the machine's own clock and sound card, so it
is not judged when the machine is too busy: above a 1-minute load of `IVX_EMU_MAX_LOAD` (default the cores' count: 32 on
pascal)
before the case it is NOT_RUN, and a FAIL is not kept when the load rose past it during the case (a PASS is kept).
Every case's `commands.jsonl` records the load before and after (ivx-image, s-63459f43: E03 failed 4 of 6 boots at
load 85-98 on 32 cores, on an image that passes when the machine is quieter).

The default was twice the cores (64) until 23 December. On image 20261222232518, E03's host recording went silent for
2.2 s at load 50-54, and was clean in three boots at load 23-30 (run 20261222T234959Z). So the limit is the cores'
count (ivx-controller, s-223d3b6a), until the highest load with three clean boots is measured. That waits for the
second writer of the radio's StreamMute to be gone (s-231e13df).

**The guest's own load.** The screens and Nina go on loading for some seconds after ssh answers, and sound played then
falls out. E03 therefore waits for three calm seconds in a row (80 % idle), 45 s at most, and writes down each second; a
guest that is never calm is judged as it is. Run alone on 20261225082235, 25 December, load 2 to 3 on the machine: 1 of 6
boots passed without the wait, 6 of 6 with it (5 to 26 s waited).

## Evidence

```
reports/emu/<UTC stamp>-<image>[-ALTERED]/
  run.json                          image (name, vmdk, kernel and its sha256), target, slot, runner and emulator
                                    commits, artifacts (path, sha256, commit), --prepare, summary, exit
  boots/boot-<n>/                   bringing the target up: commands.jsonl, host-qemu.log, host-serial.log,
                                    host-vm-events.jsonl
  <case>/result.json                status, reason, counts, each boot's status
  <case>/boot-<n>/outcome.json      that boot's checks
  <case>/boot-<n>/commands.jsonl    every command: where (host|target), argv, exit code, seconds, its output files
  <case>/boot-<n>/target-journal.txt   journalctl -b from the target
  <case>/boot-<n>/target-pw-dump.json  sound cases
  <case>/boot-<n>/host-speaker.wav     sound cases on the VM: what the sound card played during the case
  E03/boot-<n>/host-duck.{wav,json}   the tool's run alone, its phases, ratios and alignment; host-duck-levels.csv its windows
  <case>/boot-<n>/host-screen.png      screen cases (the compositor's screenshot, or QMP's screendump)
```

Host and target evidence are kept apart: every command's `where`, and the `host-` and `target-` prefixes on files.
`reports/` is git-ignored. A step report puts `run.json`, every `result.json` and one boot's full evidence for each
case on the subject.

## Cases

| Case | Targets | What it shows |
|---|---|---|
| E01 boot | vm, board | PipeWire, WirePlumber and agl-compositor active, AGL's audiomixer disabled and inactive. Unit names are read from the target by family (the image masks `wireplumber.service` and runs `wireplumber@<profile>` instances); "unit not found" is reported differently from "inactive" |
| E02 audio hook | vm, board | `aud-graph-check --hook-check`: a stream nobody registered is muted |
| E03 audio duck | vm | `aud-graph-check`: 9 of 9 checks, with the image's `ivx-audiod` stopped for the tool's run and started again after it (both write the same mutes; the tool names the other's writes, ivx-hmi b2a8284); a service that will not stop or not come back is a red check. Then `wav.py` reads this case's WAV (`host-duck.wav`) against the tool's own `events.txt`: the phases come from the events, with a 0.15 s guard band, never from the levels. The WAV clock is anchored on the radio's first sound and proven on the prompt's two edges (within 0.1 s). Each phase is judged against the reference: own ×0.5, ducked ×0.125, restored ×0.5, each ± 0.01. The 880 Hz prompt must be heard only while ducked. Evidence: `host-duck.json` and `host-duck-levels.csv` The reference's own level is within 1 % of the image before it in `levels.json`, and within 10 % of its own where one is kept; a change beyond 1 % is a finding for the image, never a new level |
| E04 audio duck on the board | board | E03 on the Pi 4, judged the same way. The sound comes from the default sink's monitor on the board (pw-record, a passive tap). The tool must be an aarch64 build: the runner does not install another machine's build, and the case is then NOT_RUN, saying so |
| E05 System UI | vm, board | BLOCKED while `ivx-system-ui` is not in the image. PASS: its unit keeps its process, agl-compositor accepted it on 1280x400 and Home is shown (its own lines), no other shell client runs, `ivx-audiod` knows it, and on the emulator the picture is Home (the accent on the Home entry alone). |
| E06 Nina's window | vm, board | BLOCKED while `nina-car-core` and `nina-car` are not in the image. PASS: her core runs as `nina` and keeps its process, her agent's node says it is up, the System UI started her window (`ivx-nina started`) and the compositor activated it, its process runs, and on the emulator the picture has her window drawn and it does not say "Her core is not there" (`cases/her_window.py` reads both off the picture). The guest as built: no factory step, no key asked for. The lines this case first waited for (`ivx.persona/1 ready … nopos`, `applied`) were the old view's: nothing in the image prints them. Seen: PASS on 3 of 3 boots of 20261224210027; FAIL with her core stopped by `--prepare`. Not judged: that she hears or speaks, her state's word, her picture |
| E08 sound access | vm, board | With mpd playing the image's ringtone in a loop (no network), `aud-access-check` (ivx-hmi `audio/build-graph-check.sh`, from 3e0b765) as `agl-driver` on PipeWire's ordinary socket is refused all three mutes (another client's stream, a role loopback, the hardware sink), and it can't open the manager's socket. CONTROL in the case: root on the manager's socket gets all three done. The audio service's mute of a stream nobody asked for still holds. An image before 20261222215849 FAILS it: there the session could mute mpd |
| E09 Databroker restart | vm, board | `kuksa-databroker` killed with SIGKILL while its clients are connected (a single SIGSEGV from outside doesn't stop it). It listens again within 10 s under a new process, its clients are back within 15 s, and `ivx-flexgw-sim --request v2 …Row1.Driver.Temperature 22.5` is answered within 10 s of the kill (CONTROL: and before it): a recovery bound, asked about twice a second from the kill on, with the time of the first answer and every refusal before it in the check's line. `--prepare 'touch /tmp/ivx-e09-no-provider'` stops the stand-in at the kill: the case must then FAIL at the bound. No `ss` in the image: `/proc/net/tcp`. An image before the reuse-address patch FAILS it (63-75 s) |
| E10 web radio | vm | Run when named. BLOCKED while the image has no web radio. PASS: Theia's supervisor runs (after the factory step below, on the rig's own guest), Home is shown, the radio's process runs and IVI Core knows it, mpd runs, the sound card is quiet before anybody asks; a press on Home's radio card (QEMU's pointer event, no hand) and the radio is heard within 40 s (3 s of sound on the recorded card), `ivx-audiod` wrote a new `aud.focus` line; the same button and the card is quiet from 2 s after it; the System UI kept its process. NOT_RUN when the button's place is not kept for the image (`cases/places.json`) or the guest has no way to the radio's first station: a public stream is not the image's to answer for. Not shown: which station, next, find, the page, Nina's tools, a finger |
| E11 native with the agent absent | vm | Run when named. M1's "native still usable with agent absent". Nina's file is taken out of the supervisor's tree, the tree is read again, and she must stay stopped; the System UI keeps its process and the picture is Home; her window says "Her core is not there"; then E10's press, sound and stop; her file is put back and she must run within 30 s, whatever the case found, and her window has her again within 20 s (seen: 3 s after 6 s away, 6 s after a minute). An image without her is the same case with nothing to stop |
| E12 the audio service with a real player | vm | Run when named; needs the artifact `ivx-audiod-client` (ivx-hmi `//audiod:audiod`) and the factory step. A client of the case's own, with the role Navigation, asks `ivx-audiod` for the turn while mpd plays for the web radio. PASS: a prompt lowers the player to x0.25 ± 0.01 on the recorded card, no further (a double duck), and it has its level back; a turn that pauses the others stops the player itself, and it goes on afterwards; **S04**: paused by hand in the interruption, or before a prompt and a pausing turn, nothing resumes in 6 s. The levels are read of a tone that mpd plays in the station's place. The case's tables are taken out again. NOT_RUN as E10. Not shown: a call (the car's configuration has no role for one), Nina's voice, the page's films |
| E13 the sound's restarts | vm | Run when named. AUD-T24, AUD-T25, AUD-T26 with the web radio playing (E10's press): PipeWire restarted, the WirePlumber instances restarted, the audio service killed (SIGKILL), in turn. For each: the units active again within 20 s and none failed; the audio service has its clients again (the System UI, her core where she runs; not asked of WirePlumber alone, which leaves its process); the radio left playing is heard again by itself within 30 s (IVX-AUD :183 "every lease is suspended until the snapshot is reconciled", :148 resumed while "user intent remains playing"); where it is not, no turn is held for it while quiet and a press brings it back, so the next act starts the same. Failed on the three resumes alone until ivx-hmi `feb1ddd`; passes on 3 boots of 20261225095508. NOT_RUN as E10. Not shown: Nina's voice heard (her core's reconnection is), capture, a call |
| E14 a played drive | vm | Run when named; needs no network. BLOCKED on an image whose `ivx-flexgw-sim` has no `--watch` (before 26 December). An invented drive in the open sea (`ivxemu.player`, five times as fast) with a tunnel, a receiver that goes, a stand, a stale fix and scatter. PASS: every sample reaches a reader of the Databroker in order and whole; the car is said to drive while it plays and is parked after; nobody else says these signals before or after; a player that is cut off is released by the stand-in within its term. The evidence has counts and never a place. Not shown: that navigation guides by it |
| E15 Climate as a plugin | vm | Run when named; needs the factory step, no network. BLOCKED on an image without the plugin `hvac`. PASS: its process runs under the supervisor and IVI Core knows it; to open its view asks the car for nothing (CONTROL); in a third of the screen a press on warmer asks for both front temperatures (that view sets both zones) and for nothing else, cooler for lower ones; the same process afterwards, inside the bound its tree file asks for. What was asked is read at the car's side, from the gateway's stand-in. Not shown: the card, the full view, Nina with it |
| E16 Cabin as a plugin | vm | Run when named; as E15, plugin `cabin-management`. PASS: parked, a press opens the front left door and shuts it; driving, standing not parked, and while State Management is frozen (inside the 8 s until the supervisor replaces it), a press on the door and on the trunk asks the car for NOTHING; the roof is not barred while driving; parked again, the door is asked for (CONTROL). The outcome is judged: the plugin's own check comes first, so `vehicle/link`'s refusal behind it is not reached here and rests on ivx-hmi's unit tests. Seen: E15, E16 and E17 PASS on 3 of 3 boots of 20261225154459 (a local image). Not shown: windows, seats, a real car |
| E17 Navigation as a plugin | vm | Run when named; needs `--maps DIR` (below), the factory step, no network. BLOCKED on an image without the plugin `navigation`, NOT_RUN without the maps. PASS: the maps' disk is mounted read only; a kept place is chosen in the left third and Start pressed while a drive is played (`ivxemu.player`), and it guides; in a tunnel of 20 s it guides on and its turn's sign is grey, out of it the sign has its colour again within 10 s; its process killed while it guides is there again, guides on by itself within 15 s, and its words go on with the drive; inside its bound. Read off the picture by colours (End is red, the sign coloured or grey). Not judged: which turn it says. Known and not judged: a car that turned round on its own route is not told so. Not shown: the search by hand, a voice |
| E18 a part of a larger monitor | vm | Run when named; needs no network and no factory step. The compositor's `activation-area` is set to 1024x320+128,40 in the guest and the compositor started again. PASS: every looked-at point outside of the area is black, Home begins at the area's corner and is drawn to all four sides, and without the setting the picture fills the display again (CONTROL: and before). |

**Run when named.** E10 to E18 are in `cases.NAMED`, not in the default queue: `--cases E10,E11,E12,E13`. These four need the
guest's way to a public radio station, which the default queue does not ask of a machine. Seen: both PASS on 3 of 3
boots of `agl-ivi-demo-qt-ivx-emu-20261224210027` (24 December 2026), and each FAIL once with a fault planted in the
rig's guest by `--prepare`: E10 with the player frozen as it starts (`ExecStartPost=/bin/kill -STOP $MAINPID` for
`mpd.service`): "the radio is heard within 40 s of the press: no sound"; E11 with the System UI bound to her core
(`BindsTo=nina-car-core.service`): "the System UI kept its process when she left".

**E08 comes last** in each boot, whatever order is asked: its control mutes the sound card as root, and what plays after it is
some 25 times too quiet until the next boot (ivx-hmi `audio/README.md`, softMute).

**The maps.** `--maps DIR` (or `IVX_MAPS`) names a folder of this machine, never one of this repository, with three files:
`ivx-maps.img`, the raw disk with the navigation's maps (its label is `ivx-maps`), which every guest of the run gets as a
second disk that it cannot write; `drive.gpx`, a drive on those maps, longer than two minutes; and `places`, the plugin's own
file with one kept place that the drive's start can reach. `./demo start` gives its guest the disk alone:
`--maps FILE`, or else `ivx-maps.img` in the folder `IVX_MAPS` or `~/.local/share/ivxemu/maps`, when there is one.

**The factory step.** The emulator image carries no device identity, and Theia's supervisor waits for one
(`ConditionPathExists=/etc/theia/pki/device.crt`): on the image as built the supervisor never starts, no plugin's
process runs and Home's cards say "Starting…" for good. E01 to E09 do not need a plugin's process and leave the guest
as built. A case that does asks `cases/base.py` for the step the demo tool makes (`ivxemu.pki.provision`: the key is
made in the guest, the certificate signed on the host), with a CA of that boot alone, kept beside the guest's overlay
and removed with it: not the machine's development fleet CA, so nothing else on the machine takes the rig's guest for
a device of its own. Only the rig's own VM gets it; a board without identity is BLOCKED.

**A press.** `ctx.target.press(rec, x, y)` presses and releases the guest's pointer there (the VM's USB tablet, by
QEMU's own events; the board has none and answers None). Where a thing is on the screen is the image's layout: it is
kept per image in `cases/places.json` with who measured it, as `levels.json` keeps the reference level, and a case
whose place nobody kept is NOT_RUN and names it. `cases/sound.py` reads whether the recorded card played. The pointer
is put there first and rests before it presses, 1 s the first time of a boot: a press 50 ms after the first motion of a
pointer that had never moved was lost on 2 of 2 boots (nothing pressed, nothing said), and took on 5 of 5 with the
rest. Whether a first touch of a real screen can be lost the same way is not shown by this: the rig has a pointer,
not a finger.

**A new case** is a module in `cases/` with `ID`, `TITLE`, `TARGETS`, `NEEDS`, `SOUND`, `SCREEN` and `run(ctx)`
returning an `Outcome`. Register it in `cases/__init__.py`. A case uses only `ctx.target.ssh/put/get/press`, the target's
recorder `ctx.rec`, and `ctx.artifacts` (name → path in the target). To send a case, put it on s-223d3b6a.
