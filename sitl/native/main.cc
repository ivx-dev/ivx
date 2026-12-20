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
    radio.start();
    const auto initial =
        rt::call<RadioSnapshot>(refs.radio, ReadRadio{4, 7, 2, 1}, 1, 3000);
    check(initial.tag == rt::CallTag::Reply && initial.reply.reason == ok,
          "initial snapshot");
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

  template <class M>
  ShellState deliver(const M& msg) {
    rt::cast(refs.shell, wire(msg));
    return read(shell);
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

// Provider observations are synthetic. ACK and a correlated effect are
// distinct.
void effect(Rig& rig, uint64_t expected_sequence) {
  const auto t = read(rig.radio).last;
  check(t.sequence == expected_sequence && t.binding_revision == 41 &&
            t.detents == 1,
        "tune identity");
  const auto before = read(rig.shell).mirror;
  check(t.expected_state_revision == before.state_revision,
        "wrong state revision");
  TuneOutcome o{t.request_id, 4, 7, 2, 1, 2, acknowledged, ok, 0, 0};
  const auto ack = rig.deliver(o);
  check(ack.outcome.phase == acknowledged &&
            ack.mirror.frequency_hz == before.frequency_hz,
        "acknowledgement changed state");
  o.phase = confirmed;
  ++o.outcome_revision;
  o.evidence_id = t.request_id + 10;
  o.effect_revision = before.state_revision;
  check(rig.deliver(o).outcome.phase == acknowledged, "confirmed old state");
  ++o.effect_revision;
  check(rig.deliver(o).outcome.phase == acknowledged, "premature confirmation");
  const auto hz = before.frequency_hz + 200000u;
  rig.deliver(RadioChange{4, 7, 2, 1, before.state_revision, o.effect_revision,
                          before.stream_sequence + 1, hz, 100, 200});
  const auto after = rig.deliver(o);
  check(after.outcome.phase == confirmed && after.mirror.frequency_hz == hz,
        "missing effect");
  std::printf(
      "{\"stage\":\"effect\",\"request\":%llu,\"ack_hz\":%u,\"confirmed_hz\":%"
      "u}\n",
      static_cast<unsigned long long>(t.request_id), before.frequency_hz, hz);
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
}  // namespace

int main() {
  handoff(false);
  handoff(true);
  std::puts("{\"result\":\"PASS\",\"scope\":\"native-local\"}");
}
