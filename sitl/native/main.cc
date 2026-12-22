// One-process host composition. Only the test driver synchronizes mailboxes.
#include <pb_decode.h>

#include <array>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <future>
#include <utility>
#include <vector>

#include "fixture.hh"

namespace {
using namespace system_ivxapi;
namespace rt = theia::runtime;

void check(bool pass, const char* message) {
  if (!pass) {
    std::fprintf(stderr, "SITL failure: %s\n", message);
    std::exit(1);
  }
}

// A FIFO barrier, so assertions observe actual completion without sleeps.
// No live state references escape the owning thread.
template <class T, class F>
auto inspect(T& node, F fn) {
  using Result = decltype(fn(node.state()));
  auto done = std::make_shared<std::promise<Result>>();
  auto ready = done->get_future();
  node.enqueue([&node, fn, done](rt::GenServerBase*) {
    done->set_value(fn(node.state()));
  });
  check(ready.wait_for(std::chrono::seconds(3)) == std::future_status::ready,
        "mailbox timeout");
  return ready.get();
}

template <class T>
auto read(T& node) {
  return inspect(node, [](const auto& state) { return state; });
}

// Blocks a node's mailbox until the returned gate is opened, so messages
// queued meanwhile are taken in one known order.
template <class T>
std::shared_ptr<std::promise<void>> hold(T& node) {
  auto gate = std::make_shared<std::promise<void>>();
  auto open = gate->get_future().share();
  node.enqueue([open](rt::GenServerBase*) { open.wait(); });
  return gate;
}

BindingApplied last_report(const ExperienceState& p) {
  return p.report_count ? p.reports[(p.report_count - 1) % p.reports.size()]
                        : BindingApplied{};
}

template <class M>
M wire(const M& original) {
  uint8_t bytes[4096];
  auto size = rt::encode_for_trace(original, bytes, sizeof bytes);
  auto input = pb_istream_from_buffer(bytes, size);
  M decoded{};
  check(size && pb_decode(&input, rt::RemoteCodec<M>::fields(), &decoded) &&
            !input.bytes_left,
        "nanopb round trip");
  return decoded;
}

struct Rig {
  PeripheralHost host;
  Experience policy;
  Shell shell;
  Radio radio;
  MapCamera camera;
  nativecontrols_routing::default_Refs refs{
      rt::LocalRef(host), rt::LocalRef(policy), rt::LocalRef(shell),
      rt::LocalRef(radio), rt::LocalRef(camera)};
  // D6a: the host's stream sequence per device session (sessions 4 and 5).
  std::array<uint64_t, 8> streams{};

  Rig() {
    radio.state().peers = &refs;
    radio.start();
    const auto initial =
        rt::call<RadioSnapshot>(refs.radio, ReadRadio{4, 7, 2, 1}, 1, 3000);
    check(initial.tag == rt::CallTag::Reply && initial.reply.reason == ok,
          "initial snapshot");
    const auto foreign =
        rt::call<RadioSnapshot>(refs.radio, ReadRadio{4, 7, 3, 1}, 1, 3000);
    check(foreign.tag == rt::CallTag::Reply && foreign.reply.reason != ok &&
              !foreign.reply.frequency_hz,
          "wrong-scope snapshot");
    shell.state().mirror = initial.reply;
    shell.state().peers = &refs;
    policy.state().peers = &refs;
    host.start();
    policy.start();
    camera.start();
    shell.start();
    offer(select_binding(false, 41, 100));
    apply(41, 10);
    check(read(policy).applied.binding_revision == 41, "initial face");
    check(read(radio).grants[right].binding_revision == 41, "grant from L8");
  }
  ~Rig() {
    shell.stop();
    host.stop();
    camera.stop();
    radio.stop();
    policy.stop();
  }

