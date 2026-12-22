// User handler bodies for Shell.
//
// FIRST-TIME-ONLY SCAFFOLD. `artheia gen-fc` checks for
// this file's existence and refuses to overwrite unless `--force`
// is passed. Bodies are yours; the declarations are in
// lib/Shell.hh.
//
// Default behaviour for every handler is a no-op (logs the message
// type to stderr so you can see traffic land). Replace with real
// behaviour as the FC matures.

#include "lib/Shell.hh"
#include "impl/t01.hh"

#include <cstdio>

namespace system_ivxapi {
namespace {
using ivx_t01::trace;

// The Radio, through the generated route only. No route, no peer: nothing is
// done in this process instead (no local fallback).
netgraph::RadioRef* radio(ShellState& s) {
    if (s.radio) return s.radio.get();
    auto ref = std::make_unique<netgraph::RadioRef>();
    if (!ref->connect_instance(ivx_t01::here(netgraph::RadioRef::tipc_instance), 1000)) {
        trace("shell", "no_route_to_radio");
        return nullptr;
    }
    s.radio = std::move(ref);
    return s.radio.get();
}
}  // namespace


// ---- OTP init/1 — runs once on the node thread after start(), before
//      the first message. Bootstrap a self-driving node's work loop here
//      (e.g. ::theia::runtime::post_info(*this, "tick")); leave empty for a
//      passive node. State fields live in impl/Shell_state.hh.
void Shell::init(ShellState& /*s*/) {
}

// ---- string handle_info — the post_info()/send_after() tick path.
void Shell::handle_info(const char* /*info*/, ShellState& /*s*/) {
}


// A turn: read the Radio (a call across processes), then tune on the state
// read (a cast on the same connection). The Radio's answers come back as
// casts and are traced in handle_cast below, by this process.
void Shell::handle_cast(const PhysicalEvent& e, ShellState& s) {
    trace("shell", "recv_input", "\"sequence\":%llu,\"detents\":%d",
          (unsigned long long)e.sequence, (int)e.detents);
    if (e.kind != system_ivxapi_EventKind_EventKind_TURN) return;
    for (int attempt = 0; attempt < 2; ++attempt) {
        auto* r = radio(s);
        if (!r) return;
        ReadRadio q{};
        q.target = 7;
        auto got = ::theia::runtime::call<RadioSnapshot>(*r, q, 0, 1000);
        if (got.tag != ::theia::runtime::CallTag::Reply) {
            trace("shell", "read_failed", "\"tag\":%d,\"attempt\":%d", (int)got.tag, attempt);
            s.radio.reset();  // that connection went with its peer
            continue;
        }
        const auto& m = got.reply;
        trace("shell", "recv_read_reply", "\"session\":%llu,\"revision\":%llu,\"hz\":%u",
              (unsigned long long)m.provider_session, (unsigned long long)m.state_revision,
              (unsigned)m.frequency_hz);
        if (s.pending_request && m.provider_session != s.pending_session) {
            // The generation that took the request is gone and never answered:
            // its outcome is unknown, never taken as done, and not sent again.
            trace("shell", "outcome_unknown", "\"request\":%llu,\"session\":%llu",
                  (unsigned long long)s.pending_request, (unsigned long long)s.pending_session);
            s.pending_request = s.pending_session = 0;
        }
        TuneStep t{};
        t.request_id = ++s.next_request;
        t.provider_session = m.provider_session;
        t.target = m.target;
        t.expected_state_revision = m.state_revision;
        t.detents = e.detents;
        t.control = e.control;
        t.first_sequence = t.last_sequence = e.sequence;
        // The return says the frame was written, not that it was delivered:
        // delivery is the Radio's own recv_tune line.
        const bool written = r->cast_(t);
        trace("shell", "sent_tune", "\"request\":%llu,\"written\":%s",
              (unsigned long long)t.request_id, written ? "true" : "false");
        if (written) {
            s.pending_request = t.request_id;
            s.pending_session = t.provider_session;
        }
        return;
    }
}

void Shell::handle_cast(const BindingDescriptor& /*msg*/,
                                 ShellState& /*s*/) {
    // TODO: react to BindingDescriptor (dispatched by message type; one
    // or more receiver ports may deliver it).
    std::fprintf(stderr, "[%s] received BindingDescriptor\n",
                 kNodeName);
}

void Shell::handle_cast(const BindingWithdrawn& /*msg*/,
                                 ShellState& /*s*/) {
    // TODO: react to BindingWithdrawn (dispatched by message type; one
    // or more receiver ports may deliver it).
    std::fprintf(stderr, "[%s] received BindingWithdrawn\n",
                 kNodeName);
}

void Shell::handle_cast(const RadioChange& c, ShellState& /*s*/) {
    trace("shell", "recv_change", "\"session\":%llu,\"base\":%llu,\"revision\":%llu,\"hz\":%u",
          (unsigned long long)c.provider_session, (unsigned long long)c.base_revision,
          (unsigned long long)c.state_revision, (unsigned)c.frequency_hz);
}


void Shell::handle_cast(const RadioInvalidated& /*msg*/,
                                 ShellState& /*s*/) {
    // TODO: react to RadioInvalidated (dispatched by message type; one
    // or more receiver ports may deliver it).
    std::fprintf(stderr, "[%s] received RadioInvalidated\n",
                 kNodeName);
}

void Shell::handle_cast(const TuneOutcome& o, ShellState& s) {
    if (o.request_id == s.pending_request) s.pending_request = s.pending_session = 0;
    trace("shell", "recv_outcome", "\"request\":%llu,\"session\":%llu,\"phase\":%d,\"reason\":%d,\"revision\":%llu",
          (unsigned long long)o.request_id, (unsigned long long)o.provider_session, (int)o.phase,
          (int)o.reason, (unsigned long long)o.outcome_revision);
}





}  // namespace system_ivxapi
