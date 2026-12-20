# M0 acceptance audit and execution order

**G0 remains open.** Reviewed the local ivx implementation at `6cbc6bcc61c40d6c1a98ca334e611cfb9a60087f` against [IVX-IMP v0.2 §5.0](https://github.com/ivx-dev/ivx-docs/blob/41986b2d28d748f2f2ce4af285967f0c017b5223/design/IVX-IMP/IVX_Implementation_Roadmap_v0.2.md#50-m0-mandatory-acceptance-criteria--sitl-first) and [VAL-G0](https://github.com/ivx-dev/ivx-docs/blob/41986b2d28d748f2f2ce4af285967f0c017b5223/design/IVX-VAL/IVX_Integration_and_Validation_Strategy_v0.2.md#L257). The original checkout pinned ivx-docs 5c4b5b1. The candidate updates the documentation pin and evidence references only. The upstream diff changes the roadmap alone. No interface lock or acceptance expectation was rewritten.

## Criterion decisions

A missing required capability is a FAIL. NOT_RUN means the named test has no run. BLOCKED requires a concrete impediment. A passing subtest does not satisfy a whole criterion.

| Criterion | Status | Evidence, reuse and reason for decision |
|---|---|---|
| M0-AC01 | FAIL | [C++ stack](../sitl/native/main.cc) is headless. No native QML launch target exists in this revision or the locked ivx-hmi tree. Desktop smoke NOT_RUN. The set-aside PySide branch is outside the candidate. Keep the executable host core GUI-independent and add a separate C++/Qt Quick target at step 5. |
| M0-AC02 | FAIL | [Bzlmod](../MODULE.bazel), Bazel 9.1.0, nanopb, protoc and Python tool inputs are reusable. C++ resolves from the host, with no immutable compiler/sysroot pin. [PR caller](../.github/workflows/host.yml) invokes host only. The [pinned shared workflow](https://github.com/ivx-dev/.github/blob/51fc06ff52a2a96b6f7f4e8cfa22a22690fe2e54/.github/workflows/host.yml) rejects sitl as a mode. Local Bazel success cannot establish clean runner execution. |
| M0-AC03 | PASS | At V0/V1 for IVX-API-001, [Artheia generation](../bazel/contract.bzl), [descriptor check](../bazel/check_fc.py) and [native build](../sitl/native/BUILD.bazel) use the reviewed model. Two output profiles agree after package and enum naming normalization. Producer and consumer compile, all 15 dispatch IDs are statically checked and a narrowed TuneStep.request_id is rejected. Preserve this negative as a CI test. |
| M0-AC04 | FAIL | The actual Theia runtime runs five GenServer nodes. A typed ReadRadio call returns a RadioSnapshot. The fixture uses generated LocalRef routes and real mailboxes. However [the source extension](../bazel/sources.bzl) installs a [custom runtime overlay](../bazel/overlays/theia.BUILD) on a Git repository. The upstream [pero_theia module](https://github.com/perotheia/theia/blob/60e029ec796c860c53fffa669fd1106943b3a189/MODULE.bazel) is absent from the module graph. [rig_ext.declare](https://github.com/perotheia/theia/blob/60e029ec796c860c53fffa669fd1106943b3a189/rules/rig.bzl#L375-L409) takes a manifest module and optional attribute. Running gen-routing alone does not test that integration. |
| M0-AC05 | FAIL | [Handlers](../sitl/native/handlers.cc) link the owner selector, but selection alone is not the whole L8 lifecycle. The driver schedules the offer after turn 12, injects the cut and manufactures both the observation and confirmation. Radio records the request and its snapshot stays at revision 29. No independent provider, authoritative readback or shared desktop path. |
| M0-AC06 | FAIL | The [original eight](scenarios/m0.json) still run via [check_host.py](../scripts/check_host.py) and the Python reference replay. The native executable runs two variants of one path. Task-to-PR-to-CI evidence and complete roadmap coverage are missing. |
| M0-AC07 | FAIL | The [host ledger](g0.md), exact sources and deterministic checks are reusable. No complete candidate-wide CI dossier, fixture validation and reviewer disposition exist. Local reproducibility is supporting evidence. |

## Existing gate obligations

- **Foundations.** The preliminary architecture decision stands. Manifest profiles have an immutable source lock and manifest schema. The three JSON fixture, scenario and expected-result inputs are validated against `schemas/{fixture,scenarios,expected}.schema.json` before replay (host check `inputs`), with one expected result per event; malformed inputs are rejected in `tests/test_workspace.py`. Preserve the existing bad-pin, dirty-checkout and replay rejection checks.
- **CI.** The existing runner configuration covers the prior host and image-plan paths. Verify lint, build and negative tests per initial owner and collect actual PR run URLs for the exact candidate. Pin merged or demonstrably durable revisions before promotion.
- **Hardware and platform.** Retain the device BOM, physical interface and HAL inventory, Vimba investigation and separate BSP plans. The HAL supplier, revision and board evidence are unresolved. No Pi boot, Q6A image, live Nina, vehicle, production IPC security or receiver qualification follows from G0.
- **Evidence.** Preserve run identity, tier, command, full SHAs, normalized trace hashes, tool versions, negative outcomes and reviewer disposition using the [run record](https://github.com/ivx-dev/ivx-docs/blob/41986b2d28d748f2f2ce4af285967f0c017b5223/validation/run-record.md). Local runs have no CI URL. No mandatory external dependency failure has been established. If one occurs, halt the affected path and record the failing revision and reproducer.

## Scenario reconciliation

Keep both inventories. [Roadmap §7 scenarios](https://github.com/ivx-dev/ivx-docs/blob/41986b2d28d748f2f2ce4af285967f0c017b5223/design/IVX-IMP/IVX_Implementation_Roadmap_v0.2.md#L289-L296) require the following additional checks. Replaying a similarly numbered local trace cannot replace them.

| ID | Existing local evidence | Missing integrated assertion |
|---|---|---|
| S01 | 01 and native VAL-IT01 handoff, duplicate, stale and late receipts | Feed the mid-gesture offer into shared binding logic, verify deferral and cut independently of driver ordering. |
| S02 | 02 Nina loss and radio recovery | Revoke card and binding, confirm fresh FM operation and preserve unrelated native input. |
| S03 | 03 ring, both assistants and late grants | Duplicate ring and delayed release, no capture before verified release and answer, no stale grant after end. |
| S04 | 04 manual pause during interruption | Pause before navigation and call, then withdraw both interruptions without resume. |
| S05 | 05 radio acknowledgement and expiry | Nina volume denial, async acknowledgement and old effect after manual revision. Manual state wins. |
| S06 | 06 observation expires | Follow with gateway outage. State remains unknown and write counter stays zero. |
| S07 | 07 queued request denied after profile switch | Reject old cards, contacts, confirmation, rotary lease and stale rebind after fresh profile. |
| S08 | 08 service restart and stale queue | Interrupt package activation and migration. Check compatible package/data recovery or isolation in a simulated journal. Keep service restart as an independent regression. |

### Scheduling of the integrated assertions

Added 2026-12-20 by ivx (subject s-5b7739c0). Revised after review s-5b7739c0 step 1 (finding 2).

**All eight integrated assertions stay mandatory G0 obligations** ([IMP §5.0](https://github.com/ivx-dev/ivx-docs/blob/41986b2d28d748f2f2ce4af285967f0c017b5223/design/IVX-IMP/IVX_Implementation_Roadmap_v0.2.md#L180-L194)):
- An assertion stays open until it is tested through the integrated host path, or the roadmap is formally revised.
- The table below only records when each assertion can be built without inventing a service. It does not narrow the gate, and it is not a waiver.
- An assertion that is not yet tested is NOT_RUN, and G0 stays open while any is.

The eight original traces are independent evidence, not a substitute. They stay in `scripts/ci host`, in CI and locally. [replay.py](https://github.com/ivx-dev/ivx-experience/blob/881b437029137744d69e8705d6d8e1880665cd3f/simulator/replay.py#L155-L159) requires exactly the eight scenarios with matching expectations: omitting S08 makes `scripts/ci host` exit 1 with "scenario inventory mismatch" and publishes no trace.

| ID | Original trace | Integrated assertion | Earliest it can be built without inventing a service |
|---|---|---|---|
| S01 | rerun | NOT_RUN | M0, steps 4a/4b: a mid-gesture offer through the shared owner policy |
| S02 | rerun | NOT_RUN | M0: Nina loss through her actual ports as mapped in [ivx-docs research/nina](https://github.com/ivx-dev/ivx-docs/blob/41f4394/research/nina/README.md), not an invented double |
| S03 | rerun | NOT_RUN | Needs the audio capture owner and phone call service (IMP-WP12/13, M2/M4) |
| S04 | rerun | NOT_RUN | Needs the audio focus service (IMP-WP12, M2) |
| S05 | rerun | NOT_RUN | Nina volume denial, async acknowledgement and an old effect after a manual revision. Radio acknowledgement (local 05, native stack_test) is a different control and does not cover it. |
| S06 | rerun | NOT_RUN | M0 (simulation=true): simulated VSS feed, then gateway outage; state stays unknown, write counter zero |
| S07 | rerun | NOT_RUN | Needs profile identity and contact scope (AI §10, IMP-WP13/15, M3/M4) |
| S08 | rerun | NOT_RUN | Interrupted package activation and migration need the Theia package journal (IMP-WP16, M5). Local 08 exercises service restart, an independent regression, not package recovery. |

## Dependency-ordered work for review

This is a proposed sequence. No agent has been assigned. Every new target below is a proposed acceptance command until implemented. Run Bazel commands via scripts/bazel. Record each command and both positive and negative outcomes with the owning PR, candidate and tier in [G0](g0.md). Do not begin graphical work before the build, contract and runtime evidence passes review.

| Step and owner | Prerequisite and authority | Bounded deliverable and exclusion | Executable acceptance and evidence |
|---|---|---|---|
| 1a · ivx | Accepted docs SHA, IMP-WP01, AC02/07 | Repin docs, pin compiler/sysroot and validate scenario/fixture/expected schemas. Exclude board builds. | V0/V1 · scripts/ci host and scripts/ci sitl on a fresh checkout. Reject bad pins, malformed events and compiler drift before execution. Save toolchain and fixture hashes. |
| 1b · ivx-dev/.github | 1a, IMP-WP02, AC02 | Add a reusable SITL mode with pinned runner inputs and artifacts. Exclude release automation. | V0/V1 · run a sample PR with scripts/ci sitl, fail an unsupported mode and a deliberate test failure. Retain runner logs, hashes and workflow SHA. |
| 1c · ivx | 1b, IMP-WP01/02 | Pin the workflow, connect the PR caller and retain the current host jobs. No new application build. | V1 · scripts/ci host and scripts/ci sitl on the PR merge SHA. An invalid caller pin must fail the workspace test. Attach both job URLs and manifest. |
| 2 · ivx | 1c, IMP-WP03, AC03, IVX-API-001 | Keep .art as authority. Automate schema drift rejection with the reviewed ivx-docs baseline. No alternate IDL. | V0/V1 · test //sitl:host //sitl/native:stack_test //bazel:contract_negative_test. Reject narrowed request ID and miswired tune port. Archive model and descriptor hashes, graph and diagnostics. |
| 3 · ivx | 2, IMP-WP17, AC04 | Consume pinned pero_theia through its module API. Verify rig declaration and generated request/reply. Exclude deployed supervisor, credentials and remote transport. | V1 · mod graph, build the declared rig machine target, test //sitl/native:stack_test. Confirm typed reply and reject a wrong-scope snapshot. Archive graph, rig config, revision and trace. |
| 4a · ivx-experience | 3, IMP-WP04/06, EXP-T02–07 | Expose the same C++ binding policy to both hosts. Exclude rendering and device access. | V1 · test @ivx_experience//:policy_test and a new binding test. Offer during the gesture, drop stale sessions and late ACKs, verify fresh recovery. Retain ordered decision traces. |
| 4b · ivx | 4a, IMP-WP17, AC05, VAL-IT01/04 | Wire shared policy to explicit input, radio provider and Nina doubles. Exclude real hardware and product services. | V1 · test //sitl/native:provider_test. A dial step changes provider state and independent snapshot exactly once. Withhold effect or inject stale evidence and require no confirmation. Record provider counts and revisions. |
| 5 · ivx-hmi | 4b and reviewed steps 1–3, IMP-WP05/06, AC01/05 | Minimal C++ Qt Quick/QML host with the same typed path. No PySide, separate policy or full cockpit. | V2 · run //smoke:cockpit and test //smoke:dial_test in the HMI workspace via Bazel. Verify a visible confirmed tune, blocked late input and no optimistic display on ACK. Save launch log, graph and presentation evidence. |
| 6 · ivx | 5, IMP-WP17, AC06/07, VAL-G0 | Retain the eight originals, close the integrated assertions that can be built (see scheduling above), keep the rest NOT_RUN with G0 open, and publish the reviewed ledger. Exclude device or OTA qualification. | V0/V1/V2 · scripts/ci host, scripts/ci sitl and test //integration:roadmap on two clean clones. Compare all SHAs and normalized outcomes. Require failure on omitted S08, stale replay or trace drift. Link each artifact and reviewer decision. |

In parallel, ivx-device owns IMP-WP07 inventory verification via scripts/ci host. Reconcile the BOM and reject a changed line total. Retain inventory evidence at V0. The ivx integration owner runs scripts/ci image-plan for the separate metadata profiles and verifies unapproved Q6A composition remains blocked. Preflight cannot claim board boot.

## Communication baseline addendum

Authority: [merged PLT-002](https://github.com/ivx-dev/ivx-docs/blob/87e9c9323db182856fe07e265507277758d62759/design/IVX-PLT/IVX_Communication_and_Process_Deployment_v0.1.md#6-build-deployment-and-m0-acceptance). This supersedes the earlier step 3 exclusion of remote transport and supplements AC04/AC07. Earlier audit statuses are historical, not a current reassessment. Preserve AC05 and all eight integrated assertions. Proposed accountable owners below; no new test execution claimed.

| Gate | Owner | Deliverable and evidence | Status on repin |
|---|---|---|---|
| T01 | ivx / WP17 | After local runtime, one Theia supervisor, two restartable PIDs, generated RemoteCodec over AF_TIPC, typed read and async event receiver trace; disable route, no local fallback | NOT_RUN |
| T02 | ivx / WP17 | Pinned upstream gRPC schema, simulated endpoint, typed read, bounded timeout, disconnect/reconnect; endpoint and receiver trace; connectivity only | NOT_RUN |
| T03 | ivx-hmi / WP05–06 | Native Qt fake Presenter, matching L8 decision and view revision in both arrival orders, changed option, stale click, reconnect and native survival; retain AC05 | NOT_RUN |
| T04 | ivx / WP17 | Lifecycle inventory, duplicate owner rejection, child restart and generation fencing | NOT_RUN |
| T05 | ivx / WP17 | Dependency audit and negative unauthorized command, capture and vehicle write tests | NOT_RUN |
| T06 | ivx / WP17 | Fresh pinned host/SITL and separate legacy/integrated S01–S08 evidence, independent reproduction | NOT_RUN |
| T07 | ivx / WP17 | Typed PER with etcd outage, volatile write distinction, restart and resync; fail closed for permissions/mappings | NOT_RUN |

Before M4, ivx-vehicle / WP14 owns VEH-T23–25: synthetic gateway through production mapper, pinned VSS, real KUKSA and observer, stale restart and incompatible mapping rejection. Not an M0 connectivity requirement. No direct etcd application access. Actual Nina and target qualification separate. Do not substitute transports or claim G0 from legacy CI alone.
