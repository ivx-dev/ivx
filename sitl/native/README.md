# M0 native stack

Run from the root of the integration checkout on Linux x86-64. The first run
needs network access to the locked Git sources, Bazel and package archives.
Install Git, curl, CA certificates, Bash, Python 3, xz, file, awk, diffutils,
binutils and coreutils; no host compiler is used. Bazel 9.1.0, the AGL 22.0.1
toolchain (GCC 15.3.0, glibc 2.43, from ivx-toolchain), protoc 29.6, nanopb
0.4.9.1 and Python build dependencies are fetched by the wrapper and Bazel. The wrapper ignores personal and system Bazel settings by
default. Set IVX_WORKSPACE to a separate absolute directory for its tool cache.

```sh
scripts/ci sitl
scripts/bazel run //sitl/native:stack
```

The first command runs contract, source, selector and native checks. It then
copies just the ELF into a temporary directory, removes the environment and
compares two runs. Inspect reports/sitl/trace.jsonl, elf.txt and sha256.txt.
The second command runs the native scenario once. Each invocation starts fresh.

## Generated boundary

The source lock selects ivx-docs, Artheia, Theia and ivx-hmi (for L8 attention selection in `experience/attention`).
The input is architecture/interfaces/v0.2 (IVX-API-001 profile v0.2, rulings D1–D10) in the locked ivx-docs repository.

| Build step | Output and check |
|---|---|
| Artheia proto emit and gen-netgraph | Model descriptors and component graph compared with contract.lock |
| Artheia gen-fc for NativeControls | C++ declarations, shared codec registrations, nanopb schema and options, initial handler and state templates, deployment main |
| Artheia gen-routing | Typed LocalRef fields for the five nodes in this composition |
| Host descriptor comparison | Account for the flattened system_ivxapi package and prefixed enum values, then compare the messages and enums against the review profile |
| Native compilation | Assert 17 actual Theia dispatch IDs against the lock and bound every encoded message to 4096 bytes. Ports that carry two message types (`Physical`: RawTurn and FaceReceipt; `Decisions`: BindingDescriptor and BindingWithdrawn; `Grants`: ServiceGrant and BindingWithdrawn) get one generated handler per type |

Inspect the full generated tree with `scripts/bazel build //sitl/native:scaffold`
under bazel-bin/sitl/native/scaffold. Use gen-fc-lib when only the library is
needed. The generated lib headers and codec declarations are build outputs.
The host fixture owns the write-once state and handler extension points in
impl/ and handlers.cc. Bazel never regenerates files into the source tree.

Theia is the Bazel module `pero_theia`, pinned by `git_override` to the
commit in the source lock (`//sitl:source_lock_test` checks that both agree).
The nodes link `@pero_theia//platform/runtime` as Theia builds it, including
its control codec, generated hermetically by Theia's own rules. The radio
snapshot call checks scope: a profile other than the bound one gets no state.
The native driver supplies local startup and shutdown. Artheia's deployment
main expects supervisor services, so it remains a generated reference here.

## What runs

The five generated classes run on Theia GenServer threads. The driver
wires gen-routing references, uses a bounded Radio snapshot call, exercises
the real C++ selector with synthetic claims and delivers typed casts through
local mailboxes. Inputs to the shell round-trip through the actual Theia
codec and nanopb first. FIFO barriers let the driver observe completed
handlers. The native process has no Python, GUI or external service dependency.

The VAL-IT01 fixture supplies the gesture release, receipt cut, provider
observations and logical clock. It holds binding 41 for turns 11 and 12,
blocks 13 during transition, drops 14 at the cut, rejects an old device
session and zooms once for two deliveries of 15. A second run delays the
receipt through expiry and recovers with a fresh grant. Acknowledgement
keeps the previous frequency until fresh state and correlated evidence arrive.

The radio node is an independent fake provider with its own tuner state. The
driver never writes outcomes. For each TuneStep the provider:
1. checks authority (scope, permission, catalogue) before reading any record;
   then the request ID against its records and its high-water mark, the
   deadline, the grant L8 delivered for the control, the sequence range and
   detents, the expected state revision, the band and its capacity;
2. refuses with DENIED and a reason, recorded apart from admitted requests
   (four kept), or acknowledges and applies the step;
3. publishes the RadioChange, then CONFIRMED with the resulting effect
   revision and an evidence ID.

After each tune the driver compares the shell's confirmation with an
independent ReadRadio readback and a ReadOutcome lookup. Three further cases
follow [IVX-INF §5](https://github.com/ivx-dev/ivx-docs/blob/41f4394/design/IVX-INF/IVX_Native_Infotainment_Architecture_v0.1.md):
- **Withheld effect.** The tuner accepts the step and never applies it. At
  its deadline the provider closes the request UNCONFIRMED. The shell
  withdraws the station and stops tuning; nothing is replayed.
- **Stale manual change.** Another actor retunes by exactly one step first.
  The provider refuses the request as STALE. When that change arrives, the
  shell shows the frequency it asked for but does not confirm. The next
  detent, on the current revision, is confirmed.
- **Retry.** A retried request ID gets the kept outcome, with no second
  record and no second tune.

Profile v0.2 adds four cases, one per group of rulings:
- **fast_turns (D5).** Three detents are queued at the shell before the
  provider answers the first (the shell's mailbox is held while they are
  queued, so the order is fixed). The first goes out alone, the other two
  as one request with detents 2 and sequences 12 to 13, sent when the first
  is confirmed with the revision read then. Two requests, three steps,
  nothing refused.
- **receipt_cut (D6).** A receipt with no cut is reported INVALID; a cut
  before a turn already seen is reported STALE. Neither activates.
- **grant_withdrawn (D4).** When L8 replaces the FM binding with a map
  binding it withdraws the Radio's grant, and the Radio refuses a request for
  the old binding on its own, recorded STALE.
- **refusals_recorded (D1–D3).** A refusal is looked up; an ID below the mark
  is STALE and recorded; a spent ID gets its record again, or CONFLICT;
  four more refusals evict refusals only, never the admitted record.

The existing cases also check the v0.2 rules on the way: L8 offers from its
own mailbox and hears DEFERRED at once for the offer made mid-gesture (D7),
and every request's deadline is send time plus the operation budget (D9).
Their output lines are the same as under v0.1.

`python3 sitl/native/mutate.py` reverts one ruling at a time in handlers.cc
and expects the stack test to fail; 10 of 10 were killed on 22 December 2026.
It is run by hand, not by `scripts/ci`.

The generated contract broadcasts the change and the outcome to group
members over Theia pg. This host composition has no pg supervisor, so the
provider casts them to its one local subscriber, the shell.

These fixtures exercise local integration. They do not qualify the physical
barrier, real-time scheduling, remote TIPC transport, pg broadcast,
authorization, a real radio backend or AGL on Pi 4. The Python oracle remains a host test. The existing
eight-scenario replay has its own entry point in `scripts/ci host`.
