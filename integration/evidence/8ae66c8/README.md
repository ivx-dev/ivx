# Two clean clones of 8ae66c8 · 23 December 2026

The candidate of the [G0 ledger](../../g0.md) is ivx `8ae66c8f1b4fbd1e2a9f5c3032b2be8924ac8b6e`, the owner's stable point M0. These records
were stored in a later commit, which does not change the tested SHA. The method is
[946bb3f's](../946bb3f/README.md): [`reproduce.py`](../../reproduce.py) twice, then [`compare.py`](../../compare.py).

Both clones ran at the same time on one workstation, each with `MemoryMax=8G`, no swap and ten cores of its own
(`taskset`), so Bazel runs ten jobs. A first pair without the core limit was stopped in its first build: 32 jobs in
8 GB made no progress. It produced no record.

| Run | Started (UTC) | Exit codes | Seconds: sitl, host, remote, grpc, audit, per |
|---|---|---|---|
| [A](A.json) | 09:37 | all 0 | 107, 25, 299, 11, 4, 294 |
| [B](B.json) | 09:37 | all 0 | 100, 28, 304, 11, 5, 298 |

Equal in every row of [compare.json](compare.json): 22 of 22, the native executable byte for byte
(`4c6c6b05…`). [pins.json](pins.json): 16 of 16.

Hosted on the candidate: [IVX host 51296938567](https://github.com/ivx-dev/ivx/actions/runs/51296938567) and
[IVX remote 51296937063](https://github.com/ivx-dev/ivx/actions/runs/51296937063), both success. The remote run's results are
in [hosted/](hosted/): T01 32/32, T02 9/9, T04 15/15, T05 PASS, T07's half 14/14.

Not shown: another machine or user for the clones; any board, image or target behaviour.
