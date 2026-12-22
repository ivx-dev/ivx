// Fixed IVX-API-001 host fixture. No sockets, physical devices or vehicle
// commands.
#include "fixture.hh"
#include "experience/attention/policy.hpp"

#include <algorithm>
#include <cstdio>
#include <string_view>

namespace system_ivxapi {
using theia::runtime::cast;

template <class T>
bool in_scope(const T& msg, const RadioSnapshot& m) {
  return msg.service_epoch == m.service_epoch &&
         msg.provider_session == m.provider_session && msg.target == m.target &&
         msg.profile_session == m.profile_session;
}

BindingDecision select_binding(bool navigation, uint64_t revision,
                               uint64_t now) {
  // Fixture input is an already reconciled cut. The real selector owns rank.
  const ivx::Claim claims[] = {{1, 1, 1, ivx::Foreground, 300, 1},
                               {2, 1, 2, ivx::Explicit, 300, navigation}};
  const int choice = ivx_select(claims, 2, 1, now);
  if (choice < 0) return {};
  return {right,
          5,
          18,
          revision,
          2,
          claims[choice].activity,
          choice == 0 ? fm : map,
          1,
          4,
          7,
          29,
          now + 100,
          0,
          1,
          3};
}

namespace {
bool admissible(const BindingDecision& d, const ShellState& s) {
  return d.control == right && d.device_session == 5 &&
         d.experience_epoch == 18 && d.profile_session == 2 &&
         d.service_epoch == 4 && d.provider_session == 7 &&
         d.permission_revision == 3 && d.catalog_revision == 1 &&
         d.target == 1 && d.valid_until_ns > s.now &&
         (d.mode == fm || d.mode == map);
}

void apply_decision(const BindingDecision& d, ShellState& s) {
  s.active = false;
  s.awaiting = true;
  s.grant = d;
  cast(s.peers->host,
       FaceRequest{d.control, d.device_session, d.experience_epoch,
                   d.binding_revision, d.mode, d.state_revision});
}
}  // namespace

// The shell owns application of the policy's decision (L7). While a gesture
// is held, a newer decision is deferred, never applied mid-gesture.
void Shell::handle_cast(const BindingDecision& d, ShellState& s) {
  if (!admissible(d, s) ||
      d.binding_revision <=
          std::max(s.grant.binding_revision, s.deferred.binding_revision))
    return;
  if (s.held) {
    s.deferred = d;
    return;
  }
  apply_decision(d, s);
}

// End of gesture, a local input in mailbox order (M0 host profile; the device
// mechanism is open, IVX-API §7, EXP §7.3). It must name the held control,
// session, epoch and binding and the last turn; anything else is stale and
// cannot release a later gesture. The deferred decision is revalidated.
void Shell::handle_info(const char* info, ShellState& s) {
  int control = 0;
  unsigned long long session = 0, epoch = 0, binding = 0, through = 0;
  if (std::sscanf(info, "gesture_end %d %llu %llu %llu %llu", &control,
                  &session, &epoch, &binding, &through) != 5)
    return;
  const auto& g = s.grant;
  if (!s.held || control != static_cast<int>(g.control) ||
      session != g.device_session || epoch != g.experience_epoch ||
      binding != g.binding_revision || through != s.last)
    return;
  s.held = false;
  const auto d = s.deferred;
  s.deferred = {};
  if (d.binding_revision && admissible(d, s)) apply_decision(d, s);
}

void PeripheralHost::handle_cast(const FaceRequest& req,
                                 PeripheralHostState& s) {
  ++s.requests;
  s.requested =
      req;  // Driver controls receipt delivery and the physical sequence cut.
}

void Shell::handle_cast(const FaceReceipt& r, ShellState& s) {
  const auto& d = s.grant;
  if (!s.awaiting || r.control != d.control ||
      r.device_session != d.device_session ||
      r.experience_epoch != d.experience_epoch ||
      r.binding_revision != d.binding_revision)
    return;
  s.awaiting = false;
  if (r.reason != ok || r.through_sequence < s.last ||
      s.now >= d.valid_until_ns)
    return;
  s.last = r.through_sequence;
  s.active = true;
  cast(s.peers->policy,
       BindingApplied{r.control, r.device_session, r.experience_epoch,
                      r.binding_revision, ok});
}

void Experience::handle_cast(const BindingApplied& a, ExperienceState& s) {
  s.applied = a;
}

void Shell::handle_cast(const RawTurn& t, ShellState& s) {
  const auto& d = s.grant;
  if (t.control != d.control || t.device_session != d.device_session ||
      t.sequence <= s.last)
    return;
  const bool gap = t.sequence != s.last + 1;
  s.last = t.sequence;
  if (!s.active) return;
  if (gap || s.now >= d.valid_until_ns || !t.received_ns ||
      t.received_ns > s.now || !t.detents || t.detents < -8 || t.detents > 8) {
    s.active = s.held = false;
    s.deferred = {};
    return;
  }
  s.held = true;
  if (d.mode == map) {
    cast(s.peers->camera,
         ZoomStep{d.activity, d.target, d.device_session, d.control, t.sequence,
                  t.detents, d.experience_epoch, d.binding_revision,
                  d.profile_session, d.valid_until_ns, d.permission_revision,
                  d.service_epoch, d.provider_session, d.catalog_revision});
  } else if (s.mirror.reason == ok && s.now < s.mirror.valid_until_ns &&
             s.mirror.state_revision >= d.state_revision) {
    s.pending_revision = s.mirror.state_revision;
    s.expected_hz =
        static_cast<int64_t>(s.mirror.frequency_hz) + t.detents * 200000;
    s.outcome = {};
    cast(s.peers->radio,
         TuneStep{++s.request, d.service_epoch, d.provider_session,
                  d.profile_session, d.target, s.mirror.state_revision,
                  d.valid_until_ns, t.detents, d.control, d.device_session,
                  t.sequence, d.experience_epoch, d.binding_revision,
                  d.catalog_revision, d.permission_revision});
  }
}

void MapCamera::handle_cast(const ZoomStep& z, MapCameraState& s) {
  ++s.zooms;
  s.last = z;
}
namespace {
constexpr uint32_t fm_low_hz = 87500000, fm_high_hz = 108000000;
constexpr int64_t fm_step_hz = 200000;
constexpr auto unconfirmed = system_ivxapi_Phase_Phase_UNCONFIRMED;

void reply(RadioState& s, const TuneOutcome& o) {
  s.sent[s.sent_count++ % s.sent.size()] = o;
  cast(s.peers->shell, o);
}

RadioState::Kept* kept_outcome(RadioState& s, uint64_t request) {
  for (unsigned i = 0; i < s.kept; ++i)
    if (s.outcomes[i].outcome.request_id == request &&
        in_scope(s.outcomes[i].request, s.sample))
      return &s.outcomes[i];
  return nullptr;
}

// Authority from the provider's own state: scope, permission and catalogue.
bool eligible(const TuneStep& t, const RadioState& s) {
  return in_scope(t, s.sample) &&
         t.permission_revision == s.permission_revision &&
         t.catalog_revision == s.catalog_revision;
}

// The whole operation, field by field (IVX-API §6): target, parameters,
// sequence, binding, preconditions and deadline.
static_assert(sizeof(TuneStep) == 112,
              "TuneStep changed: compare the new fields in same_operation");
bool same_operation(const TuneStep& a, const TuneStep& b) {
  return a.request_id == b.request_id && a.service_epoch == b.service_epoch &&
         a.provider_session == b.provider_session &&
         a.profile_session == b.profile_session && a.target == b.target &&
         a.expected_state_revision == b.expected_state_revision &&
         a.deadline_ns == b.deadline_ns && a.detents == b.detents &&
         a.control == b.control && a.device_session == b.device_session &&
         a.sequence == b.sequence && a.experience_epoch == b.experience_epoch &&
         a.binding_revision == b.binding_revision &&
         a.catalog_revision == b.catalog_revision &&
         a.permission_revision == b.permission_revision;
}

// An answer to this submission alone: the request's own scope, no record's
// phase, evidence or effect.
TuneOutcome refusal(const TuneStep& t, system_ivxapi_Reason reason) {
  return {t.request_id, t.service_epoch, t.provider_session, t.profile_session,
          t.target,     1, system_ivxapi_Phase_Phase_DENIED,  reason, 0, 0};
}
}  // namespace

// The provider owns admission and the effect (IVX-INF §5 steps 2-5, IVX-API §6
// admission). Authority is checked before any record is read or reserved. An
// exact retry of a recorded request gets its recorded outcome, before the
// current revision is considered, and never a second tune; changed content
// under the same key gets CONFLICT and leaves the record alone.
void Radio::handle_cast(const TuneStep& t, RadioState& s) {
  ++s.tunes;
  s.last = t;
  auto& m = s.sample;
  auto send = [&](const TuneOutcome& o) { reply(s, o); };
  if (!eligible(t, s)) {
    send(refusal(t, system_ivxapi_Reason_Reason_STALE));
    return;
  }
  if (const auto* kept = kept_outcome(s, t.request_id)) {
    send(same_operation(kept->request, t)
             ? kept->outcome
             : refusal(t, system_ivxapi_Reason_Reason_CONFLICT));
    return;
  }
  if (s.kept == s.outcomes.size()) {  // no capacity reserved: busy
    send(refusal(t, system_ivxapi_Reason_Reason_BUSY));
    return;
  }
  auto& k = s.outcomes[s.kept++];
  k.request = t;
  auto& o = k.outcome;
  o = {t.request_id, m.service_epoch, m.provider_session, m.profile_session,
       m.target, 1, system_ivxapi_Phase_Phase_DENIED, ok, 0, 0};
  const int64_t next = static_cast<int64_t>(m.frequency_hz) +
                       static_cast<int64_t>(t.detents) * fm_step_hz;
  if (t.expected_state_revision != m.state_revision)
    o.reason = system_ivxapi_Reason_Reason_STALE;
  else if (s.now >= t.deadline_ns)
    o.reason = system_ivxapi_Reason_Reason_EXPIRED;
  else if (!t.detents || next < fm_low_hz || next > fm_high_hz)
    o.reason = system_ivxapi_Reason_Reason_INVALID;
  else
    o.phase = acknowledged;
  send(o);
  if (o.phase != acknowledged || s.withhold) return;
  // The tuner applied the step. Publish the observed state, then confirm the
  // request against that observation.
  const auto base = m.state_revision;
  m.frequency_hz = static_cast<uint32_t>(next);
  ++m.state_revision;
  ++m.stream_sequence;
  m.observed_ns = s.now;
  m.valid_until_ns = s.now + 100;
  ++s.applied;
  cast(s.peers->shell,
       RadioChange{m.service_epoch, m.provider_session, m.profile_session,
                   m.target, base, m.state_revision, m.stream_sequence,
                   m.frequency_hz, m.observed_ns, m.valid_until_ns});
  o.outcome_revision = 2;
  o.phase = confirmed;
  o.effect_revision = m.state_revision;
  o.evidence_id = m.stream_sequence;
  send(o);
}

// Deadline timer on the provider's logical clock: a dispatched request with
// no observed effect closes UNCONFIRMED. It is never replayed.
void Radio::handle_info(const char* info, RadioState& s) {
  if (std::string_view(info) != "deadline") return;
  for (unsigned i = 0; i < s.kept; ++i) {
    auto& k = s.outcomes[i];
    if (k.outcome.phase != acknowledged || s.now < k.request.deadline_ns)
      continue;
    ++k.outcome.outcome_revision;
    k.outcome.phase = unconfirmed;
    reply(s, k.outcome);
  }
}

// Only the synthetic snapshot endpoint is supported in this slice.
RadioSnapshot Radio::handle_call(const ReadRadio& q, RadioState& s) {
  if (q.service_epoch != 4 || q.provider_session != 7 ||
      q.profile_session != 2 || q.target != 1)
    return {};
  return s.sample;
}
RadioOffer Radio::handle_call(const DescribeRadio&, RadioState&) { return {}; }
TuneOutcome Radio::handle_call(const ReadOutcome& q, RadioState& s) {
  if (in_scope(q, s.sample))
    if (const auto* kept = kept_outcome(s, q.request_id)) return kept->outcome;
  TuneOutcome missing{};
  missing.request_id = q.request_id;
  missing.reason = system_ivxapi_Reason_Reason_NOT_FOUND;
  return missing;
}

void Shell::handle_cast(const RadioChange& c, ShellState& s) {
  auto& m = s.mirror;
  if (!in_scope(c, m) || c.stream_sequence <= m.stream_sequence) return;
  if (m.reason != ok || c.base_revision != m.state_revision ||
      c.state_revision <= m.state_revision ||
      c.stream_sequence != m.stream_sequence + 1 || c.observed_ns > s.now ||
      s.now >= c.valid_until_ns) {
    m = {};
    return;
  }
  m = {ok,
       c.service_epoch,
       c.provider_session,
       c.profile_session,
       c.target,
       c.state_revision,
       c.stream_sequence,
       c.frequency_hz,
       c.observed_ns,
       c.valid_until_ns};
}

void Shell::handle_cast(const RadioInvalidated& i, ShellState& s) {
  if (in_scope(i, s.mirror)) {  // loss of authority overrides the hold
    s.mirror = {};
    s.active = s.awaiting = s.held = false;
    s.deferred = {};
  }
}

void Shell::handle_cast(const TuneOutcome& o, ShellState& s) {
  if (!s.pending_revision || o.request_id != s.request ||
      !in_scope(o, s.mirror) ||
      (o.request_id == s.outcome.request_id &&
       o.outcome_revision <= s.outcome.outcome_revision))
    return;
  // A refusal or an unproven outcome is terminal and only lowers trust, so it
  // is taken even after the local deadline. After an uncertain retune the
  // last confirmed station is withdrawn until a fresh snapshot (IVX-INF §5).
  if (o.phase == system_ivxapi_Phase_Phase_DENIED ||
      o.phase == system_ivxapi_Phase_Phase_REJECTED ||
      o.phase == system_ivxapi_Phase_Phase_UNCONFIRMED) {
    s.outcome = o;
    s.pending_revision = 0;
    if (o.phase == system_ivxapi_Phase_Phase_UNCONFIRMED) {
      s.mirror = {};
      s.active = false;
    }
    return;
  }
  if (o.reason != ok || s.now >= s.grant.valid_until_ns ||
      s.now >= s.mirror.valid_until_ns)
    return;
  if (o.phase == acknowledged) {
    s.outcome = o;
  } else if (o.phase == confirmed && o.evidence_id &&
             o.effect_revision > s.pending_revision &&
             o.effect_revision == s.mirror.state_revision &&
             s.mirror.frequency_hz == s.expected_hz) {
    s.outcome = o;
    s.pending_revision = 0;
  }
}

void Radio::init(RadioState& s) {
  s.sample = {ok, 4, 7, 2, 1, 29, 70, 100900000, 100, 200};
  s.permission_revision = 3;
  s.catalog_revision = 1;
}
void Shell::init(ShellState&) {}
void Experience::init(ExperienceState&) {}
void PeripheralHost::init(PeripheralHostState&) {}
void MapCamera::init(MapCameraState&) {}
void Experience::handle_info(const char*, ExperienceState&) {}
void PeripheralHost::handle_info(const char*, PeripheralHostState&) {}
void MapCamera::handle_info(const char*, MapCameraState&) {}
}  // namespace system_ivxapi
