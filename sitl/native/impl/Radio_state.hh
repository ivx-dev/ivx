#pragma once
#include "system/ivxapi/ivxapi.pb.h"
namespace system_ivxapi {
struct RadioState {
  unsigned tunes{};
  system_ivxapi_TuneStep last{};
  system_ivxapi_RadioSnapshot sample{};
};
}  // namespace system_ivxapi
