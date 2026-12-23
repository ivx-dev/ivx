#!/bin/bash
# PLT-COM-T04's steps, on the stack T01 leaves running (scripts/sitl-remote).
# Writes the live inventory's inputs to $OUT and marks steps in $TRACE;
# check_t04.py judges both.
set -u
: "${N:?supervisor instance}" "${PIDFILE:?supervisor pid file}" "${TRACE:?trace file}" "${OUT:?report dir}" "${WS:?workspace}"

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
    --data "{\"kind\":\"EventKind_TURN\",\"detents\":$2,\"sequence\":$1,\"control\":\"Control_RIGHT\"}" >/dev/null
}
snapshot() {  # what the inventory is checked against, at one moment
  tdb -i "$N" ps > "$OUT/$1-ps.txt" 2>&1
  tipc nametable show > "$OUT/$1-names.txt" 2>&1
  for c in console tuner; do
    p=$(child "$c")
    [ -n "$p" ] && [ -r "/proc/$p/cmdline" ] && tr '\0' ' ' < "/proc/$p/cmdline" > "$OUT/$1-$c-cmdline.txt"
  done
}

# T01 leaves the tuner started again after a hold (tdb terminate, tdb
# restart). Is it supervised again? It crashes; the supervisor should restart it.
mark "h a crash after a hold and a restart"
held=$(child tuner)
kill -9 "$held"
wait_child tuner "$held" 2>/dev/null
sleep 1

# Steps 7 to 9 on a stack started afresh, so they see the ordinary restart path.
mark "fresh stack"
theia stop --instance "$N" >/dev/null 2>&1
inits=$(grep -c '"node":"radio","event":"init"' "$TRACE")
theia start -d --instance "$N" >/dev/null 2>&1
wait_child console "" && wait_child tuner "" && wait_for '"node":"radio","event":"init"' $((inits + 1))
sleep 0.5

snapshot inventory

mark "7 crash after dispatch"
old=$(child tuner)
inits=$(grep -c '"node":"radio","event":"init"' "$TRACE")
turn 31 5   # 5 detents: the Radio dies after receiving the request
wait_for '"event":"crash_after_dispatch"' 1
wait_child tuner "$old"
wait_for '"node":"radio","event":"init"' $((inits + 1))

mark "8 the next turn after the crash"
outcomes=$(grep -c '"event":"recv_outcome"' "$TRACE")
turn 32 1
wait_for '"event":"recv_outcome"' $((outcomes + 1))

# A second owner of the Radio's endpoint: the same executable, arguments and
# environment as the supervisor's tuner, started beside it (not by it).
mark "9 a second owner of the Radio's endpoint"
sup=$(child tuner)
mapfile -d '' args < "/proc/$sup/cmdline"
mapfile -d '' envs < "/proc/$sup/environ"
( cd "$(readlink "/proc/$sup/cwd")" && exec env -i "${envs[@]}" setsid "${args[@]}" ) \
  > "$OUT/second-owner.log" 2>&1 &
second=$!
echo "$second" > "$OUT/second-owner.pid"
for _ in $(seq 50); do
  [ "$(grep -c "\"pid\":$second,\"node\":\"radio\",\"event\":\"init\"" "$TRACE")" -ge 1 ] && break
  kill -0 "$second" 2>/dev/null || break
  sleep 0.1
done
sleep 0.5
snapshot second-owner
outcomes=$(grep -c '"event":"recv_outcome"' "$TRACE")
turn 33 1; wait_for '"event":"recv_outcome"' $((outcomes + 1))
turn 34 1; wait_for '"event":"recv_outcome"' $((outcomes + 2))
# Its own exit code if it has ended by now (78: the address is taken), else 143 from this kill.
kill "$second" 2>/dev/null
wait "$second" 2>/dev/null
echo "exit=$?" > "$OUT/second-owner-state.txt"

mark "t04 end"
