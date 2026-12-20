#pragma once
#include "system/ivxapi/ivxapi.pb.h"
namespace system_ivxapi {
struct PeripheralHostState {
  system_ivxapi_FaceRequest requested{};
  unsigned requests{};  // FaceRequests received
};
}  // namespace system_ivxapi
