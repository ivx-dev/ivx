#pragma once
#include <array>
#include <cstdint>

#include "system/ivxapi/ivxapi.pb.h"

namespace nativecontrols_routing {
struct default_Refs;
}
namespace system_ivxapi {
// M0 host-only radio provider. A fake tuner backend with its own state and
// revision: the provider, not the driver, decides admission, applies the step
// and publishes the change and the outcome. All access is serialized by the
// radio mailbox.
struct RadioState {
  nativecontrols_routing::default_Refs* peers{};
  unsigned tunes{};    // TuneStep messages received
  unsigned applied{};  // tuner changes actually made
  system_ivxapi_TuneStep last{};
  system_ivxapi_RadioSnapshot sample{};  // the authoritative current state
  // The provider's own view of what an eligible request must carry. M0 has a
  // single trusted caller (the shell), so there is no principal: a record's key
  // is the current scope plus the request ID.
  uint64_t permission_revision{};
  uint64_t catalog_revision{};
  // Records of eligible requests, kept for lookup (ReadOutcome) and for
  // duplicates: the original operation and its outcome. A request dispatched
  // without observed effect stays open until its own deadline, then closes
  // UNCONFIRMED. Full history answers new requests BUSY.
  struct Kept {
    system_ivxapi_TuneStep request;
    system_ivxapi_TuneOutcome outcome;
  };
  std::array<Kept, 16> outcomes{};
  unsigned kept{};
  // Fixture observation at the response boundary: every TuneOutcome this
  // provider sent, in order, so a test sees the actual answer even when the
  // shell discards it. Test-only; nothing here goes on the wire.
  std::array<system_ivxapi_TuneOutcome, 16> sent{};
  unsigned sent_count{};
  uint64_t now{100};  // logical clock, set by the test driver
  bool withhold{};    // fault: the tuner accepts the step and never applies it
};
}  // namespace system_ivxapi
