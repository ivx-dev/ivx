// The one-process host composition and its driver helpers, shared by the
// stack test (main.cc) and the integrated scenarios (scenarios.cc). Only
// the driver synchronizes mailboxes.
#pragma once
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

}  // namespace
