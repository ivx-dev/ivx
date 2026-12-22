// L8's side of the provisional S05 and S06 slices. See provisional_ports.hh.
#include "provisional_ports.hh"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>

namespace system_ivxapi {
namespace {
constexpr auto denied = system_ivxapi_Phase_Phase_DENIED;
constexpr auto acknowledged = system_ivxapi_Phase_Phase_ACKNOWLEDGED;
constexpr auto dispatched = system_ivxapi_Phase_Phase_DISPATCHED;
constexpr auto confirmed = system_ivxapi_Phase_Phase_CONFIRMED;

pv::VolumeOutcome* find(ExperienceState& s, uint64_t request) {
  for (auto& r : s.audio.records)
    if (r.request_id == request) return &r;
  return nullptr;
}
void tell(ExperienceState& s, uint64_t request, const char* word) {
  std::snprintf(s.audio.told[request % s.audio.told.size()],
                sizeof s.audio.told[0], "%s", word);
}
bool terminal(system_ivxapi_Phase p) {
  return p == denied || p == confirmed || p == system_ivxapi_Phase_Phase_UNCONFIRMED;
}

constexpr const char* speed_signal = "Vehicle.Speed";
constexpr const char* park_signal = "Vehicle.Powertrain.Transmission.IsParkLockEngaged";

// A sample of the current session (car_session clears the others) whose
// validity has not passed on L8's clock and whose quality is valid.
bool fresh(const pv::VehicleObservation& o, uint64_t now) {
  return o.sample_revision && now < o.valid_until_ns &&
         o.quality == pv::Quality::valid;
}
}  // namespace

uint64_t audio_request(ExperienceState& s, int32_t level, uint64_t now) {
  const auto& m = s.audio.mirror;
  const uint64_t id = ++s.audio.next_request;
  auto& r = s.audio.records[s.audio.record_count++ % s.audio.records.size()];
  r = {id, m.service_epoch, m.provider_session, 2, 1, 1, dispatched,
       system_ivxapi_Reason_Reason_OK, 0, 0};
  if (!s.nina.session || level < 0 || level > nina_volume_ceiling) {
    r.phase = denied;  // L8's own refusal, recorded (D1)
    r.reason = s.nina.session ? system_ivxapi_Reason_Reason_FORBIDDEN
                              : system_ivxapi_Reason_Reason_UNAVAILABLE;
    tell(s, id, "denied");
    return id;
  }
  tell(s, id, "pending");
  s.audio.provider(pv::VolumeStep{id, m.service_epoch, m.provider_session, 2, 1,
                                  m.state_revision, now + audio_budget_ns,
                                  level, s.nina.session});
  return id;
}

void audio_outcome(ExperienceState& s, const pv::VolumeOutcome& o) {
  auto* r = find(s, o.request_id);
  if (!r || terminal(r->phase) || o.outcome_revision <= r->outcome_revision ||
      o.service_epoch != s.audio.mirror.service_epoch ||
      o.provider_session != s.audio.mirror.provider_session)
    return;
  *r = o;
  if (o.phase == confirmed && o.effect_revision)
    tell(s, o.request_id, "done");
  else if (o.phase == acknowledged)
    tell(s, o.request_id, "pending");
  else if (o.reason == system_ivxapi_Reason_Reason_STALE)
    tell(s, o.request_id, "stale");
  else if (terminal(o.phase))
    tell(s, o.request_id, "failed");
}

void audio_change(ExperienceState& s, const pv::AudioChange& c) {
  auto& m = s.audio.mirror;
  const bool scope = c.service_epoch == m.service_epoch &&
                     c.provider_session == m.provider_session;
  if (m.state_revision && scope && c.state_revision <= m.state_revision) return;
  m = c;
}

const pv::VolumeOutcome* audio_record(const ExperienceState& s, uint64_t request) {
  for (const auto& r : s.audio.records)
    if (r.request_id == request) return &r;
  return nullptr;
}

const char* audio_told(const ExperienceState& s, uint64_t request) {
  return s.audio.told[request % s.audio.told.size()];
}

void car_start(ExperienceState& s) {
  pv::SubscribeVehicle speed{}, park{};
  std::snprintf(speed.signal, sizeof speed.signal, "%s", speed_signal);
  std::snprintf(park.signal, sizeof park.signal, "%s", park_signal);
  s.car.subscribe(speed);
  s.car.subscribe(park);
}

void car_observation(ExperienceState& s, const pv::VehicleObservation& o) {
  if (!s.car.session || o.vehicle_session != s.car.session) return;
  auto* slot = !std::strcmp(o.signal, speed_signal) ? &s.car.speed
               : !std::strcmp(o.signal, park_signal) ? &s.car.park
                                                      : nullptr;
  if (slot && o.sample_revision > slot->sample_revision) *slot = o;
}

void car_session(ExperienceState& s, const pv::GatewaySession& g) {
  // Gone, or a new session: everything is unknown until a fresh observation.
  s.car.session = g.up ? g.vehicle_session : 0;
  s.car.speed = s.car.park = {};
}

pv::CarState car_state(const ExperienceState& s, uint64_t now) {
  const auto& c = s.car;
  if (!fresh(c.speed, now) || !fresh(c.park, now))
    return pv::CarState::state_unknown;
  // Anything the mapping does not know stands for nothing.
  if (!std::isfinite(c.speed.value)) return pv::CarState::state_unknown;
  if (c.park.value != 0 && c.park.value != 1) return pv::CarState::state_unknown;
  // Moving either way (a signed reverse speed too), or standing unsecured
  // and able to move at once: driving.
  if (c.speed.value != 0) return pv::CarState::driving;
  return c.park.value == 1 ? pv::CarState::parked : pv::CarState::driving;
}

bool car_reading(const ExperienceState& s, const char* signal, uint64_t now,
                 double* value) {
  const auto& c = s.car;
  const auto* o = !std::strcmp(signal, speed_signal) ? &c.speed
                  : !std::strcmp(signal, park_signal) ? &c.park
                                                       : nullptr;
  if (!o || !fresh(*o, now)) return false;
  *value = o->value;
  return true;
}
}  // namespace system_ivxapi
