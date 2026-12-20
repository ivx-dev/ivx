# M0 host SITL

A headless workstation loop that checks the native dial architecture before
AGL runs on the Raspberry Pi 4:
- One Bazel workspace builds the IVX-API contract from the locked ivx-docs
  model with the locked Artheia.
- It compiles the real L8 selector from the locked ivx-experience.
- It drives one simulated input → service → confirmed-state loop under
  deterministic tests.

The evidence tier is V1 (deterministic host). A pass here closes no board gate.

## Prerequisites

Ubuntu 22.04 or newer on Linux x86-64 with network access for the first build.

```sh
sudo apt-get install git curl g++
scripts/sitl doctor
```

No system Bazel or Python packages are needed.
Everything else is pinned and verified on first use:

| Input | Pin | Verified by |
|---|---|---|
| Bazel | 9.1.0 ([.bazelversion](../.bazelversion), as Theia 60e029e) | SHA-256 in [scripts/bazel](../scripts/bazel) |
| Python | CPython 3.10 (rules_python 1.7.0 hermetic toolchain) | rules_python |
| Artheia, protobuf, textX | [scripts/requirements.lock](../scripts/requirements.lock), shared with `scripts/bootstrap` | pip hashes |
| protoc | 29.6, matching the protobuf 5.29.6 wheel | SHA-256 in [MODULE.bazel](../MODULE.bazel) |
| ivx-docs, ivx-experience, Artheia | commits in [sources.lock.json](../manifests/sources.lock.json) | [bazel/sources.bzl](../bazel/sources.bzl) checks HEAD; `source_lock_test` |

`scripts/bazel` downloads Bazel into `$IVX_WORKSPACE/tools` (default
`../.ivx-work`). It ignores `~/.bazelrc` and `/etc/bazel.bazelrc` so every host
uses the checked-in [.bazelrc](../.bazelrc); set `IVX_BAZEL_HOME_RC=1` to opt back in.

## Build, test, record

From a clean clone of this repository:

```sh
scripts/sitl doctor    # host prerequisites, no downloads
scripts/sitl build     # bazel build //sitl/... and the owner's unit test
scripts/sitl test      # bazel test //sitl:host
scripts/sitl record    # evidence run in reports/sitl/
scripts/ci sitl        # doctor, test and record, as CI would run them
```

`scripts/ci host` is unchanged and still runs the venv-based host suite.

| Target | What it proves |
|---|---|
| `//sitl:ivxapi_contract` | `artheia proto emit` + `gen-netgraph` from the locked `package.art`/`component.art`, then a protoc descriptor set |
| `//sitl:contract_lock_test` | Generated graph, fields, enums and dispatch IDs equal the locked `contract.lock` |
| `//sitl:source_lock_test` | Fetched component commits equal `sources.lock.json` |
| `//sitl:oracle_test` | The 17 ivx-docs IVX-API protocol tests on the Bazel-generated descriptors |
| `@ivx_experience//:policy_test` | The owner's selector unit test, same flags as its CMake build |
| `//sitl:m0_replay_test` | The owner's unmodified `simulator/replay.py` over the eight M0 scenarios. The trace SHA-256 equals `scripts/ci host` (`b0dc1b37…`) |
| `//sitl:headless_test` | The SITL loop: VAL-IT01 cut, no-receipt expiry, receipt versus effect, left probe, reset/repeat, generated types on the path |

## Scenarios

[scenarios/sitl0.json](scenarios/sitl0.json) drives the loop. Each step is one
stimulus. The reviewed results are in [expected/sitl0.json](expected/sitl0.json).

| Step | Stimulus |
|---|---|
| `["turn", "right", 1]` | Encoder report with the next host sequence and signed detents |
| `["turn_delayed", "right", 1]` | Same report, kept in transit; the host counter still advances |
| `["deliver"]`, `["repeat"]` | Deliver the oldest delayed report; deliver the last report again |
| `["press", side]`, `["release", side]` | Encoder button. Releasing the right dial ends the held gesture |
| `["request", "map"]` | Ask L8 (the real selector) for a foreground; propose the resulting binding |
| `["receipt"]`, `["receipt", 41]` | The face applies the current offer with the host's cut; or a receipt for an old revision |
| `["ack"]`, `["confirm"]` | Radio provider: receipt without effect; verified effect with evidence |
| `["advance", 100]` | Move the injected clock. Grants expire at 200 ns |

Scenario 01 is the VAL-IT01 fixture. Tune and zoom counts are 2/0 while the
gesture is held, 2/0 after the old receipt, 2/0 after the delayed turn 14
crosses the applied cut, then 2/1 for the fresh turn 15. Its duplicate does not
zoom again. Run another file with
`scripts/sitl record --scenarios FILE --expected FILE`.

## What runs

| IVX-API prototype | In this loop | Kind |
|---|---|---|
| `policy` Experience | `ivx_select` from ivx-experience `src/policy.cpp`, loaded through ctypes | product |
| `shell` Shell | `Dial` and `Mirror` from ivx-docs `test_protocol.py`: binding barrier, cut, routing | IVX-API oracle |
| `radio` Radio | `Service` from the same oracle: admission, outcomes, confirmation | IVX-API oracle |
| `host` PeripheralHost | Virtual encoders, transit delay and face receipt in [cabin.py](ivx_sitl/cabin.py) | fixture |
| `camera` MapCamera | Zoom-level placeholder in `cabin.py` | fixture |
| L8 claim table, revisions | Two-option claim table and revision allocator in `cabin.py` | fixture |

