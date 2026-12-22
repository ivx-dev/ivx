#pragma once
#include "checked.hh"
#include "lib/Experience.hh"
#include "lib/MapCamera.hh"
#include "lib/PeripheralHost.hh"
#include "lib/Radio.hh"
#include "lib/Shell.hh"

// Artheia routing references require all five generated node types above.
#include "NativeControls__default_refs.hh"

namespace system_ivxapi {
constexpr auto right = system_ivxapi_Control_Control_RIGHT;
constexpr auto fm = system_ivxapi_Mode_Mode_FM_STEP;
constexpr auto map = system_ivxapi_Mode_Mode_MAP_ZOOM;
constexpr auto ok = system_ivxapi_Reason_Reason_OK;
constexpr auto acknowledged = system_ivxapi_Phase_Phase_ACKNOWLEDGED;
constexpr auto confirmed = system_ivxapi_Phase_Phase_CONFIRMED;
constexpr auto deferred_reason = system_ivxapi_Reason_Reason_DEFERRED;
// D9: an operation's deadline is at most send time plus this budget, on the
// fixture's logical clock (CLOCK_BOOTTIME in a running system). A named
// configuration value; 30 is a value of these traces only.
constexpr uint64_t operation_budget_ns = 30;
BindingDescriptor select_binding(bool navigation, uint64_t revision,
                               uint64_t now);
}  // namespace system_ivxapi
