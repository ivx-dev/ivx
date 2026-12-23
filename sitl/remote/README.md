# PLT-COM-T01 on one host: two processes, one supervisor, AF_TIPC

`scripts/ci remote` (it runs `scripts/sitl-remote`) deploys IVX-API-001 profile v0.2 as two processes under one Theia
supervisor and shows, from the receivers' own trace, that the routes the generator writes from the cluster's
connects carry a typed call and its answer and asynchronous events across processes, that each process restarts
alone, and that without a route nothing happens instead. It is the local evidence for PLT-COM-T01
([IVX-PLT-002 §6](https://github.com/ivx-dev/ivx-docs/blob/main/design/IVX-PLT/IVX_Communication_and_Process_Deployment_v0.1.md#6-build-deployment-and-m0-acceptance)).
The in-process native stack (`sitl/native`, `scripts/ci sitl`) stays the regression profile; this does not replace it.

## What is deployed

- **The model:** v0.2's `package.art` from the locked `ivx-docs`, copied unchanged at run time (not kept here).
  [system/ivxapi/component.art](system/ivxapi/component.art) splits v0.2's NativeControls: `Console` (host, policy,
  shell, camera) and `Tuner` (radio). The eight connects between them are the cluster's, so they are
  inter-process.
- **The framework:** the locked Theia (`manifests/sources.lock.json`) as `THEIA_ROOT`, built from source; the
  supervisor's tree as `theia manifest` writes it (`reports/remote/executor.json`: one supervisor, `console` and
  `tuner` under one `one_for_one` group, `permanent`).
- **The behaviour:** only what T01 needs, in the write-once handlers of [apps/Console/impl](apps/Console/impl) and
  [apps/Tuner/impl](apps/Tuner/impl). On a turn the Shell calls `ReadRadio` and then casts `TuneStep` on the same
  connected `RemoteRef`; the Radio answers with `RadioChange` and `TuneOutcome` on one connected `RemoteRef` back.
  Both refs are the generated `netgraph::RadioRef` and `netgraph::ShellRef`. The Radio's session is its pid, so a
  restarted Radio is a new generation and refuses a request made for the old one (STALE). The protocol's own logic
  (D1–D10, S01–S08) is not here; it stays in `sitl/native`.
- **The trace:** every receipt is one JSON line written by the process that received it (`ivx-t01.jsonl`, kept as
  `reports/remote/t01-trace.jsonl`), with its pid. A sender's `sent_tune` line says only that the frame was written;
  it is never counted as delivery.

## The steps

[t01-steps.sh](t01-steps.sh) drives the running stack from outside, with Theia's own `theia cast` and `tdb` and with
`kill -9`, and waits for the receivers' lines:

1. A turn: the Radio receives the call, the Shell its answer; the Radio receives the tune; the Shell receives the
   change and the CONFIRMED outcome, in that order.
2. `kill -9` of the tuner: the supervisor restarts it alone (new pid, same console pid). The Shell's old connection
   fails once; it connects again and the new generation answers.
3. A `TuneStep` for the first generation's session, sent to the new Radio: refused STALE, and the refusal reaches the
   Shell.
4. `kill -9` of the console: it restarts alone; the next turn goes through.
5. The tuner held stopped (`tdb terminate`): the Shell's read fails and it reports no route; no Radio line, nothing
   delivered, nothing done in its own process instead.
6. The tuner started again (`tdb restart`): a new generation answers.

Then the route itself is removed: the cluster's connects are taken out of `component.art` and the code generated
again. The generator then writes no route from the Shell to the Radio, and the Shell does not build.

