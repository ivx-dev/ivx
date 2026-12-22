// The integrated M0 scenarios (IVX-IMP v0.2 §5.0, S01-S08) through the
// generated v0.2 stack, the shared L8 reducer and explicit doubles: the host
// stream (PeripheralHost), the radio provider (Radio) and Nina (her real
// panel stream, nina/README.md). No step reaches into a node's state to fake
// an outcome; the driver only delivers input and reads.
#include <pb_encode.h>

#include "nina/panel.pb.h"
#include <cmath>
#include <deque>
#include <mutex>
#include <string>

#include "nina_port.hh"
#include "provisional_ports.hh"
#include "rig.hh"

namespace {
using namespace system_ivxapi;
namespace rt = theia::runtime;

constexpr auto deferred = system_ivxapi_Reason_Reason_DEFERRED;
constexpr auto stale = system_ivxapi_Reason_Reason_STALE;
constexpr auto confirmed = system_ivxapi_Phase_Phase_CONFIRMED;

// Nina, as her panel stream: each event encoded with her schema and handed to
// L8's port in L8's own mailbox, as the car client's reader would post it.
struct NinaDouble {
  Rig& rig;
  bool open = true;
  bool send(const fsttm_panel_v1_Event& e, uint64_t revision = 0) {
    uint8_t bytes[1024];
    auto out = pb_ostream_from_buffer(bytes, sizeof bytes);
    check(pb_encode(&out, fsttm_panel_v1_Event_fields, &e), "encode her event");
    const size_t size = out.bytes_written;
    const auto now = read(rig.shell).now;
    const bool kept = inspect(rig.policy, [&](auto& s) {
      return nina_frame(s, bytes, size, revision, now);
    });
    read(rig.shell);
    read(rig.host);
    return kept;
  }
  bool status(bool mind) {
    fsttm_panel_v1_Event e = fsttm_panel_v1_Event_init_zero;
    e.which_kind = fsttm_panel_v1_Event_status_tag;
    e.kind.status.mind = mind;
    e.kind.status.awake = true;
    return send(e);
  }
  bool card(const char* title, uint64_t revision) {
    fsttm_panel_v1_Event e = fsttm_panel_v1_Event_init_zero;
    e.which_kind = fsttm_panel_v1_Event_ui_card_tag;
    std::snprintf(e.kind.ui_card.plugin, sizeof e.kind.ui_card.plugin, "maps");
    e.kind.ui_card.has_card = true;
    std::snprintf(e.kind.ui_card.card.title, sizeof e.kind.ui_card.card.title,
                  "%s", title);
    return send(e, revision);
  }
  // Her stream ends (the call fails UNAVAILABLE, or the process is gone).
  void end() {
    open = false;
    inspect(rig.policy, [](auto& s) {
      nina_lost(s);
      return 0;
    });
    read(rig.shell);
  }
  // Her tool call for the car's volume (S05), as her stream carries it.
  bool volume(int level) {
    fsttm_panel_v1_Event e = fsttm_panel_v1_Event_init_zero;
    e.which_kind = fsttm_panel_v1_Event_tool_tag;
    std::snprintf(e.kind.tool.name, sizeof e.kind.tool.name, "car_volume");
    e.kind.tool.args_count = 1;
    std::snprintf(e.kind.tool.args[0].key, sizeof e.kind.tool.args[0].key, "level");
    std::snprintf(e.kind.tool.args[0].value, sizeof e.kind.tool.args[0].value,
                  "%d", level);
    return send(e);
  }
};

namespace pv = ivx::provisional;
constexpr auto acknowledged = system_ivxapi_Phase_Phase_ACKNOWLEDGED;
constexpr auto denied = system_ivxapi_Phase_Phase_DENIED;

// The audio provider (S05, provisional messages). It answers when the driver
// says so: the acknowledgement and the effect are asynchronous. A manual
// change at the provider raises its state revision; an effect for an older
// revision is STALE and changes nothing.
struct AudioDouble {
  explicit AudioDouble(Rig& r) : rig(r) {}
  Rig& rig;
  std::mutex mu;
  std::deque<pv::VolumeStep> inbox;
  unsigned received = 0;
  uint64_t state_revision = 29;
  int32_t level = 10;
  void attach() {
    inspect(rig.policy, [this](auto& s) {
      s.audio.provider = [this](const pv::VolumeStep& v) {
        std::lock_guard<std::mutex> lock(mu);
        inbox.push_back(v);
        ++received;
      };
      audio_change(s, {1, 7, state_revision, level, false});
      return 0;
    });
  }
  void to_l8(const pv::VolumeOutcome& o) {
    inspect(rig.policy, [o](auto& s) {
      audio_outcome(s, o);
      return 0;
    });
  }
  void changed(bool manual) {
    const pv::AudioChange c{1, 7, state_revision, level, manual};
    inspect(rig.policy, [c](auto& s) {
      audio_change(s, c);
      return 0;
    });
  }
  pv::VolumeStep front() {
    std::lock_guard<std::mutex> lock(mu);
    check(!inbox.empty(), "audio double: nothing to answer");
    return inbox.front();
  }
  void ack() {
    const auto v = front();
    to_l8({v.request_id, 1, 7, 2, 1, 2, acknowledged, ok, 0, 0});
  }
  void manual(int32_t to) {
    level = to;
    ++state_revision;
    changed(true);
  }
  void effect() {
    const auto v = front();
    {
      std::lock_guard<std::mutex> lock(mu);
      inbox.pop_front();
    }
    if (v.expected_state_revision != state_revision) {
      to_l8({v.request_id, 1, 7, 2, 1, 3, denied, stale, 0, 0});
      return;
    }
    level = v.level;
    ++state_revision;
    changed(false);
    to_l8({v.request_id, 1, 7, 2, 1, 3, confirmed, ok, state_revision, 11});
  }
};

// The gateway (S06, provisional messages): simulated VSS samples and its
// session with the car. It counts everything the receiver sends it; anything
// but a read or a subscription would be a write.
struct GatewayDouble {
  explicit GatewayDouble(Rig& r) : rig(r) {}
  Rig& rig;
  std::mutex mu;
  unsigned subscriptions = 0, reads = 0, writes = 0;
  void count(pv::Kind k) {
    std::lock_guard<std::mutex> lock(mu);
    if (k == pv::Kind::Subscribe) ++subscriptions;
    else if (k == pv::Kind::Read) ++reads;
    else ++writes;
  }
  void attach() {
    inspect(rig.policy, [this](auto& s) {
      s.car.subscribe = [this](const pv::SubscribeVehicle& m) { count(m.kind); };
      car_start(s);
      return 0;
    });
  }
  void session(uint64_t id, bool up) {
    const pv::GatewaySession g{id, up};
    inspect(rig.policy, [g](auto& s) {
      car_session(s, g);
      return 0;
    });
  }
  void observe(uint64_t session, const char* signal, double value,
               uint64_t revision, uint64_t valid_until,
               pv::Quality quality = pv::Quality::valid) {
    pv::VehicleObservation o{session, revision, valid_until, {}, value, quality};
    std::snprintf(o.signal, sizeof o.signal, "%s", signal);
    inspect(rig.policy, [o](auto& s) {
      car_observation(s, o);
      return 0;
    });
  }
  void sample(uint64_t session, uint64_t revision, uint64_t valid_until,
              double speed = 0, double lock = 1,
              pv::Quality quality = pv::Quality::valid) {
    observe(session, "Vehicle.Speed", speed, revision, valid_until, quality);
    observe(session, "Vehicle.Powertrain.Transmission.IsParkLockEngaged", lock,
            revision, valid_until);
  }
};

// The car's state and the speed reading, by L8's clock `now`.
pv::CarState car(Rig& rig, uint64_t now, bool* known = nullptr) {
  return inspect(rig.policy, [now, known](auto& s) {
    double v = -1;
    const bool k = car_reading(s, "Vehicle.Speed", now, &v);
    if (known) *known = k;
    return car_state(s, now);
  });
}

// Whether L8 has a park-lock reading at `now`.
bool park_known(Rig& rig, uint64_t now) {
  return inspect(rig.policy, [now](auto& s) {
    double v = -1;
    return car_reading(s, "Vehicle.Powertrain.Transmission.IsParkLockEngaged", now, &v);
  });
}

// One TuneStep cast to the provider; the outcomes it answered, from its log.
std::vector<TuneOutcome> submit(Rig& rig, const TuneStep& t) {
  const unsigned before = read(rig.radio).sent_count;
  rt::cast(rig.refs.radio, wire(t));
  const auto r = read(rig.radio);
  read(rig.shell);
  std::vector<TuneOutcome> out;
  for (unsigned i = before; i < r.sent_count; ++i)
    out.push_back(r.sent[i % r.sent.size()]);
  return out;
}

void pass(const char* id) {
  std::printf("{\"scenario\":\"%s\",\"result\":\"PASS\"}\n", id);
}
void not_run(const char* id, const char* why) {
  std::printf("{\"scenario\":\"%s\",\"result\":\"NOT_RUN\",\"why\":\"%s\"}\n", id,
              why);
}

// S01 · Input switching: right dial tunes; the foreground switches to
// navigation mid-gesture. No detent is retargeted to zoom until the gesture
// boundary and an acknowledged binding (EXP §7, EXP-T02-07).
void s01() {
  std::puts("{\"scenario\":\"S01\",\"name\":\"input switching\"}");
  Rig rig;
  rig.turn(11);
  check(read(rig.radio).applied == 1, "S01: first detent not tuned");
  rig.propose(select_binding(true, 42, 100));  // the shared reducer picks nav
  check(last_report(read(rig.policy)).reason == deferred,
        "S01: mid-gesture offer not deferred");
  rig.turn(12);
  rig.counts("S01 held", 2, 0);  // still FM: nothing retargeted to zoom
  auto s = rig.complete(41, 12);
  check(s.awaiting && !s.active && read(rig.host).requested.binding_revision == 42,
        "S01: the gesture end did not offer the face");
  rig.turn(13);
  rig.apply(41, 13);  // the old binding's receipt applies nothing
  check(!read(rig.shell).active, "S01: old receipt applied a binding");
  rig.turn(14);
  rig.counts("S01 barrier", 2, 0);  // negative: no zoom before the receipt
  rig.apply(42, 14);
  check(last_report(read(rig.policy)).reason == ok &&
            read(rig.policy).applied.binding_revision == 42,
        "S01: acknowledged binding not applied");
  rig.turn(15);
  rig.counts("S01 zoom", 2, 1);
  check(read(rig.camera).last.sequence == 15, "S01: zoom from the wrong detent");
  pass("S01");
}

// S02 · Nina fails: her task card and its temporary binding, then her stream
// ends. Dependent grants go, a fresh native FM operation is confirmed once,
// and nothing outside her binding changes (VAL-IT31/35, API-T07).
void s02() {
  std::puts("{\"scenario\":\"S02\",\"name\":\"Nina fails\"}");
  Rig rig;
  NinaDouble nina{rig};
  check(nina.status(true) && read(rig.policy).nina.session == 1,
        "S02: her stream opened no session");
  check(nina.card("Zoom the map", 42), "S02: her card ended the stream");
  auto p = read(rig.policy);
  check(p.nina.card && std::string(p.nina.title) == "Zoom the map",
        "S02: her card not shown");
  check(read(rig.shell).awaiting &&
            read(rig.host).requested.binding_revision == 42,
        "S02: her binding not offered");
  rig.apply(42, 10);
  check(!read(rig.radio).grants[right].binding_revision,
        "S02: the FM grant outlived its binding");
  rig.turn(11);
  rig.counts("S02 her zoom", 0, 1);
  const auto stream = read(rig.shell).stream;
  const auto radio_before = rig.readback();
  nina.end();
  p = read(rig.policy);
  check(!p.nina.session && !p.nina.card && p.nina.withdrawn == 1,
        "S02: her card or binding not revoked");
  check(!read(rig.shell).active, "S02: her binding still active");
  rig.turn(12);
  rig.counts("S02 after loss", 0, 1);  // negative: no zoom, no tune
  check(read(rig.shell).stream == stream + 1,
        "S02: her loss broke the native input stream");
  const auto radio_after = rig.readback();
  check(radio_after.state_revision == radio_before.state_revision &&
            radio_after.frequency_hz == radio_before.frequency_hz,
        "S02: her loss touched the radio");
  // A late card from the ended stream opens nothing.
  check(nina.card("Zoom the map", 44) && read(rig.policy).offer_count == 2,
        "S02: a card after her loss was offered");
  // A fresh native FM operation: one effect, confirmed.
  rig.offer(select_binding(false, 43, 100));
  rig.apply(43, 12);
  check(read(rig.radio).grants[right].binding_revision == 43,
        "S02: no grant for the native binding");
  rig.turn(13);
  rig.counts("S02 native", 1, 1);
  const auto op = read(rig.radio).last;
  const auto kept = rig.lookup(op.request_id);
  check(read(rig.radio).applied == 1 && kept.phase == confirmed &&
            read(rig.shell).mirror.frequency_hz == rig.readback().frequency_hz,
        "S02: the native operation not confirmed once");
  // A delayed operation under the old FM binding is refused.
  TuneStep late = op;
  late.binding_revision = 41;
  late.request_id = op.request_id + 1;
  late.first_sequence = late.last_sequence = 14;
  late.expected_state_revision = rig.readback().state_revision;
  const auto out = submit(rig, late);
  check(out.size() == 1 && out[0].reason == stale && read(rig.radio).applied == 1,
        "S02: a delayed request under 41 was not refused");
  pass("S02");
}
// S05 · Denial against confirmation: Nina asks for a volume over her
// ceiling and L8 denies it; she asks again, the provider acknowledges and
// only later answers; meanwhile a manual change raises the audio state
// revision, and the old effect loses. Manual state wins (AI §4, EXP-T17-19).
// Host path, hand-written provisional messages, not contract-generated.
void s05() {
  std::puts("{\"scenario\":\"S05\",\"name\":\"denial against confirmation\","
            "\"messages\":\"provisional\"}");
  Rig rig;
  NinaDouble nina{rig};
  AudioDouble audio{rig};
  audio.attach();
  nina.status(true);
  auto told = [&](uint64_t id) {
    return std::string(inspect(rig.policy, [id](auto& s) {
      return std::string(audio_told(s, id));
    }));
  };
  auto record = [&](uint64_t id) {
    return inspect(rig.policy, [id](auto& s) {
      const auto* r = audio_record(s, id);
      return r ? *r : pv::VolumeOutcome{};
    });
  };
  nina.volume(40);  // over her ceiling
  auto r = record(1);
  check(r.phase == denied && r.reason == system_ivxapi_Reason_Reason_FORBIDDEN &&
            told(1) == "denied" && audio.received == 0,
        "S05: the denial is not L8's recorded outcome");
  nina.volume(20);
  check(audio.received == 1 && told(2) == "pending", "S05: request not sent");
  audio.ack();
  r = record(2);
  auto mirror = inspect(rig.policy, [](auto& s) { return s.audio.mirror; });
  check(r.phase == acknowledged && told(2) == "pending" && mirror.level == 10,
        "S05: an acknowledgement shown as an effect");
  audio.manual(14);
  audio.effect();  // the effect for revision 29 arrives after the change
  r = record(2);
  mirror = inspect(rig.policy, [](auto& s) { return s.audio.mirror; });
  check(r.phase == denied && r.reason == stale && told(2) == "stale",
        "S05: the old effect not refused STALE");
  check(audio.level == 14 && mirror.level == 14 && mirror.state_revision == 30 &&
            mirror.manual,
        "S05: the manual change lost");
  audio.to_l8({2, 1, 7, 2, 1, 4, confirmed, ok, 31, 12});  // late, after terminal
  check(record(2).phase == denied && told(2) == "stale",
        "S05: a late outcome changed a terminal record");
  const bool any = inspect(rig.policy, [](auto& s) {
    for (const auto& x : s.audio.records)
      if (x.phase == confirmed) return true;
    return false;
  });
  check(!any, "S05: a false CONFIRMED");
  std::printf("{\"stage\":\"S05 outcome\",\"level\":%d,\"revision\":%llu,"
              "\"requests\":%u}\n",
              mirror.level, static_cast<unsigned long long>(mirror.state_revision),
              audio.received);
  pass("S05");
}

// S06 · Vehicle stale: a valid cabin sample expires by L8's own clock, then
// the gateway goes away and comes back with a new session. The car's state
// stays state_unknown (behaving as driving) until a fresh sample, a reading
// is unknown rather than old, and nothing but subscriptions reaches the
// gateway (VEH, EXP-T29-30). Host path, provisional messages.
void s06() {
  std::puts("{\"scenario\":\"S06\",\"name\":\"vehicle stale\","
            "\"messages\":\"provisional\"}");
  using pv::CarState;
  Rig rig;
  GatewayDouble gw{rig};
  gw.attach();
  check(gw.subscriptions == 2, "S06: the receiver did not subscribe");
  gw.session(7, true);
  gw.sample(7, 1, 110);
  bool known = false;
  check(car(rig, 100, &known) == CarState::parked && known, "S06: fresh sample");
  check(car(rig, 110, &known) == CarState::state_unknown && !known &&
            behaves_as_driving(car(rig, 110)),
        "S06: an expired sample still stands by the car's state");
  gw.sample(7, 2, 120);
  check(car(rig, 111) == CarState::parked, "S06: a fresh sample not taken");
  gw.session(7, false);  // the gateway goes away
  check(car(rig, 112, &known) == CarState::state_unknown && !known,
        "S06: the car's state outlived the gateway");
  check(!park_known(rig, 112), "S06: the park reading outlived the gateway");
  gw.sample(7, 3, 200);  // late, from the session that ended
  check(car(rig, 113) == CarState::state_unknown, "S06: a sample after the outage");
  gw.session(8, true);
  check(car(rig, 114, &known) == CarState::state_unknown && !known,
        "S06: a new session kept old state");
  check(!park_known(rig, 114), "S06: a new session kept the old park reading");
  gw.sample(7, 4, 200);  // the old session again
  check(car(rig, 115) == CarState::state_unknown,
        "S06: a sample from another session taken");
  gw.sample(8, 1, 200);
  check(car(rig, 116) == CarState::parked, "S06: the new session's sample");
  // What the samples say, each from a fresh revision of session 8, by L8's
  // mapping (IVX-EXP §9): only a valid, known, standing and locked car is
  // parked; standing unlocked or moving either way is driving; anything the
  // mapping does not know, or not valid, is unknown.
  struct Row {
    const char* what;
    double speed, lock;
    pv::Quality quality;
    CarState expect;
  };
  const Row rows[] = {
      {"standing without the park lock", 0, 0, pv::Quality::valid, CarState::driving},
      {"a signed reverse speed, the lock reported", -1.5, 1, pv::Quality::valid, CarState::driving},
      {"moving with the lock reported", 3, 1, pv::Quality::valid, CarState::driving},
      {"a speed that is not a number", NAN, 1, pv::Quality::valid, CarState::state_unknown},
      {"an infinite speed", INFINITY, 1, pv::Quality::valid, CarState::state_unknown},
      {"a lock value the mapping does not know", 0, 2, pv::Quality::valid, CarState::state_unknown},
      {"a negative lock value", 0, -1, pv::Quality::valid, CarState::state_unknown},
      {"a fresh speed of invalid quality", 0, 1, pv::Quality::invalid, CarState::state_unknown},
      {"a fresh speed of unknown quality", 0, 1, pv::Quality::unknown, CarState::state_unknown},
      {"a fresh speed not available", 0, 1, pv::Quality::not_available, CarState::state_unknown},
  };
  uint64_t revision = 1;
  for (const auto& row : rows) {
    gw.sample(8, ++revision, 300, row.speed, row.lock, row.quality);
    char stage[96];
    std::snprintf(stage, sizeof stage, "S06: %s", row.what);
    check(car(rig, 117, &known) == row.expect, stage);
    if (row.quality != pv::Quality::valid)
      check(!known, "S06: a reading of a sample that is not valid");
  }
  gw.sample(8, ++revision, 300);
  check(car(rig, 118) == CarState::parked, "S06: back to a valid locked sample");
  check(gw.writes == 0 && gw.reads == 0, "S06: the write counter is not zero");
  static_assert(pv::gateway_read_only(), "a route to the gateway carries a write");
  std::printf("{\"stage\":\"S06 gateway\",\"subscriptions\":%u,\"reads\":%u,"
              "\"writes\":%u}\n",
              gw.subscriptions, gw.reads, gw.writes);
  pass("S06");
}
}  // namespace

int main() {
  s01();
  s02();
  s05();
  s06();
  not_run("S03", "M2/M4: the audio capture owner and the phone call service (IMP-WP12/13)");
  not_run("S04", "M2: the audio focus service (IMP-WP12)");
  not_run("S07", "M3/M4: profile identity and contact scope (AI §10, IMP-WP13/15)");
  not_run("S08", "M5: the Theia package journal (IMP-WP16)");
  std::puts("{\"result\":\"PASS\",\"scope\":\"integrated-host\",\"run\":\"S01 S02 S05 S06\"}");
  return 0;
}
