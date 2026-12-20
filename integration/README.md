# M0 integration evidence

The [scenario inputs](scenarios/m0.json) are ordered test stimuli for the
[host simulator](https://github.com/ivx-dev/ivx-experience/pull/1).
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

## Reports

`scripts/run-host-tests` produces `reports/host.json` with run ID, UTC interval,
candidate SHA, modified flag, profile, source and wheel lock digests, pinned
repositories, host tools, descriptors, trace digest and check results. The
source map includes the three Q6A-only pins even in a host run. Only the
selected sources are fetched. `reports/traces.jsonl` contains one synthetic
V1 trace per case. Compare the trace SHA-256 across clean runs. Run IDs and
timestamps vary. A failed preflight exits nonzero before a new host report.
CI additionally retains logs and caller SHA for seven days.

Only promote evidence from a clean checkout. Preserve the exact build, tier,
authority, sanitized artifacts, reviewer and rerun trigger using the
[VAL run form](https://github.com/ivx-dev/ivx-docs/blob/3efeb7bca8a8164ead4525912a0c242125ebd129/validation/run-record.md).
A new source set starts NOT_RUN. Do not include real identities, contacts,
locations, secrets or voice samples. A host pass does not close a board gate.
