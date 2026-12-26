#!/usr/bin/env python3
"""D3: Nina and Climate, in a guest of one's own (ivx-controller, 26 December 2026).

    python3 climate_d3.py RUN --port P --out DIR [--case ac direction ...]

RUN is a running guest's folder, P its ssh port. The command starts and stops no guest. Each case is a new conversation with
Nina, asked by her own try tool, with Climate open in the middle, and is judged by the car's state that Climate draws
(the Databroker, read with the emulator's token) and by the tools she called; one picture of Climate per case is kept for
a person's eyes.

    ac          "turn on the air conditioning": she says the car has none, and NOTHING changes: no setting tool is called,
                every climate signal (temperatures, fans of both sides, air direction, recirculation, defrosters, the air
                conditioning itself) is as it was.
    direction, recirculation, front, rear, power, automatic, sync, maxdefrost
                one sentence each; after it, Climate shows the change.

Where the car's standard signals (VSS) have the setting, the run reads it. Power, automatic, sync and max defrost have no
standard signal: until Climate's maker names where its view says them, those cases read only the tools she called and
are NOT SEEN for "Climate shows", never passed. A case that reads no change where one is wanted is FAIL.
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

# name: (her sentence, the signal that shows it or None, what it must become: a value, or a test of the value)
SENTENCES = {
    "direction": ("point the air at my feet", f"{D}.AirDistribution", lambda v: isinstance(v, str) and "DOWN" in v.upper()),
    "recirculation": ("turn on recirculation", f"{HVAC}.IsRecirculationActive", lambda v: v is True),
    "front": ("turn on the front defroster", f"{HVAC}.IsFrontDefrosterActive", lambda v: v is True),
    "rear": ("turn on the rear defroster", f"{HVAC}.IsRearDefrosterActive", lambda v: v is True),
    "power": ("turn the climate off", None, None),
    "automatic": ("set the climate to automatic", None, None),
    "sync": ("make the passenger side the same as mine", None, None),
    "maxdefrost": ("clear the windscreen as fast as you can", None, None),
}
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


def judge_sentence(name, said, calls, before, after):
    words, signal, want = SENTENCES[name]
    rows = [("she answered", bool(said.strip()), said[:240] or "nothing")]
    if signal is None:
        took = setting_calls(calls) or [(t, o) for t, _, o, _ in calls if t.startswith("hvac_")]
        rows.append(("a Climate tool is called for it", bool(took), str(took) or "no hvac_ call"))
        rows.append(("Climate shows it", None, "no standard signal: where Climate's view says this is not yet named (NOT SEEN)"))
        return rows
    v = after.get(signal)
    rows.append((f"Climate shows it ({signal.rsplit('.', 1)[1]})", bool(want(v)), f"{before.get(signal)} -> {v}"))
    others = {k: x for k, x in changed(before, after).items() if k != signal}
    rows.append(("nothing else changed", not others, json.dumps(others) if others else "as it was"))
    return rows


# ---- the guest ----

def state(g):
    return {k: g.car_value(k) for k in SIGNALS}


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("run", type=pathlib.Path)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--out", type=pathlib.Path, required=True)
    p.add_argument("--case", nargs="+", choices=ORDER, default=ORDER)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    g = n.Guest(a.port, a.run, a.out)
    lines, red, unseen = [], 0, 0
    for name in [c for c in ORDER if c in a.case]:
        g.ask("open the climate")
        time.sleep(3)
        before = state(g)
        words = "turn on the air conditioning" if name == "ac" else SENTENCES[name][0]
        calls, said = g.ask(words)
        time.sleep(4)
        after = state(g)
        g.shot(f"d3-{name}")
        rows = judge_ac(said, calls, before, after) if name == "ac" else judge_sentence(name, said, calls, before, after)
        bad = any(ok is False for _, ok, _ in rows)
        seen = all(ok is not None for _, ok, _ in rows)
        red += bad
        unseen += (not bad and not seen)
        lines += [f"## {name}: {words!r}: {'FAIL' if bad else 'PASS' if seen else 'NOT SEEN'}  (picture d3-{name}.png)",
                  f"- her calls: {[(t, o) for t, _, o, _ in calls] or 'none'}"]
        lines += [f"- {'PASS' if ok else 'NOT SEEN' if ok is None else 'FAIL'} {what}: {why}" for what, ok, why in rows] + [""]
        (a.out / "d3.txt").write_text("\n".join(lines))
    head = f"# D3, Nina and Climate: {red} FAIL, {unseen} NOT SEEN of {len(a.case)} (not seen is not passed)\n\n"
    (a.out / "d3.txt").write_text(head + "\n".join(lines))
    print(head + "\n".join(lines), flush=True)
    return 1 if red else 2 if unseen else 0


if __name__ == "__main__":
    sys.exit(main())
