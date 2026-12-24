// The gate of M1 that this composition can show (IVX-IMP §5; IVX-EXP's tests EXP-T01 to T07, T17 and T18): one case an id,
// with the design's sentence. What the cases of main.cc and scenarios.cc show in the course of a longer story stands here
// alone, under its id. The driver only delivers input and reads.
#include "rig.hh"

namespace {
constexpr auto denied = system_ivxapi_Phase_Phase_DENIED;
constexpr auto unconfirmed = system_ivxapi_Phase_Phase_UNCONFIRMED;
constexpr auto stale = system_ivxapi_Reason_Reason_STALE;

void pass(const char* id) { std::printf("{\"test\":\"%s\",\"result\":\"PASS\"}\n", id); }

// "Start L8 with Nina stopped": "Usable native radio/media/phone HMI; no Nina-owned grants". Here: the radio.
void t01() {
  Rig rig;
  auto p = read(rig.policy);
  check(!p.nina.session && !p.nina.card, "EXP-T01: she is there");
  check(read(rig.radio).grants[right].binding_revision == 41, "EXP-T01: no native grant");
  const auto before = rig.readback();
  rig.turn(11);
  check(read(rig.radio).applied == 1 && read(rig.shell).outcome.phase == confirmed &&
            rig.readback().frequency_hz == before.frequency_hz + 200000,
        "EXP-T01: the radio is not usable without her");
  p = read(rig.policy);
  check(!p.nina.session && !p.nina.withdrawn, "EXP-T01: something was hers");
  pass("EXP-T01");
}

// "Activity switches radio -> navigation": "Right binding changes tune -> zoom only after synchronized signifiers". And
// back, which is HMI-T03's way: "Navigation to radio switch": "Right dial remaps with synchronized signifiers".
void t02() {
  Rig rig;
  rig.offer(select_binding(true, 42, 100));
  rig.turn(11);
  rig.counts("EXP-T02 the face not shown yet", 0, 0);
  rig.apply(42, 11);
  check(last_report(read(rig.policy)).binding_revision == 42, "EXP-T02: L8 not told that the face is shown");
  rig.turn(12);
  rig.counts("EXP-T02 zoom", 0, 1);
  rig.complete(42, 12);
  rig.offer(select_binding(false, 43, 100));
  rig.turn(13);
  rig.counts("HMI-T03 the face not shown yet", 0, 1);
  rig.apply(43, 13);
  rig.turn(14);
  rig.counts("HMI-T03 tune", 1, 1);
  pass("EXP-T02");
}

// "Foreground changes during continuous rotation": "All accepted detents go to latched valid old binding or are
// rejected; never zoom by mistake".
void t03() {
  Rig rig;
  const auto before = rig.readback();
  rig.turn(11);
  rig.propose(select_binding(true, 42, 100));
  for (uint64_t n = 12; n <= 20; ++n) rig.turn(n);
  check(read(rig.camera).zooms == 0, "EXP-T03: a detent of the gesture zoomed");
  check(rig.readback().frequency_hz == before.frequency_hz + 10 * 200000,
        "EXP-T03: the detents did not all go to the old binding");
  pass("EXP-T03");
}

// "Binding invalidates during gesture": "Stop accepting old events immediately; no reassignment".
void t04() {
  Rig rig;
  rig.turn(11);
  rig.propose(select_binding(true, 42, 100));  // somebody waits for the dial
  check(!rig.withdraw(41).active, "EXP-T04: the withdrawn binding is active");
  rig.turn(12);
  rig.turn(13);
  rig.counts("EXP-T04 after the withdrawal", 1, 0);
  pass("EXP-T04");
}

// "Dial descriptor ack missing": "Input paused; no optimistic activation".
void t05() {
  Rig rig;
  rig.offer(select_binding(true, 42, 100));
  for (uint64_t n = 11; n <= 15; ++n) rig.turn(n);
  const auto s = read(rig.shell);
  check(s.awaiting && !s.active, "EXP-T05: active without the ack");
  rig.counts("EXP-T05 no ack", 0, 0);
  inspect(rig.shell, [](auto& state) { return state.now = 200; });  // and it never comes
  rig.apply(42, 15);                                               // or too late
  check(!read(rig.shell).active, "EXP-T05: a late ack activated it");
  rig.turn(16);
  rig.counts("EXP-T05 a late ack", 0, 0);
  pass("EXP-T05");
}

// "Delayed old-device event after new USB session": "Dropped; zero domain operation". The device's session is 5; 4 was
// before it.
void t06() {
  Rig rig;
  rig.turn(11, 4);
  rig.turn(99, 4);
  rig.counts("EXP-T06 the old session", 0, 0);
  check(read(rig.shell).active, "EXP-T06: the old session's event ended the new one's binding");
  rig.turn(11);
  rig.counts("EXP-T06 the new session", 1, 0);
  pass("EXP-T06");
}

// "Duplicate/out-of-order encoder sequence": "Deduplicated/rejected, one intended effect".
void t07() {
  Rig rig;
  const auto before = rig.readback();
  rig.turn(11);
  rig.turn(12);
  rig.turn(12);
  rig.turn(11);
  check(read(rig.radio).applied == 2 && rig.readback().frequency_hz == before.frequency_hz + 2 * 200000,
        "EXP-T07: a detent had two effects");
  rig.turn(13);
  check(read(rig.radio).applied == 3, "EXP-T07: the repeated ones ended the binding");
  pass("EXP-T07");
}

// "Native service denies a requested operation": "No false success; confirmed value remains".
void t17() {
  Rig rig;
  inspect(rig.radio, [](auto& state) { return ++state.sample.state_revision; });  // somebody else was there first
  const auto shown = read(rig.shell).mirror.frequency_hz;
  const auto before = rig.readback();
  rig.turn(11);
  const auto s = read(rig.shell);
  check(s.outcome.phase == denied && s.outcome.reason == stale && !s.pending_revision,
        "EXP-T17: not denied");
  check(s.mirror.frequency_hz == shown && rig.readback().frequency_hz == before.frequency_hz && !read(rig.radio).applied,
        "EXP-T17: the confirmed value did not remain");
  pass("EXP-T17");
}

// "Service accepts request but never confirms effect": "Pending/unconfirmed, no fabricated state".
void t18() {
  Rig rig;
  inspect(rig.radio, [](auto& state) { return state.withhold = true; });
  const auto shown = read(rig.shell).mirror.frequency_hz;
  rig.turn(11);
  auto s = read(rig.shell);
  check(s.outcome.phase == acknowledged && s.pending_revision && s.mirror.frequency_hz == shown,
        "EXP-T18: an accepted request shown as done");
  inspect(rig.radio, [](auto& state) { return state.now = 200; });
  rt::post_info(rig.radio, "deadline");
  read(rig.radio);
  s = read(rig.shell);
  check(s.outcome.phase == unconfirmed && s.mirror.reason != ok && !read(rig.radio).applied,
        "EXP-T18: a state nobody confirmed");
  pass("EXP-T18");
}
}  // namespace

int main() {
  t01();
  t02();
  t03();
  t04();
  t05();
  t06();
  t07();
  t17();
  t18();
  std::puts("{\"result\":\"PASS\",\"scope\":\"M1 gate, host\",\"run\":\"EXP-T01 T02 T03 T04 T05 T06 T07 T17 T18\"}");
}
