"""Mutation check for the native stack (run before each M0 close step report,
not by CI): reverts one IVX-API-001 v0.2 ruling, or breaks one integrated
scenario rule, at a time in sitl/native, runs the test that must catch it and
expects it to fail; the file is restored after.
Run from the ivx root with IVX_WORKSPACE set: python3 sitl/native/mutate.py"""
import subprocess, sys, pathlib
STACK, SCENARIOS, GATE = "stack_test", "scenario_test", "gate_m1_test"
M = [
 ("D1 refusal not recorded", "    r = {t, refusal(t, reason)};\n    send(r.outcome);", "    (void)r;\n    send(refusal(t, reason));"),
 ("D2 changed content re-answered", "    send(same_operation(known->request, t)\n             ? known->outcome", "    send((same_operation(known->request, t) || true)\n             ? known->outcome"),
 ("D2 retry compares no last_sequence", "         a.last_sequence == b.last_sequence &&\n", ""),
 ("D2 retry compares no device_session", "a.control == b.control && a.device_session == b.device_session &&", "a.control == b.control &&"),
 ("D3 no high-water mark", "if (below_mark) return R::system_ivxapi_Reason_Reason_STALE;  // D3", "(void)below_mark;"),
 ("D4 grant not checked", "    return R::system_ivxapi_Reason_Reason_STALE;  // D4: against L8's grant", "    (void)0;  // D4 off"),
 ("D4 withdrawal ignored", "    s.grants[c] = {};\n}", "    (void)0;\n}"),
 ("D5 sent while in flight", "  } else if (s.pending_revision) {  // D5: in flight, so sum", "  } else if (false) {"),
 ("D5 summed turns dropped", "  if (first && s.active && s.grant.mode == fm) send_step(s, detents, first, last);", "  (void)detents; (void)first; (void)last;"),
 ("D6 receipt without a cut activates", "  if (!r.through_sequence)\n    return report(s, d, system_ivxapi_Reason_Reason_INVALID);", ""),
 ("D6a stream sequence not checked", "  if (e.stream_sequence != s.stream + 1) {", "  if (false) {"),
 ("D7 L7 ignores BindingWithdrawn", "  if (s.deferred.binding_revision == w.binding_revision) s.deferred = {};", "  return;"),
 ("D7 L7 keeps a withdrawn active binding", "  s.awaiting = s.active = s.held = false;\n  s.carry = 0;\n  s.carry_first = s.carry_last = 0;\n}", "  s.awaiting = false;\n}"),
 ("D7 DEFERRED not reported", "    report(s, d, deferred_reason);\n", ""),
 ("D9 deadline is the lease", "t.deadline_ns = std::min(s.now + operation_budget_ns, d.valid_until_ns);", "t.deadline_ns = d.valid_until_ns;"),
]
M = [(name, "handlers.cc", old, new, STACK) for name, old, new in M] + [
 ("S01 offer applied mid-gesture", "handlers.cc", "  if (s.held) {\n    s.deferred = d;", "  if (false) {\n    s.deferred = d;", SCENARIOS),
 ("S01 the old binding's receipt applies the new one", "handlers.cc", "      r.experience_epoch != d.experience_epoch ||\n      r.binding_revision != d.binding_revision)\n    return;", "      r.experience_epoch != d.experience_epoch)\n    return;", SCENARIOS),
 ("S02 her loss withdraws nothing", "nina_port.cc", "    if (d.nina_session != s.nina.session || !d.binding_revision) continue;", "    continue;", SCENARIOS),
 ("S02 her card outlives her stream", "nina_port.cc", "  s.nina.card = false;\n", "", SCENARIOS),
 ("S02 a card without a session is offered", "nina_port.cc", "e.which_kind == fsttm_panel_v1_Event_ui_card_tag && s.nina.session)", "e.which_kind == fsttm_panel_v1_Event_ui_card_tag)", SCENARIOS),
 ("S02 old FM grant kept", "handlers.cc", "    s.grants[c] = {};\n}", "    (void)0;\n}", SCENARIOS),
 ("S05 L8 does not deny over the ceiling", "provisional_ports.cc", "if (!s.nina.session || level < 0 || level > nina_volume_ceiling) {", "if (!s.nina.session) {", SCENARIOS),
 ("S05 the denial is not recorded (D1)", "provisional_ports.cc", "    r.phase = denied;  // L8's own refusal, recorded (D1)\n", "", SCENARIOS),
 ("S05 an acknowledgement told as done", "provisional_ports.cc", "  else if (o.phase == acknowledged)\n    tell(s, o.request_id, \"pending\");", "  else if (o.phase == acknowledged)\n    tell(s, o.request_id, \"done\");", SCENARIOS),
 ("S05 a terminal record reopened", "provisional_ports.cc", "  if (!r || terminal(r->phase) || o.outcome_revision <= r->outcome_revision ||", "  if (!r || o.outcome_revision <= r->outcome_revision ||", SCENARIOS),
 ("S05 the provider applies an old effect", "scenarios.cc", "    if (v.expected_state_revision != state_revision) {", "    if (false) {", SCENARIOS),
 ("S06 expiry not on L8's clock", "provisional_ports.cc", "  return o.sample_revision && now < o.valid_until_ns &&", "  return o.sample_revision &&", SCENARIOS),
 ("S06 a reading kept after expiry", "provisional_ports.cc", "  if (!o || !fresh(*o, now)) return false;", "  if (!o) return false;", SCENARIOS),
 ("S06 a session change keeps the samples", "provisional_ports.cc", "  s.car.speed = s.car.park = {};\n", "", SCENARIOS),
 ("S06 a session change keeps the park reading", "provisional_ports.cc", "  s.car.speed = s.car.park = {};\n", "  s.car.speed = {};\n", SCENARIOS),
 ("S06 a sample from another session taken", "provisional_ports.cc", "  if (!s.car.session || o.vehicle_session != s.car.session) return;", "  if (!s.car.session) return;", SCENARIOS),
 ("S06 standing without the lock is started", "provisional_ports.cc", "  return c.park.value == 1 ? pv::CarState::parked : pv::CarState::driving;", "  return c.park.value == 1 ? pv::CarState::parked : pv::CarState::started;", SCENARIOS),
 ("S06 a non-finite speed taken", "provisional_ports.cc", "  if (!std::isfinite(c.speed.value)) return pv::CarState::state_unknown;\n", "", SCENARIOS),
 ("S06 only a positive speed drives", "provisional_ports.cc", "  if (c.speed.value != 0) return pv::CarState::driving;", "  if (c.speed.value > 0) return pv::CarState::driving;", SCENARIOS),
 ("S06 an unmapped lock value taken", "provisional_ports.cc", "  if (c.park.value != 0 && c.park.value != 1) return pv::CarState::state_unknown;\n", "", SCENARIOS),
 ("S06 quality not checked", "provisional_ports.cc", "  return o.sample_revision && now < o.valid_until_ns &&\n         o.quality == pv::Quality::valid;", "  return o.sample_revision && now < o.valid_until_ns;", SCENARIOS),
 ("EXP-T01 a grant only while she is there", "handlers.cc", "  if (a.reason != ok) return;\n  s.applied = a;", "  if (a.reason != ok || !s.nina.session) return;\n  s.applied = a;", GATE),
 ("EXP-T02 a turn before the face is shown counts", "handlers.cc", "  if (!s.active) return;\n  if (gap", "  if (gap", GATE),
 ("EXP-T03 the offer applied in the gesture", "handlers.cc", "  if (s.held) {\n    s.deferred = d;", "  if (false) {\n    s.deferred = d;", GATE),
 ("EXP-T04 a withdrawn binding goes on", "handlers.cc", "  s.awaiting = s.active = s.held = false;\n  s.carry = 0;\n  s.carry_first = s.carry_last = 0;\n}", "  s.awaiting = false;\n}", GATE),
 ("EXP-T05 an ack counts however late", "handlers.cc", "  if (s.now >= d.valid_until_ns)\n    return report(s, d, system_ivxapi_Reason_Reason_EXPIRED);\n  if (r.through", "  if (r.through", GATE),
 ("EXP-T06 any device session is taken", "handlers.cc", "  if (e.control != s.grant.control || e.device_session != s.grant.device_session)\n    return;", "  if (e.control != s.grant.control) return;", GATE),
 ("EXP-T07 a repeated detent is taken", "handlers.cc", "      t.sequence <= s.last)\n    return;", "      false)\n    return;", GATE),
 ("EXP-T17 the radio does not deny", "handlers.cc", "  if (t.expected_state_revision != m.state_revision)\n    return R::system_ivxapi_Reason_Reason_STALE;", "", GATE),
 ("EXP-T18 an accepted step is told as done", "handlers.cc", "       m.target, 1, acknowledged, ok, 0, 0};\n  const int64_t next", "       m.target, 1, confirmed, ok, 0, 0};\n  const int64_t next", GATE),
 ("S06 a write route to the gateway", "provisional.hh", "    {\"vehicle\", \"gateway\", ReadVehicle::kind, \"ReadVehicle\"},\n", "    {\"vehicle\", \"gateway\", ReadVehicle::kind, \"ReadVehicle\"},\n    {\"vehicle\", \"gateway\", Kind::Request, \"VehicleCommand\"},\n", SCENARIOS),
]
if sys.argv[1:]: M = [m for m in M if m[0].startswith(sys.argv[1])]  # one group: mutate.py EXP
survivors = []
for name, f, old, new, test in M:
    F = pathlib.Path("sitl/native") / f
    orig = F.read_text()
    assert orig.count(old) == 1, name
    try:
        F.write_text(orig.replace(old, new))
        r = subprocess.run(["nice", "scripts/bazel", "test", "--lockfile_mode=error", "--jobs=6",
                            "//sitl/native:" + test], capture_output=True, text=True)
    finally:
        F.write_text(orig)
    out = r.stdout + r.stderr
    if "FAILED TO BUILD" in out:
        errors = [l.split("error: ", 1)[1] for l in out.splitlines() if "error: " in l]
        why = ["build failed: " + (errors[0] if errors else "")]
    else:
        log = pathlib.Path("bazel-testlogs/sitl/native") / test / "test.log"
        why = [l for l in log.read_text().splitlines() if "SITL failure" in l] if log.exists() else []
    killed = r.returncode != 0
    print(("killed  " if killed else "SURVIVED"), name, "|", (why[0] if why else ""), flush=True)
    if not killed: survivors.append(name)
print(f"{len(M)-len(survivors)} of {len(M)} native mutations killed")
sys.exit(1 if survivors else 0)
