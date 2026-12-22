// User handler bodies for MapCamera.
//
// FIRST-TIME-ONLY SCAFFOLD. `artheia gen-fc` checks for
// this file's existence and refuses to overwrite unless `--force`
// is passed. Bodies are yours; the declarations are in
// lib/MapCamera.hh.
//
// Default behaviour for every handler is a no-op (logs the message
// type to stderr so you can see traffic land). Replace with real
// behaviour as the FC matures.

#include "lib/MapCamera.hh"

#include <cstdio>

namespace system_ivxapi {


// ---- OTP init/1 — runs once on the node thread after start(), before
//      the first message. Bootstrap a self-driving node's work loop here
//      (e.g. ::theia::runtime::post_info(*this, "tick")); leave empty for a
//      passive node. State fields live in impl/MapCamera_state.hh.
void MapCamera::init(MapCameraState& /*s*/) {
}

// ---- string handle_info — the post_info()/send_after() tick path.
void MapCamera::handle_info(const char* /*info*/, MapCameraState& /*s*/) {
}


void MapCamera::handle_cast(const ZoomStep& /*msg*/,
                                 MapCameraState& /*s*/) {
    // TODO: react to ZoomStep (dispatched by message type; one
    // or more receiver ports may deliver it).
    std::fprintf(stderr, "[%s] received ZoomStep\n",
                 kNodeName);
}




}  // namespace system_ivxapi