  // Shell mailbox, then the provider's (any tune it sent), then the shell's
  // again (the provider's replies). FIFO order makes this a full settle.
  template <class M>
  ShellState deliver(const M& msg) {
    rt::cast(refs.shell, wire(msg));
    read(shell);
    read(radio);
    return read(shell);
  }
  RadioSnapshot readback() {
    const auto r =
        rt::call<RadioSnapshot>(refs.radio, ReadRadio{4, 7, 2, 1}, 1, 3000);
    check(r.tag == rt::CallTag::Reply && r.reply.reason == ok, "readback");
    return r.reply;
  }
  TuneOutcome lookup(uint64_t request) {
    const auto r = rt::call<TuneOutcome>(
        refs.radio, ReadOutcome{4, 7, 2, 1, request}, 1, 3000);
    check(r.tag == rt::CallTag::Reply, "outcome lookup");
    return r.reply;
  }
  // L8 sends the offer from its own mailbox (D4: it knows what it offered).
  ShellState propose(const BindingDescriptor& d) {
    inspect(policy, [d](auto& state) {
      state.offers[state.offer_count++ % state.offers.size()] = d;
      rt::cast(state.peers->shell, wire(d));
      return 0;
    });
    read(shell);
    read(policy);
    read(host);
    return read(shell);
  }
  void offer(const BindingDescriptor& d) {
    check(propose(d).awaiting, "missing face request");
    const auto request = read(host).requested;
    check(request.binding_revision == d.binding_revision &&
              request.mode == d.mode,
          "wrong face");
  }
  // The host stamps every event of a device session's stream (D6a).
  PhysicalEvent stamp(PhysicalEvent e) {
    e.stream_sequence = ++streams[e.device_session];
    return e;
  }
  PhysicalEvent turn_event(uint64_t sequence, uint64_t session, uint64_t now) {
    PhysicalEvent e{};
    e.control = right;
    e.device_session = session;
    e.kind = system_ivxapi_EventKind_EventKind_TURN;
    e.sequence = sequence;
    e.detents = 1;
    e.received_ns = now;
    return stamp(e);
  }
  PhysicalEvent receipt_event(uint64_t revision, uint64_t cut) {
    PhysicalEvent e{};
    e.control = right;
    e.device_session = 5;
    e.kind = system_ivxapi_EventKind_EventKind_RECEIPT;
    e.experience_epoch = 18;
    e.binding_revision = revision;
    e.through_sequence = cut;
    e.reason = ok;
    return stamp(e);
  }
  // The receipt, then L8's report handling, then any grant it sent the Radio.
  void apply(uint64_t revision, uint64_t cut) {
    deliver(receipt_event(revision, cut));
    read(policy);
    read(radio);
  }
  void turn(uint64_t sequence, uint64_t session = 5) {
    deliver(turn_event(sequence, session, read(shell).now));
  }
  // L8 withdraws a binding from L7 from its own mailbox (D7).
  ShellState withdraw(uint64_t revision) {
    inspect(policy, [revision](auto& state) {
      rt::cast(state.peers->shell,
               wire(BindingWithdrawn{right, 5, 18, revision,
                                     system_ivxapi_Reason_Reason_EXPIRED}));
      return 0;
    });
    read(shell);
    return read(shell);
  }
  // End of the physical gesture: a deterministic local input on the shell's
  // own mailbox, in order with its other traffic (like a clock callback),
  // naming the held control, session, epoch, binding and last turn. Not a
  // wire message; the device mechanism is open (IVX-API §7, EXP §7.3).
  ShellState complete(uint64_t binding, uint64_t through) {
    char note[128];
    std::snprintf(note, sizeof note, "gesture_end %d 5 18 %llu %llu",
                  static_cast<int>(right),
                  static_cast<unsigned long long>(binding),
                  static_cast<unsigned long long>(through));
    rt::post_info(shell, note);
    read(shell);
    read(host);
    return read(shell);
  }
  void counts(const char* stage, unsigned tunes, unsigned zooms) {
    auto r = read(radio);
    auto m = read(camera);
    check(r.tunes == tunes && m.zooms == zooms, stage);
    std::printf("{\"stage\":\"%s\",\"tunes\":%u,\"zooms\":%u}\n", stage,
                r.tunes, m.zooms);
  }
};

// The provider decides and observes; the driver only reads. The shell's
// confirmation must agree with an independent readback of the provider.
void effect(Rig& rig, uint64_t expected_sequence) {
  const auto t = read(rig.radio).last;
  check(t.first_sequence == expected_sequence &&
            t.last_sequence == expected_sequence && t.binding_revision == 41 &&
            t.detents == 1,
        "tune identity");
  check(t.deadline_ns == 100 + operation_budget_ns, "deadline is not the budget");
  const auto s = read(rig.shell);
  const auto actual = rig.readback();
  check(s.outcome.request_id == t.request_id && s.outcome.phase == confirmed &&
            s.outcome.evidence_id && !s.pending_revision,
        "missing confirmation");
  check(actual.state_revision == s.outcome.effect_revision &&
            actual.frequency_hz == s.mirror.frequency_hz &&
            actual.state_revision == s.mirror.state_revision,
        "confirmation disagrees with provider state");
  check(rig.lookup(t.request_id).phase == confirmed, "outcome lookup");
  std::printf(
      "{\"stage\":\"effect\",\"request\":%llu,\"revision\":%llu,"
      "\"confirmed_hz\":%u}\n",
      static_cast<unsigned long long>(t.request_id),
      static_cast<unsigned long long>(actual.state_revision),
      actual.frequency_hz);
}

void handoff(bool expire) {
  std::printf("{\"case\":\"%s\"}\n", expire ? "receipt_timeout" : "handoff");
  Rig rig;
  rig.turn(11);
  effect(rig, 11);
  // The shared policy selects navigation during the gesture and the offer is
  // sent now. The shell holds the dial on 41 until the gesture ends.
  const auto nav = select_binding(true, 42, 100);
  check(nav.mode == map, "foreground selection");
  auto s = rig.propose(nav);
  check(!s.awaiting && s.active && read(rig.host).requests == 1 &&
            read(rig.host).requested.binding_revision == 41,
        "offer applied mid-gesture");
  const auto told = last_report(read(rig.policy));
  check(told.binding_revision == 42 && told.reason == deferred_reason,
        "deferral not reported to L8");
  rig.turn(12);
  effect(rig, 12);
  rig.counts("held", 2, 0);
  // Stale completions: an earlier turn, another binding, another session.
  rig.complete(41, 11);
  rig.complete(40, 12);
  rt::post_info(rig.shell, "gesture_end 1 4 18 41 12");
  s = read(rig.shell);
  check(!s.awaiting && s.active && read(rig.host).requests == 1,
        "stale completion released the gesture");
  s = rig.complete(41, 12);
  check(s.awaiting && read(rig.host).requests == 2 &&
            read(rig.host).requested.binding_revision == 42 &&
            read(rig.host).requested.mode == map,
        "completion did not apply the deferred offer");
  s = rig.complete(41, 12);  // duplicate
  check(s.awaiting && s.grant.binding_revision == 42 &&
            read(rig.host).requests == 2,
        "duplicate completion");
  rig.turn(13);
  rig.apply(41, 13);
  rig.counts("awaiting", 2, 0);
  if (expire) {
    inspect(rig.shell, [](auto& state) { return state.now = 200; });
    rig.apply(42, 14);
    rig.turn(14);
    check(!read(rig.shell).active, "late grant");
    rig.counts("expired", 2, 0);
    rig.offer(select_binding(true, 43, 200));
    rig.apply(43, 14);
  } else {
    rig.apply(42, 14);
    rig.turn(14);
    rig.counts("cut", 2, 0);
  }
  auto revision = expire ? 43u : 42u;
  check(read(rig.policy).applied.binding_revision == revision,
        "applied binding");
  rig.turn(15, 4);
  rig.counts("old_session", 2, 0);
  rig.turn(15);
  rig.turn(15);
  rig.counts("fresh_and_duplicate", 2, 1);
  const auto zoom = read(rig.camera).last;
  check(zoom.sequence == 15 && zoom.binding_revision == revision &&
            zoom.detents == 1,
        "zoom identity");
}
// Authority is lost while the gesture is held with a deferred offer: the hold
// and the offer are cleared, and a later completion applies nothing.
void held_revocation() {
  std::puts("{\"case\":\"held_revocation\"}");
  Rig rig;
  rig.turn(11);
  rig.propose(select_binding(true, 42, 100));
  auto s = rig.deliver(RadioInvalidated{4, 7, 2, 1, ok});
  check(!s.active && !s.awaiting, "revocation kept the binding");
  s = rig.complete(41, 11);
  check(!s.awaiting && read(rig.host).requests == 1 &&
            read(rig.host).requested.binding_revision == 41,
        "revoked offer applied");
  rig.turn(12);
  rig.counts("revoked", 1, 0);
}

// The deferred offer expires while the gesture is held: the completion
// revalidates it and applies nothing.
void deferred_expiry() {
  std::puts("{\"case\":\"deferred_expiry\"}");
  Rig rig;
  rig.turn(11);
  rig.propose(select_binding(true, 42, 100));
  inspect(rig.shell, [](auto& state) { return state.now = 200; });
  const auto s = rig.complete(41, 11);
  check(!s.awaiting && !s.held && read(rig.host).requests == 1 &&
            read(rig.host).requested.binding_revision == 41,
        "expired deferred offer applied");
  rig.counts("deferred_expired", 1, 0);
}

constexpr auto denied = system_ivxapi_Phase_Phase_DENIED;
constexpr auto unconfirmed = system_ivxapi_Phase_Phase_UNCONFIRMED;
constexpr auto stale = system_ivxapi_Reason_Reason_STALE;

// The tuner accepts the step and never applies it. The provider's deadline
// closes the request UNCONFIRMED; the shell withdraws the station and the
// request is not replayed.
void withheld() {
  std::puts("{\"case\":\"withheld_effect\"}");
  Rig rig;
  inspect(rig.radio, [](auto& state) { return state.withhold = true; });
  const auto before = rig.readback();
  rig.turn(11);
  const auto request = read(rig.radio).last.request_id;
  auto s = read(rig.shell);  // turn() already settled the provider reply
  check(s.outcome.request_id == request && s.outcome.phase == acknowledged &&
            s.pending_revision,
        "acknowledged without effect");
  inspect(rig.radio, [](auto& state) { return state.now = 200; });
  rt::post_info(rig.radio, "deadline");
  read(rig.radio);
  s = read(rig.shell);
  check(s.outcome.phase == unconfirmed && !s.pending_revision &&
            s.mirror.reason != ok && !s.active,
        "missing UNCONFIRMED");
  const auto after = rig.readback();
  check(after.state_revision == before.state_revision &&
            after.frequency_hz == before.frequency_hz &&
            !read(rig.radio).applied,
        "withheld effect changed state");
  check(rig.lookup(request).phase == unconfirmed, "outcome lookup");
  rig.turn(12);
  rt::post_info(rig.radio, "deadline");
  const auto r = read(rig.radio);
  check(r.tunes == 1 && r.outcomes[0].outcome.outcome_revision == 2,
        "replayed or reopened");
  std::printf(
      "{\"stage\":\"unconfirmed\",\"request\":%llu,\"tunes\":%u,"
      "\"provider_hz\":%u}\n",
      static_cast<unsigned long long>(request), r.tunes, after.frequency_hz);
}

// Another actor retunes by exactly one step before the dial's request lands.
// The provider refuses the stale request; when the manual change arrives the
// shell sees the very frequency it asked for and still does not confirm.
// The next detent, on the current revision, is confirmed. A retried request
// ID gets the kept outcome and no second tune.
void stale_and_retry() {
  std::puts("{\"case\":\"stale_manual\"}");
  Rig rig;
  const auto manual = inspect(rig.radio, [](auto& state) {
    auto& m = state.sample;
    const auto base = m.state_revision;
    m.frequency_hz += 200000;
    ++m.state_revision;
    ++m.stream_sequence;
    return RadioChange{4, 7, 2, 1, base, m.state_revision, m.stream_sequence,
                       m.frequency_hz, 100, 200};
  });
  rig.turn(11);
  auto s = read(rig.shell);  // turn() already settled the provider reply
  check(s.outcome.phase == denied && s.outcome.reason == stale &&
            !s.pending_revision && !read(rig.radio).applied,
        "stale request admitted");
  s = rig.deliver(manual);
  check(s.mirror.frequency_hz == manual.frequency_hz &&
            static_cast<int64_t>(manual.frequency_hz) == s.expected_hz &&
            s.outcome.phase == denied,
        "coincident value confirmed");
  std::printf(
      "{\"stage\":\"stale\",\"reason\":%d,\"manual_hz\":%u}\n",
      static_cast<int>(s.outcome.reason), manual.frequency_hz);
  rig.turn(12);
  const auto step = read(rig.radio).last;
  s = read(rig.shell);
  const auto actual = rig.readback();
  check(s.outcome.request_id == step.request_id &&
            s.outcome.phase == confirmed &&
            actual.state_revision == s.outcome.effect_revision &&
            actual.frequency_hz == manual.frequency_hz + 200000u,
        "fresh request");
  rt::cast(rig.refs.radio, wire(step));  // a retry of the same request ID
  const auto r = read(rig.radio);
  check(r.tunes == 3 && r.applied == 1 && r.kept == 1 && r.refused_count == 1 &&
            rig.lookup(step.request_id).phase == confirmed &&
            rig.readback().state_revision == actual.state_revision &&
            read(rig.shell).outcome.outcome_revision == 2,
        "retried request applied twice");
  std::printf(
      "{\"stage\":\"retry\",\"request\":%llu,\"applied\":%u,"
      "\"confirmed_hz\":%u}\n",
      static_cast<unsigned long long>(step.request_id), r.applied,
      actual.frequency_hz);
}
constexpr auto conflict = system_ivxapi_Reason_Reason_CONFLICT;
constexpr auto not_found = system_ivxapi_Reason_Reason_NOT_FOUND;

bool same(const TuneOutcome& a, const TuneOutcome& b) {
  return a.request_id == b.request_id && a.service_epoch == b.service_epoch &&
         a.provider_session == b.provider_session &&
         a.profile_session == b.profile_session && a.target == b.target &&
         a.outcome_revision == b.outcome_revision && a.phase == b.phase &&
         a.reason == b.reason && a.effect_revision == b.effect_revision &&
         a.evidence_id == b.evidence_id;
}

// Casts one TuneStep through the wire codec straight into the provider's
// mailbox and returns every TuneOutcome it answered with, from the provider's
// response log: what was sent, whatever the shell then does with it.
std::vector<TuneOutcome> submit(Rig& rig, const TuneStep& t) {
  const unsigned before = read(rig.radio).sent_count;
  rt::cast(rig.refs.radio, wire(t));
  const auto r = read(rig.radio);
  read(rig.shell);
  check(r.sent_count - before <= r.sent.size(), "response log overflow");
  std::vector<TuneOutcome> out;
  for (unsigned i = before; i < r.sent_count; ++i)
    out.push_back(r.sent[i % r.sent.size()]);
  return out;
}

// A single refusal that carries no phase, evidence or effect of any record.
void refused(const std::vector<TuneOutcome>& out, const TuneStep& t,
             system_ivxapi_Reason reason, const char* stage) {
  check(out.size() == 1 && out[0].request_id == t.request_id &&
            out[0].phase == denied && out[0].reason == reason &&
            !out[0].evidence_id && !out[0].effect_revision &&
            out[0].outcome_revision == 1,
        stage);
}

// The kept record, the provider's state and its effect count are untouched.
void unchanged(Rig& rig, const TuneOutcome& kept, const RadioSnapshot& before,
               unsigned applied, const char* stage) {
  const auto now = rig.readback();
  check(read(rig.radio).applied == applied &&
            now.state_revision == before.state_revision &&
            now.frequency_hz == before.frequency_hz &&
            same(rig.lookup(kept.request_id), kept),
        stage);
}

// Changed content under the same eligible ID: CONFLICT, and the first record,
// state and effect count stay as they were.
void conflicts(Rig& rig, const TuneStep& step, const TuneOutcome& kept,
               const RadioSnapshot& before, unsigned applied) {
  TuneStep v = step;
  v.detents = -step.detents;
  refused(submit(rig, v), v, conflict, "opposite detents not a conflict");
  unchanged(rig, kept, before, applied, "opposite detents changed the record");
  v = step;
  v.deadline_ns += 50;
  refused(submit(rig, v), v, conflict, "changed deadline not a conflict");
  unchanged(rig, kept, before, applied, "changed deadline changed the record");
  // After an effect the current revision, which a new request could use;
  // while pending, the one after it.
  v = step;
  v.expected_state_revision = before.state_revision != step.expected_state_revision
                                  ? before.state_revision
                                  : before.state_revision + 1;
  refused(submit(rig, v), v, conflict, "changed revision not a conflict");
  unchanged(rig, kept, before, applied, "changed revision changed the record");
}

// A confirmed request is retried exactly, then reused with changed content,
// then from outside the provider's scope. Only the exact retry gets the kept
// outcome; nothing applies a second step.
void retry_after_effect() {
  std::puts("{\"case\":\"retry_after_effect\"}");
  Rig rig;
  rig.turn(11);
  const auto step = read(rig.radio).last;
  const auto kept = rig.lookup(step.request_id);
  const auto before = rig.readback();
  check(kept.phase == confirmed && kept.evidence_id &&
            kept.effect_revision == before.state_revision,
        "first confirmation");
  // Its expected revision is now old; the record is found before that check.
  auto out = submit(rig, step);
  check(out.size() == 1 && same(out[0], kept), "exact retry answer");
  unchanged(rig, kept, before, 1, "exact retry changed the record");
  conflicts(rig, step, kept, before, 1);

  // Scope or eligibility changed on a duplicate: refused on authority, and the
  // refusal carries the request's own scope, not the record's.
  const auto stale = system_ivxapi_Reason_Reason_STALE;
  for (int field = 0; field < 5; ++field) {
    TuneStep v = step;
    if (field == 0) v.profile_session = 3;
    if (field == 1) v.provider_session = 8;
    if (field == 2) v.service_epoch = 5;
    if (field == 3) v.permission_revision = 2;
    if (field == 4) v.catalog_revision = 2;
    out = submit(rig, v);
    refused(out, v, stale, "out-of-scope duplicate answered from the record");
    check(out[0].profile_session == v.profile_session &&
              out[0].provider_session == v.provider_session &&
              out[0].service_epoch == v.service_epoch,
          "refusal disclosed the provider scope");
    unchanged(rig, kept, before, 1, "out-of-scope duplicate changed the record");
  }
  const auto foreign = rt::call<TuneOutcome>(
      rig.refs.radio, ReadOutcome{4, 7, 3, 1, step.request_id}, 1, 3000);
  check(foreign.tag == rt::CallTag::Reply && foreign.reply.reason == not_found &&
            !foreign.reply.phase && !foreign.reply.evidence_id &&
            !foreign.reply.effect_revision,
        "wrong-scope lookup read the record");

  // A wrong-scope first submission reserves nothing: the shell's next request
  // uses that ID within scope and is admitted and confirmed.
  TuneStep first = step;
  first.request_id = step.request_id + 1;
  first.profile_session = 3;
  refused(submit(rig, first), first, stale, "wrong-scope first submission");
  check(read(rig.radio).kept == 1, "wrong-scope submission reserved the ID");
  rig.turn(12);
  const auto next = read(rig.radio).last;
  const auto s = read(rig.shell);
  check(next.request_id == first.request_id && next.profile_session == 2 &&
            s.outcome.request_id == next.request_id &&
            s.outcome.phase == confirmed && read(rig.radio).applied == 2 &&
            rig.lookup(next.request_id).phase == confirmed,
        "eligible request refused after a wrong-scope submission");
  const auto r = read(rig.radio);
  std::printf(
      "{\"stage\":\"retries\",\"request\":%llu,\"tunes\":%u,"
      "\"applied\":%u,\"kept\":%u,\"responses\":%u,\"revision\":%llu}\n",
      static_cast<unsigned long long>(step.request_id), r.tunes, r.applied,
      r.kept, r.sent_count,
      static_cast<unsigned long long>(rig.readback().state_revision));
}

// The same while the first request is still open (acknowledged, effect
// withheld): an exact retry gets the acknowledgement, a changed one CONFLICT,
// and neither keeps the original from closing UNCONFIRMED on its own deadline.
void retry_while_pending() {
  std::puts("{\"case\":\"retry_while_pending\"}");
  Rig rig;
  inspect(rig.radio, [](auto& state) { return state.withhold = true; });
  rig.turn(11);
  const auto step = read(rig.radio).last;
  const auto kept = rig.lookup(step.request_id);
  const auto before = rig.readback();
  check(kept.phase == acknowledged && kept.outcome_revision == 1,
        "pending record");
  auto out = submit(rig, step);
  check(out.size() == 1 && same(out[0], kept), "pending exact retry answer");
  unchanged(rig, kept, before, 0, "pending exact retry changed the record");
  conflicts(rig, step, kept, before, 0);

  inspect(rig.radio, [&](auto& state) { return state.now = step.deadline_ns; });
  rt::post_info(rig.radio, "deadline");
  read(rig.radio);
  const auto closed = rig.lookup(step.request_id);
  check(closed.phase == unconfirmed && closed.outcome_revision == 2 &&
            !closed.evidence_id && read(rig.shell).outcome.phase == unconfirmed,
        "original did not close on its own deadline");
  out = submit(rig, step);
  check(out.size() == 1 && same(out[0], closed), "closed exact retry answer");
  TuneStep v = step;
  v.detents = -step.detents;
  refused(submit(rig, v), v, conflict, "closed record: changed content");
  unchanged(rig, closed, before, 0, "closed record changed");
  const auto r = read(rig.radio);
  std::printf(
      "{\"stage\":\"pending_retries\",\"request\":%llu,\"tunes\":%u,"
      "\"applied\":%u,\"phase\":%d,\"responses\":%u}\n",
      static_cast<unsigned long long>(step.request_id), r.tunes, r.applied,
      static_cast<int>(closed.phase), r.sent_count);
}

constexpr auto invalid = system_ivxapi_Reason_Reason_INVALID;
constexpr auto busy = system_ivxapi_Reason_Reason_BUSY;

// D5: three detents queued at the shell before the provider answers the first.
// The first goes out alone; the other two are summed and sent as one request
// when the first is confirmed. Two requests, three steps, nothing refused.
void fast_turns() {
  std::puts("{\"case\":\"fast_turns\"}");
  Rig rig;
  const auto before = rig.readback();
  const auto now = read(rig.shell).now;
  auto gate = hold(rig.shell);
  for (uint64_t sequence = 11; sequence <= 13; ++sequence)
    rt::cast(rig.refs.shell, wire(rig.turn_event(sequence, 5, now)));
  gate->set_value();
  for (int i = 0; i < 3; ++i) {
    read(rig.shell);
    read(rig.radio);
  }
  const auto s = read(rig.shell);
  const auto r = read(rig.radio);
  check(r.tunes == 2 && r.applied == 2, "fast turns: two requests, two effects");
  check(r.last.detents == 2 && r.last.first_sequence == 12 &&
            r.last.last_sequence == 13 &&
            r.last.expected_state_revision == before.state_revision + 1,
        "fast turns: the summed request");
  for (unsigned i = 0; i < r.sent_count; ++i)
    check(r.sent[i].phase != denied && r.sent[i].reason != busy,
          "fast turns: a request refused");
  const auto after = rig.readback();
  check(after.frequency_hz == before.frequency_hz + 3 * 200000 &&
            s.outcome.phase == confirmed && !s.pending_revision &&
            !s.carry_first,
        "fast turns: three detents applied");
  std::printf(
      "{\"stage\":\"summed\",\"tunes\":%u,\"applied\":%u,\"detents\":%d,"
      "\"first\":%llu,\"last\":%llu,\"confirmed_hz\":%u}\n",
      r.tunes, r.applied, static_cast<int>(r.last.detents),
      static_cast<unsigned long long>(r.last.first_sequence),
      static_cast<unsigned long long>(r.last.last_sequence), after.frequency_hz);
}

// D6: the receipt is checked in the order of the one stream. No cut: INVALID.
// A cut before a turn already seen: STALE. Neither activates; L8 hears both.
void receipt_cut() {
  std::puts("{\"case\":\"receipt_cut\"}");
  Rig rig;
  rig.offer(select_binding(true, 42, 100));
  rig.deliver(rig.receipt_event(42, 0));
  auto told = last_report(read(rig.policy));
  check(!read(rig.shell).active && told.binding_revision == 42 &&
            told.reason == invalid,
        "receipt without a cut");
  rig.turn(11);
  rig.counts("no_cut", 0, 0);
  rig.offer(select_binding(true, 43, 100));
  rig.apply(43, 10);
  told = last_report(read(rig.policy));
  check(!read(rig.shell).active && told.binding_revision == 43 &&
            told.reason == stale,
        "cut before a seen turn");
  rig.turn(12);
  rig.counts("old_cut", 0, 0);
}

// D4: when L8 replaces the FM binding it withdraws the Radio's grant, and the
// Radio refuses a request for it on its own, without the shell's memory.
void grant_withdrawn() {
  std::puts("{\"case\":\"grant_withdrawn\"}");
  Rig rig;
  rig.turn(11);
  effect(rig, 11);
  const auto step = read(rig.radio).last;
  rig.complete(41, 11);
  rig.offer(select_binding(true, 42, 100));
  rig.apply(42, 11);
  check(!read(rig.radio).grants[right].binding_revision,
        "replaced binding still granted");
  TuneStep forged = step;
  forged.request_id = step.request_id + 1;
  forged.first_sequence = forged.last_sequence = 12;
  forged.expected_state_revision = rig.readback().state_revision;
  refused(submit(rig, forged), forged, stale, "request without a grant");
  check(rig.lookup(forged.request_id).reason == stale &&
            read(rig.radio).applied == 1,
        "grant refusal not recorded");
  std::printf("{\"stage\":\"withdrawn\",\"request\":%llu,\"reason\":%d}\n",
              static_cast<unsigned long long>(forged.request_id),
              static_cast<int>(stale));
}

// D1, D2, D3: refusals after the authority check are recorded and looked up;
// an ID below the mark is STALE and recorded; a spent ID answers its record or
// CONFLICT; refusals evict only refusals.
void refusals_recorded() {
  std::puts("{\"case\":\"refusals_recorded\"}");
  Rig rig;
  rig.turn(11);
  const auto step = read(rig.radio).last;
  const auto kept = rig.lookup(step.request_id);
  TuneStep bad = step;
  bad.request_id = step.request_id + 2;
  bad.first_sequence = bad.last_sequence = 12;
  bad.expected_state_revision = rig.readback().state_revision;
  bad.detents = 9;
  refused(submit(rig, bad), bad, invalid, "out-of-range detents");
  check(rig.lookup(bad.request_id).phase == denied &&
            rig.lookup(bad.request_id).reason == invalid,
        "refusal not recorded");
  TuneStep low = bad;
  low.request_id = step.request_id + 1;
  low.detents = 1;
  refused(submit(rig, low), low, stale, "ID below the mark");
  check(rig.lookup(low.request_id).reason == stale, "below-mark refusal not recorded");
  auto out = submit(rig, bad);
  check(out.size() == 1 && same(out[0], rig.lookup(bad.request_id)),
        "spent ID: not its record");
  TuneStep changed = bad;
  changed.detents = 1;
  refused(submit(rig, changed), changed, conflict, "spent ID with other content");
  for (uint64_t i = 0; i < 4; ++i) {
    TuneStep flood = bad;
    flood.request_id = step.request_id + 3 + i;
    submit(rig, flood);
  }
  check(rig.lookup(low.request_id).reason == not_found &&
            same(rig.lookup(step.request_id), kept) && read(rig.radio).applied == 1,
        "refusals evicted an admitted record");
  const auto r = read(rig.radio);
  std::printf(
      "{\"stage\":\"refusals\",\"refused\":%u,\"kept\":%u,\"applied\":%u}\n",
      r.refused_count, r.kept, r.applied);
}

// D2: a retry that differs in any one field of TuneStep is not the recorded
// operation. One row per field; a field without a row fails the count. A
// changed request ID is a new operation (here STALE: its sequence was
// consumed); a changed authority field is refused on authority, in the
// request's own scope; every other field is CONFLICT.
void retry_each_field() {
  std::puts("{\"case\":\"retry_each_field\"}");
  Rig rig;
  rig.turn(11);
  const auto step = read(rig.radio).last;
  const auto kept = rig.lookup(step.request_id);
  const auto before = rig.readback();
  struct Row {
    const char* field;
    void (*change)(TuneStep&);
    system_ivxapi_Reason expect;
  };
  const Row rows[] = {
      {"request_id", [](TuneStep& t) { ++t.request_id; }, stale},
      {"service_epoch", [](TuneStep& t) { ++t.service_epoch; }, stale},
      {"provider_session", [](TuneStep& t) { ++t.provider_session; }, stale},
      {"profile_session", [](TuneStep& t) { ++t.profile_session; }, stale},
      {"target", [](TuneStep& t) { ++t.target; }, stale},
      {"expected_state_revision", [](TuneStep& t) { ++t.expected_state_revision; }, conflict},
      {"deadline_ns", [](TuneStep& t) { ++t.deadline_ns; }, conflict},
      {"detents", [](TuneStep& t) { ++t.detents; }, conflict},
      {"control", [](TuneStep& t) { t.control = system_ivxapi_Control_Control_LEFT; }, conflict},
      {"device_session", [](TuneStep& t) { ++t.device_session; }, conflict},
      {"first_sequence", [](TuneStep& t) { --t.first_sequence; }, conflict},
      {"last_sequence", [](TuneStep& t) { ++t.last_sequence; }, conflict},
      {"experience_epoch", [](TuneStep& t) { ++t.experience_epoch; }, conflict},
      {"binding_revision", [](TuneStep& t) { ++t.binding_revision; }, conflict},
      {"catalog_revision", [](TuneStep& t) { ++t.catalog_revision; }, stale},
      {"permission_revision", [](TuneStep& t) { ++t.permission_revision; }, stale},
  };
  check(sizeof rows / sizeof rows[0] ==
            system_ivxapi_TuneStep_msg.field_count,
        "a TuneStep field without a row");
  for (const auto& row : rows) {
    TuneStep v = step;
    row.change(v);
    char stage[96];
    std::snprintf(stage, sizeof stage, "retry with another %s", row.field);
    refused(submit(rig, v), v, row.expect, stage);
    unchanged(rig, kept, before, 1, stage);
  }
  std::printf("{\"stage\":\"fields\",\"rows\":%u}\n",
              static_cast<unsigned>(sizeof rows / sizeof rows[0]));
}

// D7: L8 withdraws an offer awaiting its receipt, a deferred offer, and the
// active binding; L7 drops each, and nothing withdrawn is applied or used.
void l8_withdraws() {
  std::puts("{\"case\":\"l8_withdraws\"}");
  {
    Rig rig;
    rig.offer(select_binding(true, 42, 100));
    const unsigned reports = read(rig.policy).report_count;
    check(!rig.withdraw(42).awaiting, "withdrawn offer still awaited");
    rig.apply(42, 10);
    check(!read(rig.shell).active && read(rig.policy).report_count == reports,
          "withdrawn offer applied");
  }
  {
    Rig rig;
    rig.turn(11);
    rig.propose(select_binding(true, 43, 100));
    check(read(rig.shell).deferred.binding_revision == 43, "no deferral");
    auto s = rig.withdraw(43);
    check(!s.deferred.binding_revision && s.active, "withdrawn deferral kept");
    s = rig.complete(41, 11);
    check(!s.awaiting && read(rig.host).requests == 1,
          "withdrawn deferral applied at gesture end");
  }
  {
    Rig rig;
    rig.turn(11);
    check(!rig.withdraw(41).active, "withdrawn binding still active");
    rig.turn(12);
    rig.counts("withdrawn_active", 1, 0);
  }
}

// D6a: the host stamped an event that never arrived, then two arrive in the
// wrong order. Each stops the binding as a missing turn would, although the
// device's own sequence looks whole the first time; a fresh offer resumes.
void stream_gap() {
  std::puts("{\"case\":\"stream_gap\"}");
  Rig rig;
  rig.turn(11);
  ++rig.streams[5];  // stamped by the host, lost on the way
  rig.turn(12);
  check(!read(rig.shell).active && read(rig.radio).tunes == 1,
        "stream gap kept the binding");
  rig.turn(13);
  rig.counts("gap", 1, 0);
  rig.offer(select_binding(false, 43, 100));
  rig.apply(43, 13);
  rig.turn(14);
  rig.counts("resumed", 2, 0);
  const auto now = read(rig.shell).now;
  const auto fifteen = rig.turn_event(15, 5, now);
  const auto sixteen = rig.turn_event(16, 5, now);
  rig.deliver(sixteen);
  rig.deliver(fifteen);
  check(!read(rig.shell).active, "stream reorder kept the binding");
  rig.counts("reordered", 2, 0);
}
}  // namespace

int main() {
  handoff(false);
  handoff(true);
  held_revocation();
  deferred_expiry();
  withheld();
  stale_and_retry();
  retry_after_effect();
  retry_while_pending();
  fast_turns();
  receipt_cut();
  grant_withdrawn();
  refusals_recorded();
  stream_gap();
  retry_each_field();
  l8_withdraws();
  std::puts("{\"result\":\"PASS\",\"scope\":\"native-local\"}");
}
