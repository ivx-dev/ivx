// L8's port to Nina's panel stream (fsttm.panel.v1.Panel/Stream). See
// nina/README.md. Each function runs in L8's own mailbox.
#pragma once
#include <cstddef>
#include <cstdint>

#include "impl/Experience_state.hh"

namespace system_ivxapi {
// One encoded fsttm.panel.v1.Event from her stream. A card while her session
// is open is offered to L7 as `revision` (the selection's, as for any offer).
// A frame that does not decode ends the stream. False when it ended.
bool nina_frame(ExperienceState& s, const uint8_t* bytes, size_t size,
                uint64_t revision, uint64_t now);
// Her stream ended: revoke her card, withdraw every binding naming her session.
void nina_lost(ExperienceState& s);
}  // namespace system_ivxapi
