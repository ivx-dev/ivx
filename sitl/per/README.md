# PLT-COM-T07, Theia's half

`scripts/ci per` runs the locked Theia's `per` against the etcd release the image ships, and checks what T07 asks of
PER: "unavailable etcd at boot, volatile write not durable, restart and verified resynchronization". It is evidence
on the locked Theia, **not the gate**. T07's last words, "fail closed for permissions and mappings", need IVX's own
PER configuration class (M1), so T07 stays BLOCKED in the [G0 ledger](../../integration/g0.md).

## What runs

- **per** is built from a checkout of the locked Theia commit with its vendored `etcd-cpp-apiv3` submodule at the
  gitlink that commit names. The bootstrap does not fetch submodules, so the script makes that checkout itself.
- **etcd** is the release that meta-ivx's `ivx-etcd` recipe names, at the locked meta-ivx commit. The script reads
  the version and the amd64 sha256 from the recipe, downloads the tarball and checks the hash.
- Both run in a private network namespace (`unshare -Urn`), so TIPC names and port 2379 are the run's own. On
  GitHub's runner the workflow first allows unprivileged user namespaces.
- `run_t07.py` talks to per as a TIPC client generated from Theia's `system/services/per/package.art` (Artheia's
  probe), and reads and writes etcd directly through its HTTP gateway.
- Theia's own `services/per/test/per_etcd_outage.py` also runs on the same two binaries. Theia's CI does not run it.

## Steps and checks

| Step | What happens | Checks (T07's words) |
|---|---|---|
| A | per starts with no etcd; a read and a write follow | per stays up and says it is degraded; both are answered "store unavailable" (status 4), the write is refused |
| B | etcd starts | per reaches it; the refused write is in neither etcd nor per; a key never written reads as answered and absent (status 0, `mod_rev 0`); a new write lands in etcd at the revision per gave |
| C | per is killed (SIGKILL); the key changes in etcd; per starts again | the new per serves etcd's value at etcd's revision; registering again delivers the change made meanwhile, and later changes after it; per ends cleanly on SIGTERM |

**Negative:** the same run with `THEIA_PER_BACKEND=mem`, so PER accepts writes into memory and loses them with the
process. It must exit 1.

## Findings (recorded, not judged by T07's words)

The run records each as `seen` or not, so a change in Theia shows up:

1. A write refused because etcd is away is answered as a lost compare-and-set race (status 1). Seen on Theia
   `e99e18e0` and `bfa3cb40`; fixed in `9f76ff12`, which answers status 4.
2. A read while etcd is away is answered exactly as a key that was never written. Seen on the same two; fixed in
   `9f76ff12`: the reply has a `status`, and 4 means that the rest says nothing. A reader of permissions or mappings
   fails closed on a status other than 0 and on a call without a reply. This is the input to the M1 PER class.
3. per keeps no subscription across its own restart, and nothing tells a subscriber that it restarted. Registering
   again works. By design, says Theia: a subscriber repeats `WatchConfig` (s-e6ae0573).

## Not run

- Fail closed for permissions and mappings: IVX has no PER configuration class for them yet (M1).
- per's in-memory fallback when the etcd client cannot be created. This is read in the code only.
- per as a child of the supervisor. T01's workspace has no services, so this run starts per by itself.

## Outputs (`reports/per/`)

| File | Contents |
|---|---|
| `t07.json` | Steps, checks, findings and what was not run |
| `t07-per.log` | per's own log |
| `t07-mutant-mem.json` | The negative run |
| `theia-outage-test.log` | Theia's own outage test |
| `pins.json` | etcd version and sha256, the recipe path, the Theia and etcd-cpp-apiv3 commits |
| `per-build.log` | The Bazel build of per |
