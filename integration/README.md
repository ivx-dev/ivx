# M0 integration evidence

The [scenario inputs](scenarios/m0.json) are ordered test stimuli for the
[host simulator](https://github.com/ivx-dev/ivx-hmi/blob/main/experience/attention/replay.py)
(ivx-hmi `experience/attention`, moved from ivx-experience in ivx-m0-close step 1).
The [fixture](fixtures/host.json) seeds the authenticated caller’s request
allocator. IVX-API supplies the device, initial binding, clock and fake radio
scope. Compare every observation with the [expected trace](expected/m0.json)
and replay from fresh state. Maintain expected results by independent review.

| Local scenario | Evidence | Authority |
|---|---|---|
| 01 | Both turns remain FM across a foreground change. Cut through 14 rejects delayed input. Only fresh 15 zooms once. | API-T06, EXP-T03, VAL-IT01 |
| 02 | Loss of a Nina-proposed map binding withdraws the grant. Native FM recovers under 43 with confirmed effect. | API-T07, EXP-T12, VAL-IT31 |
| 03 | Inject active and pending assistant grants in both orders. First ring fences both, including late callbacks. | SEC-T14, VAL-IT07/09 |
| 04 | Manual pause during interruption prevents automatic resume. | AUD-T06, VAL-IT06 |
| 05 | Acknowledgement leaves the old revision visible. Expiry closes the result unconfirmed and invalidates the current state. | API-T05, VAL-IT04/32 |
| 06 | The local observation becomes unavailable at the exact expiry boundary. | VEH-T02, VAL-IT12 |
| 07 | Changing profile denies queued work and drops the dial grant. | SEC-T05, VAL-IT11 |
| 08 | A new radio instance starts idle. Explicit delivery of a queued old turn fails without dispatch. | API §§3–7, PLT-T04 |

These local names identify M0 traces only. Roadmap S08 covers package interruption,
which still needs separate evidence. Cabin freshness, profile permission,
microphone generation and playback are controlled test doubles. The static
radio scope models restart by invalidating the old binding and replacing the
service. New-epoch renegotiation and backend isolation remain separate tests.

## Invariants over the traces

[`invariants.py`](invariants.py) checks six architecture invariants (I1 to I6, listed in the file) over the eight
traces, after the replay in `scripts/ci host`. It reads each result beside its event and neither runs the simulator
nor reads the expected results. A violation fails the run and names the entry. Its last line says on how many
operations each invariant was exercised: I1 to I4 on 6, I5 on 4, and I6 on only 1. Traces 03, 04 and 06 route no
operation; 07 and 08 show only a queued request's ID, which is counted and not checked. `tests/test_invariants.py`
holds a violating trace per invariant. The native stack's trace is not covered yet: it prints counts, not operations.

## Reports

Each `scripts/run-host-tests` attempt records its own
`reports/runs/<run_id>/host.json` under the integration checkout. The report
identifies the run, UTC interval, candidate SHA, modified flag, profile,
selected source revisions, tool versions, lock hashes and check results.
`scripts/ci host` includes the source bootstrap inside the recorded attempt.
A failed checkout or pin check records FAIL for preflight. If the Python
environment cannot start, use the command exit status and log.

A successful replay writes `traces.jsonl` in the same run directory with
one synthetic V1 trace per case. The top-level `reports/host.json` and
`reports/traces.jsonl` mirror the last completed attempt. A failed preflight
clears the top-level trace while preserving previous run directories.
CI retains logs and caller SHA for seven days. Archive each run before expiry.

For a reproducibility check, use separate clean clones and work directories.
Set `IVX_EXPECTED_SHA` to the same full reviewed commit and retain both run
directories. Compare `workspace`, `source_lock`, `descriptor_sha256` and
`trace_sha256`. Compare the trace bytes independently. Run IDs and timestamps
will differ. GitHub pull request runs record the tested merge SHA separately.

Only promote evidence from a clean checkout. Preserve the exact build, tier,
authority, sanitized artifacts, reviewer and rerun trigger using the
[VAL run form](https://github.com/ivx-dev/ivx-docs/blob/41986b2d28d748f2f2ce4af285967f0c017b5223/validation/run-record.md).
A new source set starts NOT_RUN. Do not include real identities, contacts,
locations, secrets or voice samples. A host pass does not close a board gate.
