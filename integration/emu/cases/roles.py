"""AGL's role loopbacks, read by the rig itself from a pw-dump (s-223d3b6a step 2 review): every application's sound
passes through one pair per role, and the audio service never writes one. So any of them off its neutral setting is
another writer:
- every `output.loopback.sink.role.*` at volume 1.0 (and channelVolumes 1.0 when it has them), unmuted;
- every `input.loopback.sink.role.*` with `policy.role-based.action.*` `mix`, so AGL's built-in policy neither ducks
  nor corks.
Read from the node's own props and its Props param, never from the tool's verdict. No role loopback at all is a
failure, not a pass."""
import json

OUT, IN = "output.loopback.sink.role.", "input.loopback.sink.role."
ACTIONS = ("policy.role-based.action.lower-priority", "policy.role-based.action.same-priority")


def nodes(dump_text):
    """[(serial, name, props, Props)] of the role loopbacks in a pw-dump's JSON."""
    got = []
    for o in json.loads(dump_text):
        if o.get("type") != "PipeWire:Interface:Node":
            continue
        info = o.get("info") or {}
        props = info.get("props") or {}
        name = props.get("node.name", "")
        if name.startswith(OUT) or name.startswith(IN):
            params = (info.get("params") or {}).get("Props") or [{}]
            got.append((props.get("object.serial", o.get("id")), name, props, params[0] or {}))
    return got


def problems(dump_text):
    """(count of role loopbacks, [what is off, naming the node]); a dump that does not parse is one problem."""
    try:
        found = nodes(dump_text)
    except (ValueError, TypeError, AttributeError) as e:
        return 0, [f"the pw-dump does not parse: {e}"]
    bad = []
    for serial, name, props, p in found:
        where = f"{name} (serial {serial})"
        if name.startswith(OUT):
            vol, mute, ch = p.get("volume"), p.get("mute"), p.get("channelVolumes") or []
            if vol is None or abs(float(vol) - 1.0) > 1e-3:
                bad.append(f"{where} volume {vol}")
            if mute:
                bad.append(f"{where} muted")
            off = [c for c in ch if abs(float(c) - 1.0) > 1e-3]
            if off:
                bad.append(f"{where} channelVolumes {ch}")
        else:
            for k in ACTIONS:
                if props.get(k, "mix") != "mix":
                    bad.append(f"{where} {k.rsplit('.', 1)[1]} {props[k]}")
    if not found:
        bad.append("no role loopback in the dump")
    return len(found), bad
