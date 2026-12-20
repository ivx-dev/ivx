// One-process host composition. Only the test driver synchronizes mailboxes.
#include <pb_decode.h>

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <future>
#include <utility>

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
    host.start();
    policy.start();
    camera.start();
    shell.start();
    offer(select_binding(false, 41, 100));
    apply(41, 10);
    check(read(policy).applied.binding_revision == 41, "initial face");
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
  void offer(const BindingDecision& d) {
    check(deliver(d).awaiting, "missing face request");
    const auto request = read(host).requested;
    check(request.binding_revision == d.binding_revision &&
              request.mode == d.mode,
          "wrong face");
  }
  void apply(uint64_t revision, uint64_t cut) {
    deliver(FaceReceipt{right, 5, 18, revision, cut, ok});
  }
  void turn(uint64_t sequence, uint64_t session = 5) {
    deliver(RawTurn{right, session, sequence, 1, read(shell).now});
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
  check(t.sequence == expected_sequence && t.binding_revision == 41 &&
            t.detents == 1,
        "tune identity");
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
  const auto nav = select_binding(true, 42, 100);
  check(nav.mode == map, "foreground selection");
  effect(rig, 11);
  // Foreground changed. The driver releases the gesture after 12.
  rig.turn(12);
  effect(rig, 12);
  rig.counts("held", 2, 0);
  rig.offer(nav);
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
  check(r.tunes == 3 && r.applied == 1 && r.kept == 2 &&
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
}  // namespace

int main() {
  handoff(false);
  handoff(true);
  withheld();
  stale_and_retry();
  std::puts("{\"result\":\"PASS\",\"scope\":\"native-local\"}");
}
