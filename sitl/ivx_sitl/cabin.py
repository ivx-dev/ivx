"""M0 SITL composition: the headless host loop driven by tests and the recorder.

Roles follow the IVX-API-001 composition (ivx-docs component.art):

| Prototype           | Source in this loop                                              | Kind    |
|---------------------|------------------------------------------------------------------|---------|
| host PeripheralHost | VirtualEncoders below: counters, transit delay, face receipt cut | FIXTURE |
| policy Experience   | real C++ ivx_select (ivx-experience) via ivx_sitl.policy         | PRODUCT |
|                     | claim table and binding revision allocator below                 | FIXTURE |
| shell Shell         | test_protocol.Dial and Mirror (ivx-docs host oracle)             | ORACLE  |
| radio Radio         | test_protocol.Service (ivx-docs host oracle)                     | ORACLE  |
|                     | provider callbacks (confirm, acknowledge, silence) below         | FIXTURE |
| camera MapCamera    | zoom level placeholder below                                     | FIXTURE |

Every message crossing a port is a generated IVX-API type. Calls are in-process;
no transport is defined here. Time is the oracle's injected clock: it starts at
100 ns, the fixture grants expire at 200 ns, and it moves only on advance().
"""
from itertools import count
import json

from ivx_sitl import invariants
from ivx_sitl.policy import EXPLICIT, FOREGROUND, Claim

STEP_HZ = 200_000  # Synthetic FM band of the oracle: 87.9-107.9 MHz in 200 kHz steps.
LEFT_SESSION = 6   # FIXTURE: device session of the left encoder, which has no binding.


def enum_name(message, field, number):
    return message.DESCRIPTOR.fields_by_name[field].enum_type.values_by_number[number].name


