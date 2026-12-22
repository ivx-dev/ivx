#pragma once
#include <array>
#include <cstdint>

#include "system/ivxapi/ivxapi.pb.h"

namespace nativecontrols_routing {
struct default_Refs;
}
namespace system_ivxapi {
// M0 host-only L8. The fixture's selection (select_binding) runs in the test
// driver; L8 itself sends each offer to L7, hears what L7 applied, and
// delivers the grant and its withdrawal to the Radio (IVX-API-001 v0.2, D4, D4a).
// All access is serialized by the policy mailbox.
struct ExperienceState {
  nativecontrols_routing::default_Refs* peers{};
  system_ivxapi_BindingApplied applied{};  // the last binding L7 applied (OK)
  // Every BindingApplied L7 sent, in order, any reason (DEFERRED, INVALID...).
  std::array<system_ivxapi_BindingApplied, 16> reports{};
  unsigned report_count{};
  std::array<system_ivxapi_BindingDescriptor, 8> offers{};  // sent to L7
  unsigned offer_count{};
  system_ivxapi_BindingDescriptor granted{};  // the FM binding the Radio holds
};
}  // namespace system_ivxapi
