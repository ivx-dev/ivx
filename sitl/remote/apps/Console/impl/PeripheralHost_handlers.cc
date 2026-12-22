// User handler bodies for PeripheralHost.
//
// FIRST-TIME-ONLY SCAFFOLD. `artheia gen-fc` checks for
// this file's existence and refuses to overwrite unless `--force`
// is passed. Bodies are yours; the declarations are in
// lib/PeripheralHost.hh.
//
// Default behaviour for every handler is a no-op (logs the message
// type to stderr so you can see traffic land). Replace with real
// behaviour as the FC matures.

#include "lib/PeripheralHost.hh"

#include <cstdio>

namespace system_ivxapi {


// ---- OTP init/1 — runs once on the node thread after start(), before
//      the first message. Bootstrap a self-driving node's work loop here
//      (e.g. ::theia::runtime::post_info(*this, "tick")); leave empty for a
//      passive node. State fields live in impl/PeripheralHost_state.hh.
void PeripheralHost::init(PeripheralHostState& /*s*/) {
}

// ---- string handle_info — the post_info()/send_after() tick path.
void PeripheralHost::handle_info(const char* /*info*/, PeripheralHostState& /*s*/) {
}


void PeripheralHost::handle_cast(const FaceRequest& /*msg*/,
                                 PeripheralHostState& /*s*/) {
    // TODO: react to FaceRequest (dispatched by message type; one
    // or more receiver ports may deliver it).
    std::fprintf(stderr, "[%s] received FaceRequest\n",
                 kNodeName);
}




}  // namespace system_ivxapi
