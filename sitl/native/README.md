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
The input is architecture/interfaces/v0.2 (IVX-API-001 profile v0.2, rulings D1–D10 with the amendments D4a and D6a) in the locked ivx-docs repository.

| Build step | Output and check |
|---|---|
| Artheia proto emit and gen-netgraph | Model descriptors and component graph compared with contract.lock |
| Artheia gen-fc for NativeControls | C++ declarations, shared codec registrations, nanopb schema and options, initial handler and state templates, deployment main |
| Artheia gen-routing | Typed LocalRef fields for the five nodes in this composition |
| Host descriptor comparison | Account for the flattened system_ivxapi package and prefixed enum values, then compare the messages and enums against the review profile |
| Native compilation | Assert 17 actual Theia dispatch IDs against the lock and bound every encoded message to 4096 bytes. Ports that carry two message types (`Decisions`: BindingDescriptor and BindingWithdrawn; `Grants`: ServiceGrant and GrantWithdrawn) get one generated handler per type; the input stream is one type, PhysicalEvent |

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

Profile v0.2 adds seven cases:
- **fast_turns (D5).** Three detents are queued at the shell before the
  provider answers the first (the shell's mailbox is held while they are
  queued, so the order is fixed). The first goes out alone, the other two
  as one request with detents 2 and sequences 12 to 13, sent when the first
  is confirmed with the revision read then. Two requests, three steps,
  nothing refused.
- **receipt_cut (D6).** A receipt with no cut is reported INVALID; a cut
  before a turn already seen is reported STALE. Neither activates.
- **stream_gap (D6a).** Turns and receipts arrive as one type, PhysicalEvent,
  with a stream sequence the driver stamps per device session as the host
  would. A stamped event that never arrives, and later two events in the wrong
  order, each stop the binding as a missing turn does, although the device's
  own sequence looks whole the first time; a fresh offer resumes.
- **grant_withdrawn (D4, D4a).** When L8 replaces the FM binding with a map
  binding it withdraws the Radio's grant with GrantWithdrawn, and the Radio refuses a request for
  the old binding on its own, recorded STALE.
- **refusals_recorded (D1–D3).** A refusal is looked up; an ID below the mark
  is STALE and recorded; a spent ID gets its record again, or CONFLICT;
  four more refusals evict refusals only, never the admitted record.
- **retry_each_field (D2).** A confirmed request is retried sixteen times,
  each time with one field of TuneStep changed, from a table with one row per
  field; the table's length must equal the field count of the generated
  TuneStep, so a new field without a row fails. A changed scope or
  permission field is refused STALE on authority, unrecorded; a changed
  request ID is a new operation, refused STALE because its sequence was
  consumed; every other field is CONFLICT. The record, the state and the
  effect count never change.
- **l8_withdraws (D7).** L8 withdraws, from its own mailbox, an offer
  awaiting its receipt, a deferred offer, and the active binding. L7 drops
  each: the late receipt applies nothing, the gesture end applies no
  deferral, and the next turn sends nothing.

The existing cases also check the v0.2 rules on the way: L8 offers from its
own mailbox and hears DEFERRED at once for the offer made mid-gesture (D7),
and every request's deadline is send time plus the operation budget (D9).
Their output lines are the same as under v0.1.

`python3 sitl/native/mutate.py` reverts one ruling at a time in handlers.cc
and expects the stack test to fail; with the scenario mutations, 37 of 37 were killed on 22 December 2026.
It builds the stack once per mutation, too slow for every push, so it is not
part of `scripts/ci`: it is run before each M0 close step report, and the
report gives its result.

**D10 is shown only on the sender's side.** The shell sends ZoomStep fenced
by binding revision and device session; the native MapCamera accepts any
ZoomStep and only counts it. The receiver's check comes with the map's first
real consumer.

## Integrated M0 scenarios (scenarios.cc)

`//sitl/native:scenarios` runs the M0 scenarios of IVX-IMP v0.2 §5.0
through the same generated stack and the shared L8 reducer, with explicit
doubles: the host stream, the radio provider, Nina as her own panel
stream (`nina/`, her schema unchanged), and for S05 and S06 an audio
provider and a gateway. The driver only delivers input and
reads; it never sets a node's state to fake an outcome. `scripts/ci sitl`
runs it twice, compares the two outputs, and keeps the result as
`reports/sitl/scenarios.jsonl`. Each scenario prints PASS or NOT_RUN with
its milestone.

- **S01, input switching.** Mid-gesture, the reducer selects navigation. L7
  reports DEFERRED and keeps tuning. At the gesture end it offers the map
  face. The old binding's receipt applies nothing, turns before the new
  receipt do nothing, and only then does a detent zoom.
- **S02, Nina fails.** Her stream opens a session, and her `ui_card` shows
  her card and offers L7 a temporary map binding that names that session.
  The FM grant goes when her binding applies. When her stream ends, L8
  revokes her card and withdraws her binding (`BindingWithdrawn`, `LOST`).
  Then:
  - the next turn does nothing;
  - the host stream is unbroken and the radio is untouched;
  - a card arriving after the end opens nothing;
  - a fresh FM binding gives one confirmed effect;
  - a delayed request under the old binding is refused STALE.

  **Limit:** the native shell serves one control, so "unrelated native
  input" is shown as the unbroken input stream, the untouched radio and the
  working FM binding, not as a second dial. In the oracle, L7 drops Nina's
  bindings itself (`lose_nina`). Here L8 learns of the loss on her port and
  withdraws them; the contract carries no Nina session to L7.
