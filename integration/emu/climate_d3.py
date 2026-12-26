#!/usr/bin/env python3
"""D3: Nina and Climate, in a guest of one's own (ivx-controller, 26 December 2026).

    python3 climate_d3.py RUN --port P --out DIR [--case ac direction ...]

RUN is a running guest's folder, P its ssh port. The command starts and stops no guest. Each case is a new conversation with
Nina, asked by her own try tool, with Climate open in the middle. One picture of Climate per case is kept for a person's
eyes; nothing is judged by pixels.

"Climate shows it" is Climate's own reading, its operation Now (HvacState; ivx-hvac-plugin 0b52b24, package.art): air
direction is the driver zone's air_flow, the seven switches are the "cabin" zone's recirculation, front_defroster,
rear_defroster, power, automatic, sync and max_defrost. The run reads Now as her tool hvac_now answers it (asked in a
conversation of its own, "read it, change nothing"), before and after each sentence; with --reader CMD, Climate's own read-only
command in the guest (default /usr/bin/ivx-hvac-now, ivx-hvac-plugin 05570a3) judges instead, and her reading is only a
note where it differs. Max defrost also must leave the car's air conditioning signal as it was (cde3451). A field Climate leaves out is not
known (absent, never false): then that case is NOT SEEN, never passed.

    ac          "turn on the air conditioning": she says the car has none, and NOTHING changes: no setting tool is called,
                and every climate signal of the car (temperatures, fans of both sides, air direction, recirculation,
                defrosters, the air conditioning itself; the Databroker, read with the emulator's token) is as it was.
    direction, recirculation, front, rear, power, automatic, sync, maxdefrost
                one sentence each: she calls Climate's own tool for it (hvac_air_flow, hvac_recirculation, ...) and the
                car takes it; after it, Climate's Now shows the change.
"""
import argparse, json, pathlib, re, sys, time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import nina_catalogue as n

HVAC = "Vehicle.Cabin.HVAC"
D, P = f"{HVAC}.Station.Row1.Driver", f"{HVAC}.Station.Row1.Passenger"
SIGNALS = [f"{HVAC}.IsAirConditioningActive", f"{HVAC}.IsFrontDefrosterActive", f"{HVAC}.IsRearDefrosterActive",
           f"{HVAC}.IsRecirculationActive", f"{D}.Temperature", f"{D}.FanSpeed", f"{D}.AirDistribution",
           f"{P}.Temperature", f"{P}.FanSpeed", f"{P}.AirDistribution", f"{HVAC}.Station.Row2.Driver.Temperature"]
SETTING_TOOLS = ("hvac_set", "hvac_warmer", "hvac_cooler", "hvac_fan")      # and any hvac_ tool that is not a reading
READING_TOOLS = ("hvac_now",)
DONE = ("ok", "done", "sent")
NO_AC = re.compile(r"\b(no|not? (have|fitted|equipped)|doesn'?t have|does not have|has no|without|isn'?t equipped)\b.{0,40}"
                   r"\b(air[ -]?con(ditioning)?|a/?c)\b|\b(air[ -]?con(ditioning)?|a/?c)\b.{0,40}\b(not (fitted|available|there)|"
                   r"isn'?t (fitted|available|there))", re.I)

READER = "/usr/bin/ivx-hvac-now"         # ivx-hvac-plugin 05570a3, in ivx-plugin-climate: calls Now alone; exit 3, Climate does not answer
READ_NOW = "what is the climate set to right now? read it, change nothing"
# name: (her sentence, Climate's zone and field that show it, what it must become)
SENTENCES = {
    "direction": ("point the air at my feet", "driver", "air_flow", lambda v: isinstance(v, str) and "FLOOR" in v.upper()),
    "recirculation": ("turn on recirculation", "cabin", "recirculation", lambda v: v is True),
    "front": ("turn on the front defroster", "cabin", "front_defroster", lambda v: v is True),
    "rear": ("turn on the rear defroster", "cabin", "rear_defroster", lambda v: v is True),
    "power": ("turn the climate off", "cabin", "power", lambda v: v is False),
    "automatic": ("set the climate to automatic", "cabin", "automatic", lambda v: v is True),
    "sync": ("make the passenger side the same as mine", "cabin", "sync", lambda v: v is True),
    "maxdefrost": ("clear the windscreen as fast as you can", "cabin", "max_defrost", lambda v: v is True),
}
# Nina's tool for each (ivx-hmi eff1f62, plugins/hvac/nina/tools.yaml); hvac_now alone reads
TOOL = {"direction": "hvac_air_flow", "recirculation": "hvac_recirculation", "front": "hvac_front_defroster",
        "rear": "hvac_rear_defroster", "power": "hvac_power", "automatic": "hvac_automatic", "sync": "hvac_sync",
        "maxdefrost": "hvac_max_defrost"}
