// L8's port to Nina's panel stream. See nina/README.md.
#include "nina_port.hh"

#include <pb_decode.h>

#include <cstdlib>
#include <cstring>

#include "fixture.hh"
#include "nina/panel.pb.h"
#include "provisional_ports.hh"

namespace system_ivxapi {
namespace {
void copy(char (&to)[64], const char* from) {
  std::strncpy(to, from, sizeof to - 1);
  to[sizeof to - 1] = 0;
}
}  // namespace

bool nina_frame(ExperienceState& s, const uint8_t* bytes, size_t size,
                uint64_t revision, uint64_t now) {
  fsttm_panel_v1_Event e = fsttm_panel_v1_Event_init_zero;
  auto in = pb_istream_from_buffer(bytes, size);
  if (!pb_decode(&in, fsttm_panel_v1_Event_fields, &e) || in.bytes_left) {
    nina_lost(s);
    return false;
  }
  if (e.which_kind == fsttm_panel_v1_Event_status_tag) {
    if (!e.kind.status.mind) {
      nina_lost(s);
      return false;
    }
    if (!s.nina.session) s.nina.session = ++s.nina.sessions;
    return true;
  }
  // S05 (provisional): her tool call for the car's volume, {level}.
  if (e.which_kind == fsttm_panel_v1_Event_tool_tag &&
      !std::strcmp(e.kind.tool.name, "car_volume")) {
    for (pb_size_t i = 0; i < e.kind.tool.args_count; ++i)
      if (!std::strcmp(e.kind.tool.args[i].key, "level"))
        audio_request(s, std::atoi(e.kind.tool.args[i].value), now);
    return true;
  }
  if (e.which_kind == fsttm_panel_v1_Event_ui_card_tag && s.nina.session) {
    s.nina.card = true;
    copy(s.nina.plugin, e.kind.ui_card.plugin);
    copy(s.nina.title, e.kind.ui_card.card.title);
    auto d = select_binding(true, revision, now);
    d.nina_session = s.nina.session;
    s.offers[s.offer_count++ % s.offers.size()] = d;
    theia::runtime::cast(s.peers->shell, d);
  }
  return true;
}

void nina_lost(ExperienceState& s) {
  if (!s.nina.session) return;
  for (const auto& d : s.offers) {
    if (d.nina_session != s.nina.session || !d.binding_revision) continue;
    theia::runtime::cast(
        s.peers->shell,
        BindingWithdrawn{d.control, d.device_session, d.experience_epoch,
                         d.binding_revision, system_ivxapi_Reason_Reason_LOST});
    ++s.nina.withdrawn;
  }
  s.nina.session = 0;
  s.nina.card = false;
  s.nina.plugin[0] = s.nina.title[0] = 0;
}
}  // namespace system_ivxapi
