// Fixed IVX-API-001 host fixture. No sockets, physical devices or vehicle
// commands.
#include "fixture.hh"
#include "policy.hpp"

namespace system_ivxapi {
using theia::runtime::cast;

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

void Shell::handle_cast(const BindingDecision& d, ShellState& s) {
  if (d.control != right || d.device_session != 5 || d.experience_epoch != 18 ||
      d.profile_session != 2 || d.service_epoch != 4 ||
      d.provider_session != 7 || d.permission_revision != 3 ||
      d.catalog_revision != 1 || d.target != 1 || d.valid_until_ns <= s.now ||
      d.binding_revision <= s.grant.binding_revision ||
      (d.mode != fm && d.mode != map))
    return;
  s.active = false;
  s.awaiting = true;
  s.grant = d;
  cast(s.peers->host,
       FaceRequest{d.control, d.device_session, d.experience_epoch,
                   d.binding_revision, d.mode, d.state_revision});
}

void PeripheralHost::handle_cast(const FaceRequest& req,
                                 PeripheralHostState& s) {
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
    s.active = false;
    return;
  }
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
void Radio::handle_cast(const TuneStep& t, RadioState& s) {
  ++s.tunes;
  s.last = t;
}

// Only the synthetic snapshot endpoint is supported in this slice.
RadioSnapshot Radio::handle_call(const ReadRadio& q, RadioState& s) {
  if (q.service_epoch != 4 || q.provider_session != 7 ||
      q.profile_session != 2 || q.target != 1)
    return {};
  return s.sample;
}
RadioOffer Radio::handle_call(const DescribeRadio&, RadioState&) { return {}; }
TuneOutcome Radio::handle_call(const ReadOutcome&, RadioState&) { return {}; }

template <class T>
bool in_scope(const T& msg, const RadioSnapshot& m) {
  return msg.service_epoch == m.service_epoch &&
         msg.provider_session == m.provider_session && msg.target == m.target &&
         msg.profile_session == m.profile_session;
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
  if (in_scope(i, s.mirror)) {
    s.mirror = {};
    s.active = s.awaiting = false;
  }
}

void Shell::handle_cast(const TuneOutcome& o, ShellState& s) {
  if (!s.pending_revision || o.request_id != s.request ||
      !in_scope(o, s.mirror) || o.reason != ok ||
      s.now >= s.grant.valid_until_ns || s.now >= s.mirror.valid_until_ns ||
      (o.request_id == s.outcome.request_id &&
       o.outcome_revision <= s.outcome.outcome_revision))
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
}
void Shell::init(ShellState&) {}
void Experience::init(ExperienceState&) {}
void PeripheralHost::init(PeripheralHostState&) {}
void MapCamera::init(MapCameraState&) {}
void Shell::handle_info(const char*, ShellState&) {}
void Experience::handle_info(const char*, ExperienceState&) {}
void PeripheralHost::handle_info(const char*, PeripheralHostState&) {}
void MapCamera::handle_info(const char*, MapCameraState&) {}
void Radio::handle_info(const char*, RadioState&) {}
}  // namespace system_ivxapi
