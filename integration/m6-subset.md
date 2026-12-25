# M6's subset (IVX-VAL-002 R7): the gate of forty, and the support of each line

The owner, 25 December 2026: "M6's subset - the 40 integration-level cases as the gate." The gate is SW T1 to T7 and the 33
integration cases of VAL §8 (all but VAL-IT17, CarPlay, and VAL-IT24, a cluster and a vehicle). Under each gate line stand
the owner cases it rests on: those it references, those whose row names it, and those added by name for the reason that line
is for. A support line is traced and printed beside its gate line; none of them holds M6 by itself. Tiers as ruled: the Pi 4
for the board; V6 skipped (shown at V1 and on the image with the stand-in); SW T4 for Android Auto alone; SW T7 on the
simulated feed. Out by the owner's decisions and the ruling: CarPlay, the cluster, a vehicle, INF-T07 (no FM receiver is
decided for the Pi 4). Registers at ivx-docs 1c65ce1; made by claudia's subset2.py, recomputed by trace.py.

## The gate

| Id | What | Support |
|---|---|---|
| SW T1 | Run §3 and capture §9 inventories on both boards. Report invariant contract results separately from hardware m | 11 |
| SW T2 | Stop Nina and disconnect the network. Test FM, volume, simulated comfort and rotary feedback. Test navigation  | 6 |
| SW T3 | Pair, reconnect and deny contact access. Answer, reject and end calls. Check duplex audio, metadata and media  | 8 |
| SW T4 | Run §6 separately for CarPlay and Android Auto. Record permitted viewports, touch accuracy, call and mic routi | 3 |
| SW T5 | Test cards, denied operations, task persistence and native fallback. Run VAL-IT07/09 with active and pending c | 2 |
| SW T6 | Reject invalid signatures and missing dependencies. Cut power during activation and migration separately. Prov | 14 |
| SW T7 | Run §8 on simulated and read-only feeds. Confirm stale data handling and zero writes. With remote navigation e | 7 |
| VAL-IT01 | Change radio → navigation mid-rotation, delayed old detents and missing binding ACK | 9 |
| VAL-IT02 | Nina killed while native radio, media and task card are active | 4 |
| VAL-IT03 | Card selection by voice, touch and rotary with reordered options | 2 |
| VAL-IT04 | L5 acknowledges radio/volume command but actual state does not change | 5 |
| VAL-IT05 | Late verified sample after an uncertain retune | 1 |
| VAL-IT06 | Manual pause before call/interruption then reconnect | 3 |
| VAL-IT07 | Same ring on HFP and projection, active or pending capture by either assistant. Test decline and delayed relea | 13 |
| VAL-IT08 | Answer call, lose USB projection, retain eligible HFP | 2 |
| VAL-IT09 | End, miss or decline call. Replay grants for Nina and projected assistant. | 6 |
| VAL-IT10 | External web content requests a privileged native bridge or the microphone, or a client other than the admitte | 7 |
| VAL-IT11 | Profile switch with pending phone contact callback, card and task | 6 |
| VAL-IT12 | Lose or expire KUKSA speed while showing web activity | 3 |
| VAL-IT13 | Climate requests from native app, Nina, dial and simulator | 8 |
| VAL-IT14 | Gateway reconnect or VSS catalogue change | 3 |
| VAL-IT15 | Native UI shell crashes then L8 or Nina crashes separately | 4 |
| VAL-IT16 | USB dial disconnect/reconnect, stale session and touch bounce | 4 |
| VAL-IT18 | Android Auto receiver denies split viewport or loses video | 2 |
| VAL-IT19 | Power cut during signed package activation and reversible migration Gate lines it names: SW T6. | 3 |
| VAL-IT20 | Power cut during irreversible migration, then health failure | 3 |
| VAL-IT21 | Invalid signature, wrong target, stale package or unavailable dependencies | 3 |
| VAL-IT22 | Restart PipeWire and WirePlumber separately while Nina holds the floor | 5 |
| VAL-IT23 | Native media/SDR with phone, network and Nina absent Gate lines it names: SW T2. | 1 |
| VAL-IT25 | Revoke PBAP/MAP/ASR mid-transfer. Inject callbacks during and after cleanup, then restart mid-revocation. | 4 |
| VAL-IT26 | Q6A metadata passes, then exercise boot and rendering Gate lines it names: SW T1. | 1 |
| VAL-IT27 | Equal-rank sources with different local counters, duplicates and session resets. Permute within a cut and acro | 2 |
| VAL-IT28 | Attempt wrong IPC peer, malformed schema, clock mismatch, stale revision, duplicate command | 9 |
| VAL-IT29 | Production image accidentally contains test credentials/remote debug | 1 |
| VAL-IT30 | Diagnostics contain synthetic contact, route, transcript or token | 1 |
| VAL-IT31 | Restore FM after Nina loss. Inject old 41, apply 43 beyond the cut, confirm a turn then turn again. | 5 |
| VAL-IT32 | Lose callback after dispatch, fill outcome slots, refresh provider state and retry an evicted ID | 4 |
| VAL-IT33 | Search and reroute offline, expire fix and invalidate queued guidance | 3 |
| VAL-IT34 | Fail a settings write during profile switch and expire a deferred notice | 3 |
| VAL-IT35 | Hold an unrelated native gesture through Nina loss, then restart L8 separately | 5 |