[check_t01.py](check_t01.py) judges the trace (32 checks) and writes `reports/remote/t01.json`.
[check_t01_test.py](check_t01_test.py) then breaks copies of the same trace one way each (an answer from the Shell's
own pid, an answer while the tuner is stopped, a missing outcome, a stale request accepted, a restart of both
children, Shell lines from the tuner's pid, a Shell that builds without the route): every copy must fail.

## PLT-COM-T04 on the same stack

[t04-steps.sh](t04-steps.sh) then runs on the stack T01 leaves, and [check_t04.py](check_t04.py) judges it and writes
`reports/remote/inventory.json` and `t04.json`.

- **The inventory:** for each process, its executable and arguments, pid and state, its supervisor (strategy and
  intensity), restart policy, the endpoints it owns (TIPC type and instance, and how often each is published), and
  the routes it sends on (the cluster's connects). It is built from the generated `executor.json`, the model, the
  supervisor's `tdb ps`, the processes' command lines and `tipc nametable show`. Theia has no readiness signal of its
  own (a child is "running" once forked), so here *ready* means running with every endpoint it owns published once.
- **A crash after a hold:** T01 leaves the tuner started again after `tdb terminate` and `tdb restart`. It is killed;
  the supervisor should restart it.
- **The stack started afresh,** then **a crash after dispatch:** a TuneStep of 5 detents makes the Radio die after it
  has received the request and before it answers (`kCrashAfterDispatch` in `t01.hh`). Only the tuner is restarted;
  no outcome arrives for that request; the Shell's next turn reads the new generation before it tunes, records the
  lost request as *outcome unknown* (never done, never sent again), and the new generation confirms the next one.
  Fencing of an old generation is T01's step 3.
- **A duplicate owner, by construction:** T04 as the owner decided it on 23 December 2026 (ivx-docs `32be9dd`): a
  duplicate owner is prevented by construction (one address per node in the graph, each program started once by the
  supervisor) and seen by the inventory if one appears. The checks: the generated graph gives every node its own
  address, with one node per prototype of the model; each program is in the supervisor's tree once and started once.
  Then a second `tuner` with the supervisor child's executable, arguments and environment is started beside it,
  outside the supervisor. Since Theia `7b160e82` the runtime looks before it binds: the second one must end with
  exit code 78 (address taken), the endpoint stay published once, and only the supervisor's tuner answer. Until then
  both were bound, and the check was that the inventory saw it.

All of these are met since Theia `bfa3cb40`. On `e99e18e0` a child held and started again stayed held (its
next crash was logged `stopped (held path)`); Theia fixed it (`fix/rig-shutdown-and-permissions`, s-e6ae0573). A
requirement the platform does not meet would be reported as EXPECTED_FAIL with the reason, and one that starts to
pass as UNEXPECTED_PASS.

Seen on Theia `e99e18e0` and Artheia `82dbf93b` and reported (not run again on the merged pair), and no longer a
T04 requirement: the runtime binds a name already published (repaired in Theia `7b160e82`, see above); and `artheia check-addresses`
counts node types, not prototypes, so a model with the Radio prototyped twice passes it.


## Running it

    IVX_WORKSPACE=<work dir> nice scripts/ci remote

It needs AF_TIPC: without the `tipc` module the run reports BLOCKED (exit 3); nothing stands in for it. It takes a
free supervisor instance (`IVX_REMOTE_INSTANCE`, default the first free of 7–15), so it does not touch another stack
on the host. The Python it uses is `scripts/remote-env`: `scripts/requirements.lock` plus
[requirements.lock](requirements.lock), hash-checked. `theia install` would `sudo setcap` the supervisor; the run gives it a `sudo` that refuses, so the
supervisor runs without realtime priority, which T01 does not need.

## What it does not show

TIPC between two hosts or boards, the target's kernel and bearers, timing, security (who may bind or call), pg
broadcast (no node joins a group), or the v0.2 protocol across processes: the shell and the radio here are T01's
minimum, not the native handlers. The handlers reach their peer with the
generated route's plain `connect()`: since Theia `bfa3cb40` it adds the isolated stack's instance itself (the fix of
`02a0898e`, reported on s-e6ae0573), so IVX's own offset (`here()`) is gone.
