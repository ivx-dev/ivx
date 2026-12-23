#!/bin/bash
# PLT-COM-T01 on one host: the running stack (theia start -d --instance $N).
# Each step's evidence is the RECEIVING process's line in ivx-t01.jsonl.
set -u
N=${N:-7}
cd "$(dirname "$0")"
source "$THEIA_ROOT/env.sh" >/dev/null 2>&1
T=install/central/ivx-t01.jsonl
mark() { echo "{\"step\":\"$1\"}" >> "$T"; }
turn() { theia cast Shell PhysicalEvent --instance "$N" --data "{\"kind\":\"EventKind_TURN\",\"detents\":$2,\"sequence\":$1,\"control\":\"Control_RIGHT\"}" >/dev/null 2>&1; sleep 1.5; }
pids() { tdb -i "$N" ps | awk '$3=="console"||$3=="tuner" {printf "%s=%s ", $3, $1}'; echo; }

mark "1 baseline"; echo "1 pids: $(pids)"; turn 11 1
mark "2 kill -9 tuner"; kill -9 "$(tdb -i "$N" ps | awk '$3=="tuner"{print $1}')"; sleep 3
echo "2 pids: $(pids)"; turn 12 1
mark "3 a request for the old generation"
old=$(grep '"event":"init"' "$T" | head -1 | sed 's/.*"session":\([0-9]*\).*/\1/')
theia cast Radio TuneStep --instance "$N" --data "{\"request_id\":9001,\"provider_session\":$old,\"expected_state_revision\":31,\"detents\":1}" >/dev/null 2>&1; sleep 1.5
mark "4 kill -9 console"; kill -9 "$(tdb -i "$N" ps | awk '$3=="console"{print $1}')"; sleep 3
echo "4 pids: $(pids)"; turn 13 1
mark "5 tuner terminated: the route has no peer"; tdb -i "$N" terminate tuner >/dev/null 2>&1; sleep 2
echo "5 pids: $(pids)"; turn 14 1
mark "6 tuner started again"; tdb -i "$N" restart tuner >/dev/null 2>&1; sleep 3
echo "6 pids: $(pids)"; turn 15 1