## The support, under each gate line

| Support | Serves | What |
|---|---|---|
| CON-T10 | SW T1, SW T6 | Suspend, restart or request an update during active sessions |
| PLT-T01 | SW T1, VAL-IT26 | Cold boot and restart both targets |
| PLT-T02 | SW T1 | Compare fake, Pi and Q6A capability suites |
| PLT-T05 | SW T1, VAL-IT22 | Restart PipeWire and WirePlumber separately. Crash a managed worker, then repeat under an update hold |
| PLT-COM-T01 | SW T1 | One supervisor, two independently restartable PIDs, registered AF_TIPC endpoints, generated remote routes, typ |
| PLT-COM-T02 | SW T1 | Using a pinned upstream gRPC schema and simulated endpoint, demonstrate connection, typed read and response, b |
| PLT-COM-T03 | SW T1 | Native Qt/C++ fake Presenter: opposite arrival orders, changed option, stale click, reconnect and native survi |
| PLT-COM-T04 | SW T1 | Inventory process, executable, owner, endpoint, readiness, restart and dependencies; a duplicate owner is prev |
| PLT-COM-T05 | SW T1 | Audit selected direct/transitive dependencies for SOME/IP and ara::com separately from negative tests proving  |
| PLT-COM-T06 | SW T1 | One clean candidate, named by its `ivx` commit (until 25 December 2026: "pinned candidate"); report legacy sui |
| PLT-COM-T07 | SW T1 | PER configuration fault test: unavailable etcd at boot, volatile write not durable, restart and verified resyn |
| CON-T09 | SW T2 | Drop Wi-Fi, Ethernet and Nina independently during local use |
| PLT-T09 | SW T2, SW T5, SW T7 | Withhold consent, replay command after restart, change volume manually, reorder feedback, omit effect revision |
| AUD-T27 | SW T2 | Nina offline |
| AI-T01 | SW T2 | Nina unavailable |
| VEH-T21 | SW T2 | Nina unavailable |
| HMI-T02 | SW T2, VAL-IT02 | Native radio with Nina stopped |
| CON-T01 | SW T3 | Pair, cancel, reconnect, introduce another phone, forget and switch profile |
| CON-T02 | SW T3 | Exercise incoming, outbound, rejected and ended calls with contact access denied |
| CON-T03 | SW T3 | Change tracks, interrupt streaming with guidance and a call, pause manually |
| CON-T04 | SW T3, VAL-IT11 | Revoke PBAP during sync, deny MAP and replay old callbacks |
| EXP-T47 | SW T3, VAL-IT07 | A ring while Nina speaks; then a press of either dial, the dial held by a card, by a plugin's view and by Nina |
| EXP-T48 | SW T3, VAL-IT09 | Her name spoken during a call, alone and followed by a command |
| EXP-T49 | SW T3, VAL-IT09 | A call ends while a question of Nina's was open when it rang; words that would answer it were spoken during th |
| EXP-T50 | SW T3, VAL-IT07 | A ring while Nina holds `Wake`. Then, while it rings: her name alone; her name and a word of the call (answer, |
| CON-T06 | SW T4, VAL-IT18 | Android Auto over USB, then evaluate wireless separately |
| PLT-T08 | SW T4, SW T7 | Suspend during projection, lose gateway and interrupt remote navigation |
| CON-T08 | SW T4 | Reuse an expired surface revision, inject an unsupported rotary event and crash the receiver |
| CON-T07 | SW T5, VAL-IT07, VAL-IT08 | Ring during active or pending capture for each assistant, answer, miss or reject, lose USB mid-call |
| PLT-T06 | SW T6, VAL-IT19, VAL-IT21 | Reject invalid artifact, missing dependency and insufficient recovery space |
| PLT-T07 | SW T6, VAL-IT19, VAL-IT20 | Interrupt activation and migration separately for both recovery strategies, then fail health |
| PLT-OTA-T01 | SW T6 | Resolve each board's image and release manifests. Trace actual mounts, executable paths, libraries, plugins, s |
| PLT-OTA-T02 | SW T6 | Boot offline normally, then with the candidate missing and corrupt in separate runs. Disconnect all remote sto |
| PLT-OTA-T03 | SW T6, VAL-IT21 | Offer stale, wrong-board, unsigned or incompatible sets. Use valid test signatures on payloads violating path, |
| PLT-OTA-T04 | SW T6 | Refuse a partial hold, restart an owner during a hold, request alternate activation and replay an expired prob |
| PLT-OTA-T05 | SW T6, VAL-IT19 | Cut power immediately before and after each durable operation in §3.2, including recovery-pointer publication, |
| PLT-OTA-T06 | SW T6, VAL-IT20 | Interrupt an irreversible migration, then revoke the old version or fail forward recovery. |
| PLT-OTA-T07 | SW T6 | Fail PER durability, lose trusted time or confirmation, repeat reboots and exhaust bytes and inodes separately |
| PLT-OTA-T08 | SW T6 | Restore serviced image and seed on disposable media through each target's independent repair entry with the in |
| AUD-T31 | SW T6 | Package update |
| HMI-T22 | SW T6 | Package update interrupts HMI |
| EXP-T38 | SW T6 | OTA quiescence/restart |
| VEH-T03 | SW T7 | Signal missing at startup |
| VEH-T06 | SW T7 | Gateway disconnect |
| VEH-T23 | SW T7 | Pre-M4 synthetic gateway through production mapper, real broker and generated Observer |
| VEH-T24 | SW T7 | Provider restart with plausible retained broker value |
| VEH-T25 | SW T7 | Mapping/catalogue revision mismatch |
| EXP-T02 | VAL-IT01 | Activity switches radio → navigation |
| EXP-T03 | VAL-IT01 | Foreground changes during continuous rotation |
| EXP-T04 | VAL-IT01 | Binding invalidates during gesture |
| EXP-T05 | VAL-IT01 | Dial descriptor ack missing |
| EXP-T06 | VAL-IT01 | Delayed old-device event after new USB session |
| EXP-T07 | VAL-IT01 | Duplicate/out-of-order encoder sequence |
| HMI-T04 | VAL-IT01 | Switch during active rotation |
| HMI-T08 | VAL-IT01 | Stale/duplicate event |
| API-T06 | VAL-IT01, VAL-IT31 | API-07 · IMP S01, missing face receipt, stale receipt, delayed input or device reconnect |
| HMI-T16 | VAL-IT02, VAL-IT35 | Nina crash during temporary binding |
| EXP-T12 | VAL-IT02, VAL-IT15, VAL-IT31, VAL-IT35 | Nina crashes during temporary binding or unrelated native gesture |
| API-T07 | VAL-IT02, VAL-IT31 | API-03, 07 · IMP S02 and S07, Nina loss or profile switch |
| HMI-T29 | VAL-IT03 | Expand/select card by voice, touch or rotary |
| EXP-T15 | VAL-IT03 | Choice selected via voice, touch or rotary |
| AI-T07 | VAL-IT04 | Backend receipt without effect |
| AI-T08 | VAL-IT04 | Manual media adjustment races with Nina |
| EXP-T18 | VAL-IT04 | Service accepts request but never confirms effect |
| EXP-T19 | VAL-IT04 | Manual volume correction races with Nina |
| API-T05 | VAL-IT04, VAL-IT28, VAL-IT32 | API-05, 06 · duplicate a command, conflict on its ID, reorder receipt and evidence, then expire |
| INF-T03 | VAL-IT05, VAL-IT32 | INF-03, INF-04 |
| AUD-T06 | VAL-IT06 | User pauses during call |
| HMI-T12 | VAL-IT06 | Manual pause before interruption |
| EXP-T20 | VAL-IT06 | Manual music pause then notification/call ends |
| AUD-T16 | VAL-IT07 | Ring during active and pending capture for each assistant separately, inject late grant |
| AUD-T17 | VAL-IT07, VAL-IT09 | Hang-up, missed call or decline |
| AUD-T18 | VAL-IT07 | Answer with delayed backend release |
| AUD-T19 | VAL-IT07 | Call route fails |
| HMI-T11 | VAL-IT07 | Ring during either assistant’s active or pending capture |
| EXP-T21 | VAL-IT07 | Ring during either assistant’s active or pending capture |
| EXP-T22 | VAL-IT07 | HFP and projection emit same ring |
| AI-T14 | VAL-IT07 | Ring with active or pending capture by either assistant |
| SEC-T14 | VAL-IT07, VAL-IT09 | Ring with active or pending Nina or projected capture, then decline or answer with delayed release |
| API-T08 | VAL-IT07 | API-05, 06 · IMP S03–05, dual ring, manual pause, interrupted volume change |
| EXP-T24 | VAL-IT08 | USB projection disconnect during call |
| AI-T15 | VAL-IT09 | Call ends, is missed or rejected |
| EXP-T23 | VAL-IT09 | Call ends, is missed or declined |
| HMI-T27 | VAL-IT10 | Persona view crashes or loses its `panel.v1` connection |
| HMI-T28 | VAL-IT10 | External WebView attempts privileged bridge access |
| SEC-T09 | VAL-IT10 | Untrusted WebView calls privileged native bridge |
| SEC-T10 | VAL-IT10 | Persona view crashes or a client other than the admitted view connects to `panel.v1` |
| SEC-T11 | VAL-IT10 | Card includes QML/HTML/URL as executable action |
| SEC-T12 | VAL-IT10, VAL-IT22 | Nina FSTTM grants itself microphone |
| SEC-T13 | VAL-IT10, VAL-IT22 | Unprivileged process opens ALSA/raw mic |
| AI-T10 | VAL-IT11 | User/profile switch |
| SEC-T05 | VAL-IT11, VAL-IT34 | Switch profile mid-task, card and phone sync |
| SEC-T06 | VAL-IT11 | Deny PBAP but retain HFP |
| SEC-T07 | VAL-IT11, VAL-IT25 | Revoke PBAP/MAP during transfer and deliver callbacks during cleanup and afterward |
| SEC-T08 | VAL-IT11 | MAP body requested without eligible open |
| VEH-T02 | VAL-IT12 | Sensor value frozen past freshness |
| VEH-T14 | VAL-IT12 | Stale speed |
| SEC-T18 | VAL-IT12 | Stale or forged vehicle speed suggests parked |
| VEH-T11 | VAL-IT13 | Read-only write attempt from app |
| VEH-T12 | VAL-IT13 | Read-only write attempt from Nina |
| VEH-T13 | VAL-IT13 | Simulation mode |
| VEH-T15 | VAL-IT13 | Rotary climate adjustment in read-only mode |
| SEC-T16 | VAL-IT13 | Live climate command from Nina, dial and QML |
| SEC-T17 | VAL-IT13 | Simulated endpoint accidentally points to live gateway |
| INF-T13 | VAL-IT13 | INF-02, INF-06 |
| API-T09 | VAL-IT13 | API-02, 08 · IMP S06, expire a cabin observation then request a live adjustment |
| VEH-T04 | VAL-IT14 | Wrong unit, type or VSS path |
| VEH-T07 | VAL-IT14 | Reconnect |
| EXP-T30 | VAL-IT14 | Gateway disconnect |
| PLT-T04 | VAL-IT15 | Stop Nina, L8, persona renderer and content renderer separately |
| EXP-T32 | VAL-IT15, VAL-IT35 | L8 restart mid-card or gesture |
| EXP-T33 | VAL-IT15 | L7 crash/restart |
| PLT-T03 | VAL-IT16 | Change activity mid-gesture, inject duplicate and old revisions, unplug and reconnect |
| HMI-T09 | VAL-IT16 | USB unplug/reconnect |
| HMI-T24 | VAL-IT16 | Dial touch bounce / rapid rotation |
| SEC-T19 | VAL-IT16 | Deliver an old detent, then a queued operation after revoking its binding. Forge a new request ID with the old |
| HMI-T14 | VAL-IT18 | Projection disconnect |
| SEC-T22 | VAL-IT20 | Cut power during migration/activation |
| SEC-T21 | VAL-IT21 | Wrong-target/unsigned/incompatible OTA set |
| AUD-T24 | VAL-IT22 | PipeWire restart |
| AUD-T25 | VAL-IT22 | WirePlumber restart |
| INF-T01 | VAL-IT23, VAL-IT31 | INF-01 |
| SEC-T04 | VAL-IT25, VAL-IT28 | Revoke permission after admission, before dispatch |
| SEC-T26 | VAL-IT25 | Disable cloud access mid-transfer |
| SEC-T28 | VAL-IT25 | Crash between invalidation and cleanup, then deliver an old result |
| EXP-T34 | VAL-IT27 | Background notice flood |
| EXP-T42 | VAL-IT27 | Equal-rank A/90 and B/2, permuted delivery, duplicate, session reset and different cuts |
| API-T01 | VAL-IT28 | API-01 · swap a tuning port with a zoom port or add a new route |
| API-T02 | VAL-IT28 | API-02, 08 · change a tag, type, enum or minor requirement |
| API-T03 | VAL-IT28 | API-02, 03 · duplicate provider claim, forged role, revoked grant or old callback |
| API-T04 | VAL-IT28, VAL-IT31 | API-04 · attach during an update, skip a sequence, inject a bad base then a fresh snapshot |
| SEC-T01 | VAL-IT28 | Forged or absent IPC peer identity |
| SEC-T02 | VAL-IT28 | Caller lies about profile/principal in payload |
| SEC-T03 | VAL-IT28 | Reuse expired session/epoch/request ID |
| SEC-T23 | VAL-IT29 | Image contains demo key or open debug service |
| SEC-T24 | VAL-IT30 | Diagnostic error with synthetic sensitive data |
| API-T10 | VAL-IT32 | API-03, 08 · overflow a queue, drop an outcome, interrupt activation under IMP S08 |
| AI-T27 | VAL-IT32 | Timeout, reconnect and lookup after eviction |
| INF-T08 | VAL-IT33 | INF-04 |
| INF-T09 | VAL-IT33 | INF-06 |
| AUD-T20 | VAL-IT33 | Navigation prompt expires during call |
| INF-T14 | VAL-IT34 | INF-02, INF-04 |
| INF-T15 | VAL-IT34 | INF-04 |
| EXP-T01 | VAL-IT35 | Start L8 with Nina stopped |
| HMI-T17 | VAL-IT35 | Experience crash/restart |

## Added by name to the working list, and serving no gate line: 23

Not in M6's gate by the owner's decision of 25 December (the forty); each stays in its own document's ledger (ivx-controller's ruling, 25 December, on the test-pyramid subject).