class Cabin:
    """Deterministic M0 loop. Public methods are the stimuli; log is the trace."""

    def __init__(self, api, selector, first_request=1001, capacity=256):
        # FIXTURE: capacity bounds retained radio outcomes. The oracle default
        # is 4; the frozen clock never evicts, so longer scripted runs need more.
        self.api, self.pb, self.selector = api, api.pb, selector
        self.first_request, self.capacity = first_request, capacity
        self.reset()

    # ------------------------------------------------------------------ state
    def reset(self):
        api, pb = self.api, self.pb
        self.now = api.NOW
        self.dial = api.Dial(count(self.first_request))
        self.dial.propose(api.decision())  # native FM_STEP, binding revision 41
        self.dial.apply(api.receipt())     # applied with the input cut through 10
        self.radio = api.Service(capacity=self.capacity, dial=self.dial)
        self.revision = 41
        self.foreground = "radio"
        self.face = {"mode": "FM_STEP", "revision": 41}
        self.sequence = {pb.LEFT: 0, pb.RIGHT: 10}
        self.pressed = {pb.LEFT: False, pb.RIGHT: False}
        self.in_transit = []
        self.last_turn = None
        self.last_op = None
        self.requested_hz = 0
        self.evidence = 6
        self.zoom_level = 0
        self.left_total = 0
        self.counts = dict(tune=0, zoom=0, blocked=0, denied=0, probe=0)
        self.log = []
        self._record("reset", ["radio", 41, 10])

    def _record(self, event, result, *messages):
        entry = {"t": self.now, "event": event, "result": result}
        messages = [m for m in messages if m is not None]
        if messages:
            entry["types"] = [m.DESCRIPTOR.full_name for m in messages]
        self.log.append(entry)
        return result

    def trace(self):
        return "".join(json.dumps(e, sort_keys=True) + "\n" for e in self.log)

    def side(self, control):
        return "left" if control == self.pb.LEFT else "right"

    # --------------------------------------------------------- virtual encoders
    def turn(self, control, detents, delay=False):
        """One encoder report. delay=True keeps it in transit for deliver()."""
        api, pb = self.api, self.pb
        self.sequence[control] += 1
        seq = self.sequence[control]
        if control == pb.LEFT:
            raw = api.wire(pb.RawTurn(control=pb.LEFT, device_session=LEFT_SESSION,
                                      sequence=seq, detents=detents, received_ns=self.now))
            self.left_total += detents
            self.counts["probe"] += 1
            return self._record("turn", ["probe", seq, detents], raw)
        raw = api.turn(seq, detents=detents, received_ns=self.now)
        if delay:
            self.in_transit.append(raw)
            return self._record("turn", ["delayed", seq, detents], raw)
        return self._deliver(raw, "turn")

    def deliver(self):
        """Deliver the oldest delayed right-encoder report."""
        if not self.in_transit:
            return self._record("deliver", ["empty"])
        return self._deliver(self.in_transit.pop(0), "deliver")

    def repeat(self):
        """Deliver the last right-encoder report again (duplicate on the link)."""
        if self.last_turn is None:
            return self._record("repeat", ["empty"])
        return self._deliver(self.last_turn, "repeat")

    def press(self, control):
        self.pressed[control] = True
        return self._record("press", [self.side(control)])

    def release(self, control):
        """Release ends the held gesture: the shell's idle boundary."""
        self.pressed[control] = False
        if control != self.pb.RIGHT:
            return self._record("release", ["left"])
        before = self.dial.offer
        self.dial.release()
        offer = self.dial.offer
        face = self._face_request(offer) if offer is not None and offer is not before else None
        return self._record("release", ["right", offer.binding_revision if offer else None], face)

    def receipt(self, revision=None):
        """The right face applies a binding and reports its input cut.

        The cut is the host's own sequence counter, so a turn still in transit
        lies behind it. revision overrides the target to model an old receipt.
        """
        api, pb = self.api, self.pb
        if revision is None:
            if not self.dial.offer:
                return self._record("receipt", ["none"])
            revision = self.dial.offer.binding_revision
        through = self.sequence[pb.RIGHT]
        ack = api.receipt(revision, through)
        offer = self.dial.offer
        self.dial.apply(ack, now=self.now)
        active = self.dial.active
        if offer is not None and active is offer:
            self.face = {"mode": enum_name(pb.BindingDecision, "mode", active.mode),
                         "revision": revision}
            applied = api.wire(pb.BindingApplied(
                control=pb.RIGHT, device_session=ack.device_session,
                experience_epoch=ack.experience_epoch, binding_revision=revision, reason=pb.OK))
            return self._record("receipt", [revision, through, "applied"], ack, applied)
        return self._record("receipt", [revision, through, "ignored"], ack)

    # ------------------------------------------------------------- L8 policy
    def request(self, activity):
        """Ask L8 for a foreground activity; propose the resulting dial binding."""
        api, pb = self.api, self.pb
        # FIXTURE claim table, a reduced form of the owner's replay.py cut.
        options = [("radio", FOREGROUND, True), ("map", EXPLICIT, activity == "map")]
        claims = [Claim(i, 1, i, rank, api.END, int(ok))
                  for i, (_, rank, ok) in enumerate(options, 1)]
        incumbent = [name for name, _, _ in options].index(self.foreground) + 1
        index = self.selector.select(claims, incumbent, self.now)
        if index < 0:
            raise ValueError(f"selector returned {index}")
        owner = options[index][0]
        mode = pb.FM_STEP if owner == "radio" else pb.MAP_ZOOM
        current = self.dial.deferred or self.dial.offer or self.dial.active
        if owner == self.foreground and current is not None and current.mode == mode:
            return self._record("request", [owner, current.binding_revision, "unchanged"])
        self.foreground = owner
        self.revision += 1
        decision = api.decision(self.revision, mode)
        self.dial.propose(decision)
        face = None
        if self.dial.deferred is not None and self.dial.deferred.binding_revision == self.revision:
            status = "deferred"
        elif self.dial.offer is not None and self.dial.offer.binding_revision == self.revision:
            status = "offered"
            face = self._face_request(decision)
        else:
            status = "rejected"
        return self._record("request", [owner, self.revision, status], decision, face)

    def _face_request(self, d):
        pb = self.pb
        return self.api.wire(pb.FaceRequest(
            control=d.control, device_session=d.device_session,
            experience_epoch=d.experience_epoch, binding_revision=d.binding_revision,
            mode=d.mode, state_revision=d.state_revision))

    # -------------------------------------------------------- domain services
    def _deliver(self, raw, event):
        pb = self.pb
        self.last_turn = raw
        op = self.dial.route(raw, self.now)
        if op is None:
            self.counts["blocked"] += 1
            return self._record(event, ["blocked", raw.sequence], raw)
        if isinstance(op, pb.ZoomStep):
            self.zoom_level += op.detents  # FIXTURE map camera placeholder
            self.counts["zoom"] += 1
            return self._record(event, ["zoom", raw.sequence, op.binding_revision], raw, op)
        reason = self.radio.submit(op, self.now)
        if reason != pb.OK:
            self.counts["denied"] += 1
            name = enum_name(pb.TuneOutcome, "reason", reason)
            return self._record(event, ["denied", raw.sequence, name], raw, op)
        self.last_op = op
        self.requested_hz = self.radio.mirror.state.frequency_hz + op.detents * STEP_HZ
        self.counts["tune"] += 1
        return self._record(event, ["tune", raw.sequence, op.binding_revision,
                                    op.expected_state_revision], raw, op)

    def _outcome(self, op):
        return self.api.lookup(self.radio, op)

    def ack(self):
        """FIXTURE provider: receipt without effect."""
        op = self.radio.active
        if op is None:
            return self._record("ack", ["idle"])
        self.radio.result(self.pb.ACKNOWLEDGED, op, now=self.now)
        outcome = self._outcome(op)
        state = self.radio.mirror.current
        return self._record("ack", [op.request_id, enum_name(outcome, "phase", outcome.phase),
                                    state.state_revision if state else None], outcome)

    def confirm(self):
        """FIXTURE provider: verified effect with fresh evidence."""
        pb = self.pb
        op = self.radio.active
        if op is None:
            return self._record("confirm", ["idle"])
        hz = self.radio.mirror.state.frequency_hz + op.detents * STEP_HZ
        self.evidence += 1
        self.radio.result(pb.CONFIRMED, op, now=self.now, evidence_id=self.evidence, hz=hz)
        outcome = self._outcome(op)
        state = self.radio.mirror.current
        if outcome.phase == pb.CONFIRMED:
            # The shell's mirror follows the service's confirmed state.
            self.dial.radio.install(state, self.now)
        return self._record("confirm", [op.request_id, enum_name(outcome, "phase", outcome.phase),
                                        outcome.effect_revision,
                                        state.frequency_hz if state else None], outcome)

    def advance(self, ns):
        """Move the injected clock; a passed deadline closes active work."""
        if ns < 0:
            raise ValueError("clock regression")
        self.now += ns
        self.radio.expire(self.now)
        phase = None
        if self.last_op is not None:
            outcome = self._outcome(self.last_op)
            phase = enum_name(outcome, "phase", outcome.phase)
        return self._record("advance", [self.now, phase,
                                        self.radio.mirror.current is not None])

    # ------------------------------------------------------------------ view
    def view(self):
        """Observable state snapshot. Confirmed values come only from the service mirror."""
        pb, d = self.pb, self.dial
        state = self.radio.mirror.current

        def mode(decision):
            return enum_name(pb.BindingDecision, "mode", decision.mode) if decision else ""

        def rev(decision):
            return decision.binding_revision if decision else 0

        request = {"id": 0, "phase": "", "hz": 0, "pending": False}
        op = self.last_op
        if op is not None:
            outcome = self._outcome(op)
            request = {"id": op.request_id, "hz": self.requested_hz,
                       "phase": enum_name(outcome, "phase", outcome.phase),
                       "pending": self.radio.active is op}
        return {
            "now": self.now,
            "foreground": self.foreground,
            "confirmedKnown": state is not None,
            "confirmedHz": state.frequency_hz if state else 0,
            "confirmedRevision": state.state_revision if state else 0,
            "confirmedFresh": bool(state) and self.now < state.valid_until_ns,
            "request": request,
            "activeMode": mode(d.active), "activeRevision": rev(d.active),
            "offerMode": mode(d.offer), "offerRevision": rev(d.offer),
            "deferredMode": mode(d.deferred), "deferredRevision": rev(d.deferred),
            "held": d.held,
            "cut": d.cut,
            "face": dict(self.face),
            "rightSequence": self.sequence[pb.RIGHT],
            "leftSequence": self.sequence[pb.LEFT],
            "leftTotal": self.left_total,
            "leftPressed": self.pressed[pb.LEFT],
            "rightPressed": self.pressed[pb.RIGHT],
            "inTransit": [t.sequence for t in self.in_transit],
            "zoom": self.zoom_level,
            "counts": dict(self.counts),
            "log": self.log[-12:],
        }


