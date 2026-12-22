// PROVISIONAL, hand-written, not contract-generated. The messages of the M0
// scenarios S05 (Nina's volume request) and S06 (the vehicle observation),
// which IVX-API-001 v0.2 does not model. ivx-controller's decision on
// s-5d76309d: no profile v0.3 in M0; these are its first draft for M1, when
// the audio port (s-231e13df) and the vehicle projection (s-6cc9d47a) have
// settled. Names and fields follow the v0.2 rulings so they apply unchanged:
// a request ID from one allocator per caller (D3), the provider's scope, the
// expected state revision, a deadline from the budget (D9), and outcomes
// shaped as TuneOutcome with its phases and reasons.
//
// The vehicle slice has no write message: IVX-VEH is read-only. Every message
// has a kind, and no kind is a write; the routes to the gateway are checked at
// compile time to carry reads and subscriptions only.
#pragma once
#include <cstdint>

#include "system/ivxapi/ivxapi.pb.h"

namespace ivx::provisional {

enum class Kind { Request, Outcome, Change, Observation, Session, Read, Subscribe };

// ---- Audio (S05) -------------------------------------------------------

// L8 → the audio provider: set the volume, on behalf of a caller.
struct VolumeStep {
  static constexpr Kind kind = Kind::Request;
  uint64_t request_id;
  uint64_t service_epoch, provider_session, profile_session, target;
  uint64_t expected_state_revision;
  uint64_t deadline_ns;  // D9: min(send time + budget, any lease)
  int32_t level;
  uint64_t nina_session;  // the caller's session, 0 for native input
};

// The audio provider → L8, and L8's own record of a refusal (D1). As
// TuneOutcome: an outcome revision orders the outcomes of one request.
struct VolumeOutcome {
  static constexpr Kind kind = Kind::Outcome;
  uint64_t request_id;
  uint64_t service_epoch, provider_session, profile_session, target;
  uint64_t outcome_revision;
  system_ivxapi_Phase phase;
  system_ivxapi_Reason reason;
  uint64_t effect_revision;  // the state revision the effect made, 0 if none
  uint64_t evidence_id;
};

// The audio provider → L8: its state changed, by an effect or by a manual
// change at the provider (the knob, the steering wheel).
struct AudioChange {
  static constexpr Kind kind = Kind::Change;
  uint64_t service_epoch, provider_session;
  uint64_t state_revision;
  int32_t level;
  bool manual;
};

// ---- Vehicle (S06) -----------------------------------------------------

// An observation's quality, as the vehicle projection carries it (IVX-AI
// §4.0, IVX-VEH). Fresh is not valid: anything but valid stands for nothing.
// The zero value is unknown.
enum class Quality : uint8_t { unknown = 0, valid, invalid, not_available };

// The gateway → the vehicle receiver: one signal's sample, as simulated VSS.
struct VehicleObservation {
  static constexpr Kind kind = Kind::Observation;
  uint64_t vehicle_session;
  uint64_t sample_revision;
  uint64_t valid_until_ns;  // on the receiver's clock (D9: CLOCK_BOOTTIME)
  char signal[64];          // a VSS path
  double value;
  Quality quality;
};

// The gateway → the vehicle receiver: its session with the car, or its end.
struct GatewaySession {
  static constexpr Kind kind = Kind::Session;
  uint64_t vehicle_session;
  bool up;
};

// The vehicle receiver → the gateway.
struct SubscribeVehicle {
  static constexpr Kind kind = Kind::Subscribe;
  char signal[64];
};
struct ReadVehicle {
  static constexpr Kind kind = Kind::Read;
  char signal[64];
};

// The car's state for IVX (IVX-EXP v0.2 §9): four values and no other.
// state_unknown behaves as driving everywhere. The S06 double reads speed and
// the park lock only, which cannot show the drive is ready, so it never
// gives `started` (standing and secured, drive ready).
enum class CarState { state_unknown, parked, started, driving };

// ---- Routes ------------------------------------------------------------

struct Route {
  const char* from;
  const char* to;
  Kind kind;
  const char* type;
};

inline constexpr Route routes[] = {
    {"policy", "audio", VolumeStep::kind, "VolumeStep"},
    {"audio", "policy", VolumeOutcome::kind, "VolumeOutcome"},
    {"audio", "policy", AudioChange::kind, "AudioChange"},
    {"gateway", "vehicle", VehicleObservation::kind, "VehicleObservation"},
    {"gateway", "vehicle", GatewaySession::kind, "GatewaySession"},
    {"vehicle", "gateway", SubscribeVehicle::kind, "SubscribeVehicle"},
    {"vehicle", "gateway", ReadVehicle::kind, "ReadVehicle"},
};

constexpr bool same(const char* a, const char* b) {
  return *a == *b && (*a == 0 || same(a + 1, b + 1));
}

// Nothing reaches the gateway but a read or a subscription.
constexpr bool gateway_read_only() {
  for (const auto& r : routes)
    if (same(r.to, "gateway") && r.kind != Kind::Read && r.kind != Kind::Subscribe)
      return false;
  return true;
}
static_assert(gateway_read_only(),
              "IVX-VEH is read-only: a route to the gateway carries a write");

// A type the vehicle receiver may send to the gateway.
template <class T>
constexpr bool to_gateway = T::kind == Kind::Read || T::kind == Kind::Subscribe;

}  // namespace ivx::provisional
