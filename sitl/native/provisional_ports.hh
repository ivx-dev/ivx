// L8's side of the provisional S05 and S06 slices (provisional.hh). Each
// function runs in L8's own mailbox. Host path, hand-written, not
// contract-generated.
#pragma once
#include <cstdint>

#include "impl/Experience_state.hh"

namespace system_ivxapi {
namespace pv = ivx::provisional;

// S05. The most a volume request from Nina may set; above it L8 denies.
constexpr int32_t nina_volume_ceiling = 30;
constexpr uint64_t audio_budget_ns = 30;

// Nina asked for a volume (her tool call). L8 allocates the request ID,
// denies it (a recorded terminal outcome, D1) or sends it to the provider.
// Returns the request ID.
uint64_t audio_request(ExperienceState& s, int32_t level, uint64_t now);
void audio_outcome(ExperienceState& s, const pv::VolumeOutcome& o);
void audio_change(ExperienceState& s, const pv::AudioChange& c);
const pv::VolumeOutcome* audio_record(const ExperienceState& s, uint64_t request);
// What her tool result says for a request: denied, pending, stale, done...
const char* audio_told(const ExperienceState& s, uint64_t request);

// S06. The receiver subscribes to what the car's state is made from.
void car_start(ExperienceState& s);
void car_observation(ExperienceState& s, const pv::VehicleObservation& o);
void car_session(ExperienceState& s, const pv::GatewaySession& g);
// The car's state by L8's own clock: unknown unless fresh samples stand by it.
pv::CarState car_state(const ExperienceState& s, uint64_t now);
// A signal's value if it is known now; false for unknown, never an old value.
bool car_reading(const ExperienceState& s, const char* signal, uint64_t now,
                 double* value);
inline bool behaves_as_driving(pv::CarState c) {
  return c == pv::CarState::driving || c == pv::CarState::state_unknown;
}
}  // namespace system_ivxapi
