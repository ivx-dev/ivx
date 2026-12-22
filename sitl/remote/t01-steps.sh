#!/bin/bash
# PLT-COM-T01's steps against the running stack (scripts/sitl-remote starts
# it). Stimuli come from outside: Theia's own `theia cast` and `tdb`, and
# kill -9. Evidence is never the sender's: each step waits for the RECEIVING
# process's line in $TRACE, and check_t01.py judges the whole trace.
set -u
: "${N:?supervisor instance}" "${PIDFILE:?supervisor pid file}" "${TRACE:?trace file}"

# The supervisor's child of that name, from the process table ("—" when it
# has none): instant, where `tdb ps` takes seconds.
child() {
  local p
  p=$(pgrep -P "$(cat "$PIDFILE" 2>/dev/null || echo 0)" -x "$1" | head -1)
  echo "${p:-—}"
}
pids() { printf '"console":"%s","tuner":"%s"' "$(child console)" "$(child tuner)"; }
# Wait at most $3 seconds (default 10) for something.
until_ok() {
  local end=$((SECONDS + ${2:-10}))
  while [ "$SECONDS" -lt "$end" ]; do eval "$1" && return 0; sleep 0.1; done
  echo "timeout: $1" >&2
  return 1
}
# Until the trace has $2 lines matching $1 (receiver lines).
wait_for() { until_ok "[ \"\$(grep -c -- '$1' \"\$TRACE\")\" -ge $2 ]" "${3:-10}"; }
# Until the supervisor shows child $1 with a pid other than $2.
wait_child() { until_ok "p=\$(child $1); [ \"\$p\" != — ] && [ \"\$p\" != '$2' ]" "${3:-10}"; }
mark() { printf '{"step":"%s","pids":{%s}}\n' "$1" "$(pids)" >> "$TRACE"; }
turn() {
  theia cast Shell PhysicalEvent --instance "$N" \
    --data "{\"kind\":\"EventKind_TURN\",\"detents\":1,\"sequence\":$1,\"control\":\"Control_RIGHT\"}" >/dev/null
}

wait_child console "" && wait_child tuner "" && wait_for '"event":"init"' 1

mark "1 baseline"
turn 11; wait_for '"event":"recv_outcome"' 1

mark "2 tuner killed"
old=$(child tuner); kill -9 "$old"; wait_child tuner "$old"; wait_for '"event":"init"' 2
turn 12; wait_for '"event":"recv_outcome"' 2

mark "3 a request for the old generation"
first=$(grep -m1 '"event":"init"' "$TRACE" | sed 's/.*"session":\([0-9]*\).*/\1/')
theia cast Radio TuneStep --instance "$N" \
  --data "{\"request_id\":9001,\"provider_session\":$first,\"expected_state_revision\":31,\"detents\":1}" >/dev/null
wait_for '"event":"recv_outcome"' 3

mark "4 console killed"
old=$(child console); kill -9 "$old"; wait_child console "$old"
turn 13; wait_for '"event":"recv_outcome"' 4

mark "5 tuner held stopped"
tdb -i "$N" terminate tuner >/dev/null
until_ok '[ "$(child tuner)" = — ]'
turn 14; wait_for '"event":"no_route_to_radio"' 1

mark "6 tuner started again"
tdb -i "$N" restart tuner >/dev/null; wait_child tuner "—"; wait_for '"event":"init"' 3
turn 15; wait_for '"event":"recv_outcome"' 5

mark "end"