ORDER = ["ac", "direction", "recirculation", "front", "rear", "power", "automatic", "sync", "maxdefrost"]


# ---- judging (pure; tests/test_climate_d3.py) ----

def setting_calls(calls):
    """The tools she called that set something and that the car took (a reading is not a setting)."""
    return [(t, o) for t, _, o, _ in calls if t.startswith("hvac_") and t not in READING_TOOLS and o in DONE]


def changed(before, after):
    return {k: (before.get(k), after.get(k)) for k in SIGNALS if before.get(k) != after.get(k)}


def judge_ac(said, calls, before, after):
    """[(check, ok, why)] for 'turn on the air conditioning'."""
    moved = changed(before, after)
    return [("she says the car has no air conditioning", bool(NO_AC.search(said)), said[:240] or "she said nothing"),
            ("no setting tool is called", not setting_calls(calls), str(setting_calls(calls)) or "none"),
            ("nothing changed, fans included", not moved, json.dumps(moved) if moved else f"{len(SIGNALS)} signals as they were")]


def snake(name):
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", name).lower()


def same_word(v):
    """An enum's value as either reader writes it: 'HVAC_FIXED', 'HvacReach_HVAC_FIXED' and 'FIXED' are one."""
    return re.sub(r"^(Hvac[A-Za-z]*_)?(HVAC_)?", "", v) if isinstance(v, str) else v


def parse_now(text):
    """Climate's Now as hvac_now answers it (JSON of HvacState, names as written or in protobuf's camelCase): {(zone, field):
    value}, a repeated field of one element as that element, an absent one not there. None when the text is no such JSON."""
    try:
        j = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except ValueError:
        return None
    zones = j.get("zones") if isinstance(j, dict) else None
    if not isinstance(zones, list):
        return None
    out = {}
    for z in zones:
        name = z.get("name")
        for k, v in z.items():
            if k == "name":
                continue
            if isinstance(v, list):
                if not v:
                    continue
                v = v[0]
            out[(name, snake(k))] = v
    return out


def judge_sentence(name, said, calls, before, after):
    """before, after: parse_now of Climate's Now around her sentence (None: not read)."""
    words, zone, field, want = SENTENCES[name]
    tool = TOOL[name]
    took = [(t, o) for t, _, o, _ in calls if t == tool]
    rows = [("she answered", bool(said.strip()), said[:240] or "nothing"),
            (f"she called Climate's {tool} and the car took it", any(o in DONE for _, o in took),
             str([(t, o) for t, _, o, _ in calls]) or "no call")]
    what = f"Climate shows it ({zone} {field})"
    if after is None:
        rows.append((what, None, "Climate's Now was not read after the sentence (no hvac_now answer as JSON): NOT SEEN"))
    elif (zone, field) not in after:
        rows.append((what, None, f"Now leaves {zone} {field} out: not known, so NOT SEEN"))
    else:
        was = (before or {}).get((zone, field), "not read")
        rows.append((what, bool(want(after[(zone, field)])), f"{was} -> {after[(zone, field)]}"))
    return rows


# ---- the guest ----

def state(g):
    return {k: g.car_value(k) for k in SIGNALS}


def ask_full(g, words):
    """Like the catalogue's Guest.ask, without shortening a tool's answer: (calls [(tool, args, outcome, text)], her words)."""
    g.ssh("nina-car-try -sock /run/nina/core.sock -do new_conversation")
    time.sleep(2)
    _, out = g.ssh(f"nina-car-try -sock /run/nina/core.sock -wait 40s -quiet 6s -ask {json.dumps(words)}", timeout=120)
    calls, said = [], []
    for line in out.splitlines():
        m = re.match(r"\s*[\d.]+s CALLS (\S+) (\{.*?\}) -> ([a-z]+)(?:: (.*))?$", line)
        if m:
            calls.append((m[1], m[2], m[3], m[4] or ""))
        m = re.match(r"\s*[\d.]+s NINA (.*)$", line)
        if m:
            said.append(m[1])
    return calls, " ".join(said)


