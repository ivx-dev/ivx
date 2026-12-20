# G0 local run evidence · 20 December 2026

**Decision: G0 open.** Candidate `0e6dfd6fbd473ed816974a1623f25878287e52d5` changes the roadmap pin and audit records on top of `6cbc6bc`. The [criterion decisions](../../m0-audit.md) apply to this candidate. Evidence storage in a follow-up commit does not change the tested SHA.

Two independent clean clones on the same x86-64 Linux workstation used separate IVX_WORKSPACE directories and the same host compiler and user-level Bazel caches. DISPLAY and WAYLAND_DISPLAY were unset. Each process had IVX_EXPECTED_SHA set to the candidate. A ran host, sitl and image-plan. B ran sitl and host. Commands are the repository's `scripts/ci <mode>`. Per-run IDs, UTC intervals, exact sources, tool versions, test names and digests are recorded in [A](A.json) and [B](B.json). Bazel 9.1.0 uses protoc 29.6 and nanopb 0.4.9.1. The separate host suite uses system protoc.

| Scope | Result | Observation |
|---|---|---|
| V0/V1 source and repeatability | PASS | All 11 host checkouts matched their locked commits. All 15 recorded digests matched, including the native executable. This does not establish cross-host reproducibility. |
| V0/V1 API and native stack | PASS | Both runs passed five Bazel tests. [Theia and contract checks](checks.txt) include two disposable faults. Misrouting tune to camera and narrowing the request ID each failed as expected. The locked PgClient.hh emits an unused watcher_instance warning. |
| V1 native fixture | PASS | [Native traces](native.jsonl) match byte for byte. Handoff and timeout recovery each produce two tunes and one zoom. The driver supplies the release and provider observations. |
| V1 legacy replay | PASS | [Eight local traces](legacy.jsonl) match byte for byte. Full roadmap S01–S08 on the native path remains NOT_RUN. |
| V0 image planning | PASS | A selected raspberrypi4-64 as reference. radxa-dragon-q6a remains BLOCKED by provider and firmware checks. Neither board was booted. |
| V0 strict graph | FAIL | On B the five tests pass with --lockfile_mode=error. The [full graph](checks.txt) exits 2. A disposable Bazel refresh added 22 lines of pybind11 extension metadata and allowed strict resolution. The change was discarded. |
| Shared CI and V2 smoke | NOT_RUN | No runner, QML smoke, external review or gate promotion for this candidate. |

Local audit only. Independent reviewer disposition remains pending. Keep the two [trace inventories](../../m0-audit.md#scenario-reconciliation) separate when reviewing acceptance.