def run(cabin, steps):
    """Apply scenario steps such as ["turn", "right", 1] and return their results."""
    pb = cabin.pb
    sides = {"left": pb.LEFT, "right": pb.RIGHT}
    results = []
    for name, *args in steps:
        if name in ("turn", "turn_delayed"):
            result = cabin.turn(sides[args[0]], args[1], delay=name == "turn_delayed")
        elif name in ("press", "release"):
            result = getattr(cabin, name)(sides[args[0]])
        elif name in ("deliver", "repeat", "ack", "confirm", "reset"):
            result = getattr(cabin, name)()
        elif name in ("request", "advance"):
            result = getattr(cabin, name)(args[0])
        elif name == "receipt":
            result = cabin.receipt(*args)
        else:
            raise ValueError(f"unknown step {name}")
        results.append(result)
    return results


VIEW_KEYS = ("counts", "confirmedKnown", "confirmedHz", "confirmedRevision", "zoom")


def play(cabin, scenarios):
    """Run named scenarios from fresh state.

    Returns the results, the JSON-lines trace and invariant violations.
    """
    results, chunks, violations = {}, [], []
    for name, steps in scenarios.items():
        cabin.reset()
        results[name] = run(cabin, steps)
        view = cabin.view()
        results[name + "/view"] = {k: view[k] for k in VIEW_KEYS}
        violations += [f"{name}: {v}" for v in invariants.check(cabin.log)]
        chunks.append(json.dumps({"scenario": name}) + "\n" + cabin.trace())
    return results, "".join(chunks), violations
