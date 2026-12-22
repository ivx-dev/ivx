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
  system_ivxapi_BindingDescriptor grant{};
  system_ivxapi_RadioSnapshot mirror{};
  system_ivxapi_TuneOutcome outcome{};
  uint64_t pending_revision{};  // non-zero while a TuneStep is in flight
  int64_t expected_hz{};
  uint64_t now{100}, last{}, request{1000};
  bool awaiting{}, active{};
  // L7 latch: a routed turn holds the gesture on its binding; a newer
  // descriptor that arrives meanwhile waits here until the gesture ends, and
  // L8 is told DEFERRED at once (D7).
  bool held{};
  system_ivxapi_BindingDescriptor deferred{};
  // D5: turns that arrive while a request is in flight are summed here and
  // sent as one request when its terminal outcome comes.
  int64_t carry{};
  uint64_t carry_first{}, carry_last{};
  // D6a: the last stream sequence the host stamped on this device session's
  // input stream; a gap or a reorder is a missing turn.
  uint64_t stream{};
};
}  // namespace system_ivxapi
