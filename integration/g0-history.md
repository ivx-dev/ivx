# G0 run records before the one-candidate ledger (historical)

Moved here from `integration/g0.md` on 23 December 2026 (text unchanged, headings one level down), when that file became the current ledger for one
candidate (ivx-m0-close step 5). Every status and candidate below is historical; the current ones are in
[g0.md](g0.md).

## G0 engineering foundations review

### Current baseline update — PR #10

Documentation lock: [`87e9c9323db182856fe07e265507277758d62759`](https://github.com/ivx-dev/ivx-docs/commit/87e9c9323db182856fe07e265507277758d62759). G0 remains OPEN. All prior run records below are historical. Fresh host, SITL and image-preflight CI required on this candidate; independent clean-checkout reproduction and reviewer disposition remain outstanding. See [communication work queue](m0-audit.md#communication-baseline-addendum) for PLT-COM-T01–07. No new runtime passes claimed.

See the [M0-AC01–07 audit and ordered work](m0-audit.md) for the SITL-first gate. The eight legacy traces and native integration evidence have distinct scopes.
See [two clean local runs of 0e6dfd6](evidence/0e6dfd6/README.md) for the documentation repin, strict lock failure and negative probes.

**Evidence since the audit (2026-12-20, for review; criterion statuses stay with the reviewer):**

| Commit | Evidence | Bears on |
|---|---|---|
| `c2e5d0f` | Frozen module lock. IMP-WP01, review PASS in s-533effa8. | AC02, AC07 |
| `c300f25` | Hermetic GCC 15.2.0 with static libstdc++; a compiler guard in `scripts/sitl`. A clean room with no host compiler gives the same trace `0a004344…`. | AC02 |
| `1bddf7c` | `scripts/ci sitl` in hosted CI next to `host` ([run 50657299860](https://github.com/ivx-dev/ivx/actions/runs/50657299860)). Shared workflow at `253514c`; component callers repinned. | AC02, AC07 |
| ivx-docs `41f4394` | Nina's external surface against IVX-AI §4 | AC05 inputs, IMP-R05 |
| `092d2a7` | Theia consumed as the `pero_theia` Bazel module (perotheia/theia `6f4c4d99`); [run 50662709767](https://github.com/ivx-dev/ivx/actions/runs/50662709767) | AC04 |
| `d048468` | SITL built by the AGL 22.0.1 toolchain (ivx-toolchain `d3c6b71`, GCC 15.3.0, glibc 2.43); [run 50669425959](https://github.com/ivx-dev/ivx/actions/runs/50669425959) | AC02 |
| `45233fa` | ivx-hmi `6d74395` native C++/QML host smoke pinned ([HMI run 50671521981](https://github.com/ivx-dev/ivx-hmi/actions/runs/50671521981)) | AC01 |
| `92f8c99` | Radio retry admission per IVX-API §6 (s-c36efe64); [run 50676048945](https://github.com/ivx-dev/ivx/actions/runs/50676048945) | AC05, AC06 |
| `f1c349f`, `d81efef` | S01–S08 kept open; replay inputs validated by schema | AC06, AC07 |
| `4df62ac` | Shell holds the gesture; mid-gesture offers deferred (finding 3, host profile); [run 50681240518](https://github.com/ivx-dev/ivx/actions/runs/50681240518) | AC05 |
| `f326da9` | Binaries without output-base paths (ivx-toolchain `29d0b25`); [two clean runs](evidence/f326da9/README.md) with byte-identical native executables | AC02, AC07 |
| `d81efef` | [Two clean runs](evidence/d81efef/README.md) plus [run 50677079955](https://github.com/ivx-dev/ivx/actions/runs/50677079955): traces, locks and descriptors equal. Native executable equal only per output-base path. | AC07 |

Theia is now consumed as the Bazel module `pero_theia` (AC04). The upstream fix is perotheia/theia `6f4c4d99`; ivx switched over in `092d2a7`. See s-5b7739c0 `steps/d-module.md`. All eight integrated scenario assertions (S01–S08) remain open G0 obligations; when each can be built is in [the audit](m0-audit.md#scheduling-of-the-integrated-assertions).

**Historical candidate:** `f326da9`. Its documentation pin is ivx-docs `41986b2`, from the source lock. The Nina study cited above is at `41f4394`, outside the lock.

**G0 remains open.** The [source lock](../manifests/sources.lock.json) pins the
[mandatory M0 documentation baseline](https://github.com/ivx-dev/ivx-docs/commit/87e9c9323db182856fe07e265507277758d62759).
The shared workflow, experience, device and both metadata layers still use
review commits. Before promotion, pin merged commits or document durable
reachable refs, verify availability from a fresh workspace, rerun host and
image checks and record the reviewer disposition. Host success leaves
production qualification separate.

| Criterion | Evidence and remaining work |
|---|---|
| Reconcile P1 findings | [Architecture PR 9](https://github.com/ivx-dev/ivx-docs/pull/9) follows [review 8](https://github.com/ivx-dev/ivx-docs/pull/8). SW 0.4, EXP 0.2, VAL 0.2 and IMP 0.2 were accepted as preliminary designs. API and SEC 0.1 are merged inputs. |
| Immutable manifests | Four profiles share 14 direct Git locks, including three Q6A source candidates. The pinned product layer identifies 34 additional Pi release projects. |
| Reproducible checkout | Bootstrap verifies remote, commit and clean state. [Two clean checkouts of f326da9](evidence/f326da9/README.md) agree on source lock, module lock, descriptors, both traces and the native executable byte for byte; [d81efef](evidence/d81efef/README.md) still differed by the output-base path. |
| Shared CI and build | [Reusable workflow](https://github.com/ivx-dev/.github/pull/1), per-repository callers, CMake build and CTest. Required-check settings and release policies need repository administration separately. |
| Contract compatibility | Generate Artheia graph and protobuf descriptors, compare the checked-in IVX-API lock and execute owner tests. Local typed mailboxes and remote AF_TIPC selected; remote qualification remains open. |
| Deterministic simulation | [Eight host traces](README.md) with repeated replay. Only V1 behavior is demonstrated. |
| Hardware and HAL | [BOM and interfaces](https://github.com/ivx-dev/ivx-device/pull/1) recorded. HAL supplier and exact interface revision remain unresolved below. |
| AGL and targets | [Vimba reference](https://github.com/ivx-dev/meta-ivx/pull/1) and [separate machine profiles](https://github.com/ivx-dev/meta-ivx-bsp/pull/1). Pi 4 reference boot of our image NOT_RUN; the official AGL 22.0.1 Qt demo image boots on the bench Pi 4 ([observation](evidence/f326da9/README.md#board-observation-v0-not-a-build-of-ours)). The AGL 22.0.1 Qt demo image ships Qt 6.12.0, glibc 2.43 and libstdc++ 15.3.0 (image manifest). The release publishes no SDK. Q6A composition BLOCKED. A preflight pass only validates the plans. |
| Evidence conventions | [Host reports](README.md#reports), original acceptance IDs and run-specific artifacts. Require reviewer disposition for promotion. |

### Existing HAL inventory

The locked IVX hardware, HMI and metadata trees and Theia revision were inspected
for a reusable IVX HAL. Theia provides lifecycle and service infrastructure.
Its Artheia and rf-theia gitlinks match the workspace. Neither these sources nor
the [platform research](https://github.com/ivx-dev/ivx-docs/blob/41986b2d28d748f2f2ce4af285967f0c017b5223/research/agl/integration.md#existing-hal)
identify the authoritative IVX hardware interface, backend source or tests.
Absence from this set does not establish that the HAL is missing elsewhere.

| Capability | Candidate evidence to request from the HAL owner |
|---|---|
| Display and touch | Output roles, coordinate transformation, hotplug and availability |
| Rotary controls | Stable identity, ordered input, face acknowledgement, queue cut and reconnect |
| Audio | Playback and capture discovery, profile changes, cutoff evidence and device loss |
| Radio and USB | Device ownership, sample transport, contention and disconnect |
| Compute | Accelerator discovery, missing-provider reporting and CPU fallback |

IVX-PLT must obtain the maintainer, repository, immutable revision, license,
headers or generated interfaces, deployment model, backend list and contract
tests. Add them to the lock before writing adapters. Do not introduce a parallel HAL.
This is an inventory gap. No Q6A boot, live vehicle, Nina process or receiver
is needed for the host milestone.