Every message crossing a port is a generated IVX-API type (`RawTurn`,
`BindingDecision`, `FaceRequest`, `FaceReceipt`, `BindingApplied`, `TuneStep`,
`ZoomStep`, `TuneOutcome`). Calls are in-process. No transport is defined. The
ctypes `Claim` layout mirrors `policy.hpp`, as the owner's `replay.py` does.
The fixture service keeps 256 outcomes instead of the oracle default of 4,
because the frozen clock never evicts. Reset to clear it.

## Theia: exercised and absent

| Theia 60e029e element | Status here |
|---|---|
| Bazel 9.1.0 (`.bazelversion`) | Exercised, same release |
| `rules_python` 1.7.0 and `rules_cc` 0.2.17 (`MODULE.bazel`) | Same versions, used directly. The `pero_theia` module is not a dependency |
| Artheia gitlink | Same commit `d210760` as the lock. `scripts/ci host` checks the gitlink; this build fetches Artheia from the lock |
| `rules/rig.bzl`, deployment manifests | Absent |
| `theia_codegen` (staged protoc 3.21.12 and `grpc_cpp_plugin`) | Absent. protoc 29.6 is used. `contract.lock` compares normalized descriptors, not generator bytes |
| nanopb, aarch64 and Pi sysroot toolchains | Absent |
| Runtime: GenServer and StateM actors, supervisor, NodeRef, `TheiaMsgHeader`, RemoteCodec, TipcMux and AF_TIPC, platform services | Absent. All calls are in-process Python |

## Missing interfaces

These were found while wiring the loop. They are flagged here and not
substituted with new protocol.

1. **Experience has no claim input.** IVX-API v0.1 gives L8 an outgoing
   `BindingDecision` and an incoming `BindingApplied`, but nothing that
   carries activity claims. `ivx_select` takes a private C `Claim` array, so
   the fixture claim table calls it directly.
2. **No C++ codec.** Only `proto emit` is exercised. Artheia's C++ or nanopb
   output for these types is neither generated nor tested. RemoteCodec
   dispatch IDs exist only as `contract.lock` predictions, not actual Theia
   registrations.
3. **Shell and Radio have no product owner.** The binding barrier, cut,
   routing and radio admission exist only as the ivx-docs Python oracle. No
   C++ component implements the `Shell` or `Radio` ports.
4. **No zoom outcome.** `MapCamera` receives `ZoomStep` and returns nothing,
   so a zoom can be counted as routed but never confirmed.
5. **No left-dial binding.** `Mode` carries only `FM_STEP` and `MAP_ZOOM` for
   the right control. Volume on the left dial (HMI §6) has no v0.1 type.
6. **No deployment addresses.** The `tipc` addresses in `package.art` are an
   isolated review profile. No endpoint allocation exists for a target.

## Where the Pi backend attaches

The fixture boundaries are the `component.art` ports.

- **PeripheralHost.** The ESP32 rotary displays replace the virtual encoders.
  A USB host adapter emits `RawTurn` with a device session and sequence, and
  `FaceReceipt` with the applied revision and input cut. The Godwit CrowPanel
  reports (ivx-docs `research/godwit` G7) carry side and signed detents. They
  carry no sequence or applied revision, so the adapter or firmware must add them.
- **Radio.** The L5 radio service replaces the `Service` double and its
  provider callbacks behind `Radio.tune`, `outcome`, `change` and `lookup`.
- **Experience and Shell.** The same `ivx_select` source builds for aarch64.
  The Dial barrier and the claim table need production owners in
  ivx-experience and ivx-hmi before Theia endpoints are allocated.

## Evidence

`scripts/sitl record` is the single-trace command. It writes
`reports/sitl/runs/<run_id>/sitl.json` and `traces.jsonl`, and mirrors the
latest attempt in `reports/sitl/`. The record holds:
- the workspace commit and modified flag
- the source-lock hash and fetched commits
- descriptor, selector, scenario and expected-file hashes
- the trace hash and the repeatability check

The run fails on an invariant violation, a trace mismatch, a lock mismatch
or a reset that does not repeat. [invariants.py](ivx_sitl/invariants.py)
checks the following over the recorded results:
- each sequence routes at most once
- an operation uses an applied revision, beyond that revision's cut
- tune routes only under FM and zoom only under map
- a tune expects the confirmed state
- an acknowledgement leaves the confirmed state unchanged

`headless_test` shows each rule catching a mutated trace.

Expected results ([expected/sitl0.json](expected/sitl0.json)) change only by
review, like `integration/expected`.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `Bazel 9.1.0 is pinned for Linux x86-64 only` | Use an x86-64 Linux workstation. aarch64 hosts are not covered by the pin |
| SHA-256 mismatch while downloading Bazel | Interrupted or altered download. Delete `$IVX_WORKSPACE/tools/bazel-9.1.0-*` and retry |
| Remote cache or resource warnings from a personal rc | `scripts/bazel` ignores it. Leave `IVX_BAZEL_HOME_RC` unset |
| `git fetch` of a locked source fails | Network or GitHub access. The lock commit must be fetchable by SHA |
| `missing runfile` | Run through `scripts/sitl` or `bazel run`, not the Python files directly |

## Limits

- **Host only.** Python oracle doubles stand in for the shell and the radio.
  There is no Theia runtime, TIPC transport, firmware, USB, AGL, map assets,
  Nina, audio, phone or vehicle.
- **Frozen clock.** The protocol clock is frozen between explicit advances. The
  oracle's 100 ns window and synthetic FM band apply.
- **Platform and binary identity.** Only Linux x86-64 is pinned. Compiler
  identity is the host's, so selector binary identity across machines is not
  claimed.
