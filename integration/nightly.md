# The nightly runs

Collected by hand with `integration/nightly.py` at 2026-12-25 16:44 UTC. A night is missed when the last scheduled run
is older than its interval and 6 hours; 'not yet' is a schedule whose first night has not come.

| Repository | Workflow | Every | Verdict | Last scheduled runs (UTC, result, run) |
|---|---|---|---|---|
| ivx-dev/ivx | IVX remote (PLT-COM-T01, T02, T04, T05, T07) | 24 h | **not yet** | none |
| ivx-dev/ivx | IVX image-preflight | a week | **ok** | 2026-12-21 11:12 success 50787840003 |
| ivx-dev/ivx-hmi | IVX host | 24 h | **not yet** | none |
| ivx-dev/ivx-hmi | IVX L8 fuzz (outside the pinned toolchain) | 24 h | **ok** | 2026-12-25 09:14 success 51761242730; 2026-12-24 09:01 success 51551117648; 2026-12-23 08:54 success 51291668998 |
