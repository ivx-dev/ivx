#pragma once
#include "system/ivxapi/ivxapi.pb.h"
namespace system_ivxapi {
struct MapCameraState {
  unsigned zooms{};
  system_ivxapi_ZoomStep last{};
};
}  // namespace system_ivxapi
