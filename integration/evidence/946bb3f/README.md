# Two clean clones of 946bb3f · 22–23 December 2026

The candidate of the [G0 ledger](../../g0.md) is ivx `946bb3f361121aec6897f1ed25fa920efc4f08b3`. These records were
stored in a later commit, which does not change the tested SHA.

**Method:** [`integration/reproduce.py`](../../reproduce.py).
- Each run is a fresh clone from GitHub on the same workstation, checked out at the candidate.
- Each clone has its own `IVX_WORKSPACE`, so it also gets its own Bazel output bases, Theia workspace, toolchain and
  etcd download.
- `IVX_EXPECTED_SHA` is the candidate; `DISPLAY` and `WAYLAND_DISPLAY` are unset.
- Each runs `scripts/ci` sitl, host, remote, grpc, audit and per, one after the other.
- [`integration/compare.py`](../../compare.py) then requires these to be equal: the heads, the dirty count, the exit
  codes, the dependency SHAs, every host check, every digest, and every T0x check's result by name. Pids, times and
  request ids are not compared.

| Run | Started (UTC) | Exit codes | Seconds: sitl, host, remote, grpc, audit, per |
|---|---|---|---|
| [A](A.json) | 23:22 | all 0 | 133, 47, 353, 24, 9, 458 |
| [B](B.json) | 23:39 | remote 1, the rest 0 | 181, 69, 204, 18, 8, 350 |
| [B2](B2.json) | 23:53 | all 0 | 118, 53, 294, 14, 6, 394 |

**B's remote run did not test the candidate.** Its supervisor was refused at start: "a supervisor is ALREADY bound at
TIPC 0x80020001:7 on this host (not from this workspace)". Another stack on the workstation had taken instance 7
between B's free-instance check and its start, while B was building. B's other modes, and every digest, equal A's.
B2 is a fresh clone of the same candidate, run after it. The script now picks the instance as it starts the
supervisor, and moves to the next one on that refusal (a later commit; the candidate is unchanged).

## A against B2: equal ([compare.json](compare.json))

| Scope | Value in both |
|---|---|
| Head, dirty files | `946bb3f`, 0 |
| Dependency SHAs | all 16 lock entries, equal (`dependency_shas`) |
| Source lock | `06a603ec…` |
| Module lock | `7ea32609…` |
| API descriptor | `7c07fd70…` |
| Contract model (v0.2) | `e2e9b746…` |
| FC descriptor | `bfdf3f5a…` |
| Legacy traces (S01–S08, the Python reference) | `b0dc1b37…` |
| Native trace | `7e522eda…` |
| Native scenarios (S01, S02, S05, S06, the rest NOT_RUN) | `50e21543…` |
| Native executable | `a4826d15…`, byte for byte |
| Host checks | all 20 PASS |
| T01 | 32 PASS, by name |
| T02 | 9 PASS |
| T04 | 14 PASS, 1 EXPECTED_FAIL (the held child) |
| T05 | PASS, no problems |
| T07 (Theia's half) | 11 PASS; the same 3 findings seen; the in-memory negative fails the same 8 |

## Pins ([pins.json](pins.json))

`check_pins.py` was run on clone A's tree, and finds 16 of 16 in place:
- every pin of ours (ivx-dev, perotheia) is on its repository's `main`;
- AGL `afc93a6e` is the tag `vimba/22.0.1`;
- meta-radxa-dragon, meta-qcom and meta-mender are on their `wrynose` branches, and meta-lts-mixins on
  `wrynose/linux-firmware`;
- the shared workflow's pin in every caller, and the toolchain and Theia commits in `MODULE.bazel`, equal the lock.

## Hosted ([hosted/](hosted/))

| Workflow | Run | Result |
|---|---|---|
| IVX host (host and sitl) | [51196701449](https://github.com/ivx-dev/ivx/actions/runs/51196701449) | success |
| IVX remote | [51196700279](https://github.com/ivx-dev/ivx/actions/runs/51196700279) | success |

The remote run's results are copied from its artifact:
- [t01.json](hosted/t01.json): 32/32.
- [t04.json](hosted/t04.json) and [inventory.json](hosted/inventory.json): 14 pass, 1 gap.
- [t02.json](hosted/t02.json): 9/9. It reconnected in 2.4 s, after 20 failed reads.
- [t05.json](hosted/t05.json): PASS.
- [t07.json](hosted/t07.json): 11/11, 3 findings. The in-memory negative fails ([t07-mutant-mem.json](hosted/t07-mutant-mem.json)).
- Theia's own outage test passes 6/6 ([theia-per-etcd-outage.txt](hosted/theia-per-etcd-outage.txt)).
- etcd and Theia pins: [t07-pins.json](hosted/t07-pins.json).

## Not shown

- Reproduction on a different machine or by a different user: both clones ran on the same workstation, and the
  hosted run is a third environment for the T0x results only.
- Any board, image or target behaviour.