- **S05, denial against confirmation.** Host path, hand-written provisional
  messages, not contract-generated. Nina asks, through her stream's `tool`
  event, for a volume over her ceiling. L8 denies it: a recorded terminal
  outcome (D1), and nothing reaches the provider. She asks again:
  - The provider acknowledges first; her tool result stays pending and L8
    shows no new level.
  - A manual change at the provider then raises the audio state revision.
  - The late effect for the older revision is refused STALE and changes
    nothing, and a later outcome cannot reopen the record.
  - No record is ever CONFIRMED, and the manual level stands.
- **S06, vehicle stale.** Host path, provisional messages. The gateway double
  feeds simulated VSS samples and its session.
  - A fresh sample gives `parked`.
  - The mapping to IVX-EXP §9's values is one function (`car_state`). Only a
    valid, finite, standing and locked sample is `parked`. Standing without
    the park lock, or any non-zero speed (a signed reverse too), is
    `driving`. A non-finite speed, a lock value the mapping does not know,
    or a sample whose quality is not valid (fresh is not valid) is
    `state_unknown`. With speed and the lock alone the double cannot show
    the drive is ready, so it never says `started`. Each rule has a row in
    S06.
  - When its validity passes on L8's own clock, the car's state is
    `state_unknown` (it behaves as driving), and the speed reading is
    unknown, not the old value.
  - After the gateway goes away, and after it comes back with a new
    session, everything stays unknown until a fresh sample of the new
    session; samples from the ended session are refused.
  - The gateway double counts all it receives: two subscriptions, no read,
    no write.
  - There is no write message type at all (IVX-VEH is read-only), and
    `provisional.hh` checks at compile time that every route to the gateway
    carries only a read or a subscription.
- **S03, S04, S07, S08:** NOT_RUN, with the milestone from
  `integration/m0-audit.md`.

`provisional.hh` is ONE header of hand-written messages for S05 and S06,
named provisional. IVX-API-001 v0.2 does not model them, and by
ivx-controller's decision (s-5d76309d) there is no profile v0.3 in M0. Their
fields follow the v0.2 rulings (request ID, scope, expected state revision,
deadline from the budget, TuneOutcome's phases), so they can be lifted into
v0.3 in M1 once the audio port (s-231e13df) and the vehicle projection
(s-6cc9d47a) have settled.

`mutate.py` also breaks one scenario rule at a time (S01 ×2, S02 ×4, S05 ×5,
S06 ×11) and expects `scenario_test` to fail. A mutation that breaks the build
(the read-only gateway check) counts as caught.

`gate_m1.cc` (`gate_m1_test`) is M1's gate as far as this composition can show it: EXP-T01 to T07, T17 and T18, one
case an id, and HMI-T03 within T02. `mutate.py EXP` breaks the rule of each, one at a time. EXP-T01 is shown for the
radio; there is no phone and no player here. The ledger is `integration/g1.md`.

## Transport per connection, today

Every connection runs over an in-process `LocalRef`: a cast or a call into the
receiver's mailbox, in order and never lost. The generated `broadcast_*`
helpers (Theia pg) are not called, and no node calls `pg_join`, so the
generated broadcast path would deliver nothing (IVX-API §2). The native
stack shows the protocol's logic over an ordered, lossless channel; it shows
nothing about broadcast, TIPC or a connected reference between processes. The
choice per connection is M0 close step 4.

| Connection | Messages | Native today |
|---|---|---|
| host.input → shell.input | PhysicalEvent | driver casts on a LocalRef, stamping the stream sequence |
| policy.grant → shell.decision | BindingDescriptor, BindingWithdrawn | L8 casts on a LocalRef; L8 sends BindingWithdrawn to L7 from its own mailbox (l8_withdraws) |
| policy.service → radio.grant | ServiceGrant, GrantWithdrawn | L8 casts on a LocalRef |
| shell.applied → policy.applied | BindingApplied | cast on a LocalRef |
| shell.face → host.face | FaceRequest | cast on a LocalRef |
| shell.tune → radio.tune | TuneStep | cast on a LocalRef |
| shell.zoom → camera.zoom | ZoomStep | cast on a LocalRef |
| radio.change → shell.change | RadioChange | cast on a LocalRef (the contract's broadcast is not used) |
| radio.outcome → shell.outcome | TuneOutcome | cast on a LocalRef (the contract's broadcast is not used) |
| radio.lost → shell.lost | RadioInvalidated | the driver casts it to the shell |
| shell.read → radio.read | ReadRadio → RadioSnapshot | call on a LocalRef, by the driver at start and for readbacks |
| shell.lookup → radio.lookup | ReadOutcome → TuneOutcome | call on a LocalRef, by the driver |
| shell.describe → radio.describe | DescribeRadio → RadioOffer | handler returns an empty offer; not called |

These fixtures exercise local integration. They do not qualify the physical
barrier, real-time scheduling, remote TIPC transport, pg broadcast,
authorization, a real radio backend or AGL on Pi 4. The Python oracle remains a host test. The existing
eight-scenario replay has its own entry point in `scripts/ci host`.