| Id | Why it was added |
|---|---|
| `SEC-T15` | VAL-G6 privacy and security |
| `SEC-T20` | VAL-G6 privacy and security |
| `SEC-T25` | VAL-G6 privacy and security |
| `SEC-T27` | VAL-G6 privacy and security |
| `AUD-T22` | VAL §7.2 P0: protect capture |
| `AI-T25` | VAL §7.2 P0: protect capture |
| `AUD-T21` | VAL §7.2 P0: protect capture |
| `AUD-T23` | VAL §7.2 P0: protect capture |
| `AI-T11` | VAL §7.2 P0: no live vehicle write |
| `EXP-T40` | VAL §7.2 P0: no live vehicle write |
| `AUD-T01` | her voice over media: duck and restore |
| `AUD-T02` | her voice over media: duck and restore |
| `AUD-T03` | her voice over media: duck and restore |
| `AUD-T04` | her voice over media: duck and restore |
| `AUD-T05` | her voice over media: duck and restore |
| `AUD-T10` | VAL-G6 acoustics |
| `AUD-T11` | VAL-G6 acoustics |
| `AUD-T35` | VAL-G6 acoustics |
| `AI-T06` | a deed of hers |
| `AI-T22` | a deed of hers |
| `HMI-T01` | a deed of hers |
| `HMI-T25` | a deed of hers |
| `EXP-T29` | unknown driving state is never parked |

- The capture four (AUD-T21 to AUD-T23, AI-T25) belong to her microphone through the audio service (follow-ups, line 2) and are counted when that is built.
- AI-T11 and EXP-T40 (no live vehicle write) rest on the owner's "no vehicle evidence" for M6.
