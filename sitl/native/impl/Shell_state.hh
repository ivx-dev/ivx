#pragma once
#include <cstdint>

#include "system/ivxapi/ivxapi.pb.h"

namespace nativecontrols_routing {
struct default_Refs;
}
namespace system_ivxapi {
// M0 host-only fixture. All access is serialized by the shell mailbox.
struct ShellState {
  nativecontrols_routing::default_Refs* peers{};
  system_ivxapi_BindingDecision grant{};
  system_ivxapi_RadioSnapshot mirror{};
  system_ivxapi_TuneOutcome outcome{};
  uint64_t pending_revision{};
  int64_t expected_hz{};
  uint64_t now{100}, last{}, request{1000};
  bool awaiting{}, active{};
  // L7 latch: a routed turn holds the gesture on its binding; a newer
  // decision that arrives meanwhile waits here until the gesture ends.
  bool held{};
  system_ivxapi_BindingDecision deferred{};
};
}  // namespace system_ivxapi