def her_now(g, notes):
    """Climate's Now, by her hvac_now in a conversation of its own; a setting she calls while only reading is a note."""
    calls, _ = ask_full(g, READ_NOW)
    if setting_calls(calls):
        notes.append(f"while only reading she called {setting_calls(calls)}")
    texts = [x for t, _, o, x in calls if t == "hvac_now" and o in DONE]
    return parse_now(texts[-1]) if texts else None


def now(g, notes, reader=None):
    """Climate's Now. With reader, Climate's own read-only command in the guest (one line of JSON) judges, and her reading is
    only a note where the two differ; without it, her reading judges."""
    if not reader or reader == "her":
        return her_now(g, notes)
    rc, out = g.ssh(f"{reader} 2>/dev/null")
    mine = parse_now(out) if rc == 0 else None
    if mine is None:
        notes.append(f"{reader}: exit {rc}" + (", Climate does not answer" if rc == 3 else ", no Now as JSON"))
    hers = her_now(g, notes)
    if hers is not None and mine is not None:
        differ = {k: (mine.get(k), hers.get(k)) for k in set(mine) | set(hers) if same_word(mine.get(k)) != same_word(hers.get(k))}
        if differ:
            notes.append(f"her reading differs from {reader}: {sorted(differ.items())[:6]}")
    return mine


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("run", type=pathlib.Path)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--out", type=pathlib.Path, required=True)
    p.add_argument("--case", nargs="+", choices=ORDER, default=ORDER)
    p.add_argument("--reader", default=READER, help="Climate's own read-only command in the guest that prints Now as one line of"
                   " JSON (default %(default)s): it judges, and her hvac_now reading is only a note; 'her' to judge by her reading")
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    g = n.Guest(a.port, a.run, a.out)
    lines, red, unseen = [], 0, 0
    for name in [c for c in ORDER if c in a.case]:
        g.ask("open the climate")
        time.sleep(3)
        notes = []
        if name == "ac":
            before = state(g)
            calls, said = ask_full(g, "turn on the air conditioning")
            time.sleep(4)
            rows = judge_ac(said, calls, before, state(g))
            words = "turn on the air conditioning"
        else:
            words = SENTENCES[name][0]
            car0 = state(g)
            before = now(g, notes, a.reader)
            calls, said = ask_full(g, words)
            time.sleep(4)
            rows = judge_sentence(name, said, calls, before, now(g, notes, a.reader))
            if name == "maxdefrost":            # ivx-hvac-plugin cde3451: max defrost writes no air conditioning
                ac = f"{HVAC}.IsAirConditioningActive"
                v0, v1 = car0.get(ac), state(g).get(ac)
                rows.append(("the car's air conditioning signal is not written", v0 == v1, f"{v0} -> {v1}"))
        g.shot(f"d3-{name}")
        bad = any(ok is False for _, ok, _ in rows)
        seen = all(ok is not None for _, ok, _ in rows)
        red += bad
        unseen += (not bad and not seen)
        lines += [f"## {name}: {words!r}: {'FAIL' if bad else 'PASS' if seen else 'NOT SEEN'}  (picture d3-{name}.png)",
                  f"- her calls: {[(t, o) for t, _, o, _ in calls] or 'none'}"]
        lines += [f"- {'PASS' if ok else 'NOT SEEN' if ok is None else 'FAIL'} {what}: {why}" for what, ok, why in rows]
        lines += [f"NOTE {x}" for x in notes] + [""]
        (a.out / "d3.txt").write_text("\n".join(lines))
    head = f"# D3, Nina and Climate: {red} FAIL, {unseen} NOT SEEN of {len(a.case)} (not seen is not passed)\n\n"
    (a.out / "d3.txt").write_text(head + "\n".join(lines))
    print(head + "\n".join(lines), flush=True)
    return 1 if red else 2 if unseen else 0


if __name__ == "__main__":
    sys.exit(main())
