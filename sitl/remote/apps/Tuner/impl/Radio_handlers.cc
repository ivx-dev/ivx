// PLT-COM-T01: the Radio in its own process (Tuner). Every receipt is traced
// here, by the receiver; answers go back on one connected RemoteRef to the
// Shell from the generated netgraph, so they arrive in order.
#include "lib/Radio.hh"
#include "impl/t01.hh"

#include <csignal>
#include <unistd.h>

namespace system_ivxapi {
namespace {
using ivx_t01::trace;
constexpr auto ok = system_ivxapi_Reason_Reason_OK;

bool to_shell(RadioState& s) {
    if (s.shell) return true;
    auto ref = std::make_unique<netgraph::ShellRef>();
    if (!ref->connect_instance(ivx_t01::here(netgraph::ShellRef::tipc_instance), 1000)) {
        trace("radio", "no_route_to_shell");
        return false;
    }
    s.shell = std::move(ref);
    return true;
}

template <class Msg>
void send(RadioState& s, const Msg& m) {
    if (!to_shell(s)) return;
    if (!s.shell->cast_(m)) {  // the connection went with an old Shell: once more
        s.shell.reset();
        if (to_shell(s)) s.shell->cast_(m);
    }
}
}  // namespace

void Radio::init(RadioState& s) {
    s.session = uint64_t(getpid());
    trace("radio", "init", "\"session\":%llu", (unsigned long long)s.session);
}

void Radio::handle_info(const char* /*info*/, RadioState& /*s*/) {}

void Radio::handle_cast(const TuneStep& t, RadioState& s) {
    trace("radio", "recv_tune", "\"request\":%llu,\"session\":%llu,\"expected\":%llu,\"detents\":%d",
          (unsigned long long)t.request_id, (unsigned long long)t.provider_session,
          (unsigned long long)t.expected_state_revision, (int)t.detents);
    TuneOutcome o{};
    o.request_id = t.request_id;
    o.provider_session = s.session;
    o.target = t.target;
    if (t.provider_session != s.session || t.expected_state_revision != s.revision) {
        // An old generation's request, or one made on a state that has moved.
        o.phase = system_ivxapi_Phase_Phase_DENIED;
        o.reason = system_ivxapi_Reason_Reason_STALE;
        o.outcome_revision = s.revision;
        send(s, o);
        trace("radio", "refused_stale", "\"request\":%llu", (unsigned long long)t.request_id);
        return;
    }
    if (t.detents == ivx_t01::kCrashAfterDispatch) {
        // PLT-COM-T04's fault: the request was dispatched and received, and
        // the process dies before it answers or applies anything.
        trace("radio", "crash_after_dispatch", "\"request\":%llu", (unsigned long long)t.request_id);
        std::raise(SIGKILL);
    }
    const uint64_t base = s.revision;
    s.hz = uint32_t(int64_t(s.hz) + int64_t(t.detents) * 200000);
    ++s.revision;
    RadioChange c{};
    c.provider_session = s.session;
    c.target = t.target;
    c.base_revision = base;
    c.state_revision = s.revision;
    c.frequency_hz = s.hz;
    c.observed_ns = ivx_t01::boottime_ns();
    send(s, c);
    o.phase = system_ivxapi_Phase_Phase_CONFIRMED;
    o.reason = ok;
    o.outcome_revision = s.revision;
    o.effect_revision = s.revision;
    o.evidence_id = ++s.evidence;
    send(s, o);
}

void Radio::handle_cast(const ServiceGrant& /*msg*/, RadioState& /*s*/) {
    trace("radio", "recv_grant");
}

void Radio::handle_cast(const GrantWithdrawn& /*msg*/, RadioState& /*s*/) {
    trace("radio", "recv_grant_withdrawn");
}

RadioOffer Radio::handle_call(const DescribeRadio& /*req*/, RadioState& /*s*/) {
    trace("radio", "recv_describe");
    return RadioOffer{};
}

RadioSnapshot Radio::handle_call(const ReadRadio& req, RadioState& s) {
    trace("radio", "recv_read", "\"target\":%llu", (unsigned long long)req.target);
    RadioSnapshot r{};
    r.reason = ok;
    r.provider_session = s.session;
    r.target = req.target;
    r.state_revision = s.revision;
    r.frequency_hz = s.hz;
    r.observed_ns = ivx_t01::boottime_ns();
    return r;
}

TuneOutcome Radio::handle_call(const ReadOutcome& /*req*/, RadioState& /*s*/) {
    trace("radio", "recv_lookup");
    return TuneOutcome{};
}

}  // namespace system_ivxapi
