#!/bin/sh
# E09 on the target (the rig puts it there): the Databroker killed with its clients connected. No ss in the image:
# /proc/net/tcp(6), port 55555 = D903. Prints key=value lines the case reads, and a "refusal AT EXIT TEXT" line for
# every request refused after the kill.
# The red demonstration: with /tmp/ivx-e09-no-provider there (run.py --prepare), the stand-in is stopped before the
# kill, so nobody provides the signal and the case must fail at its bound.
U=kuksa-databroker; SIM=ivx-flexgw-sim
ANSWER_S=10; END_S=20   # the answer's bound (the case judges it too), and how long the clients are waited for
req() { timeout 2 $SIM --request v2 Vehicle.Cabin.HVAC.Station.Row1.Driver.Temperature 22.5; }
up() { cut -d' ' -f1 /proc/uptime; }
since() { awk -v a="$(up)" -v b="$t0" 'BEGIN{printf "%.2f", a-b}'; }
past() { awk -v d="$1" -v m="$2" 'BEGIN{exit !(d >= m)}'; }
count() { awk -v st="$1" 'NR>1 { split($2,a,":"); if (a[2]=="D903" && $4==st) n++ } END { print n+0 }' /proc/net/tcp /proc/net/tcp6; }
req >/tmp/e09-before.txt 2>&1; echo "request_before=$?"
pid=$(systemctl show -p MainPID --value $U); clients=$(count 01); echo "pid=$pid listening=$(count 0A) clients=$clients"
[ -e /tmp/ivx-e09-no-provider ] && { systemctl stop $SIM; echo "provider=stopped"; }
t0=$(up); kill -KILL "$pid"
listen=""; back=""; answered=""; asking=1; tries=0; rc=none; next=0
while :; do
  # The clients are counted with no request of ours under way: its connection would count as one of them.
  d=$(since); np=$(systemctl show -p MainPID --value $U)
  if [ -z "$listen" ] && [ "$np" != "$pid" ] && [ "$np" != 0 ] && [ "$(count 0A)" -gt 0 ]; then listen=$d; fi
  if [ -n "$listen" ] && [ -z "$back" ] && [ "$(count 01)" -ge "$clients" ]; then back=$d; fi
  # Asked about twice a second from the kill until it is answered or the bound is over.
  if [ -n "$asking" ] && past "$d" "$next"; then
    next=$(awk -v d="$d" 'BEGIN{print d+0.5}'); tries=$((tries+1))
    text=$(req 2>&1); rc=$?; at=$(since)
    if [ $rc = 0 ]; then answered=$at; asking=""
    else echo "refusal $at $rc $(echo "$text" | tail -1 | cut -c1-160)"; past "$at" $ANSWER_S && asking=""; fi
  fi
  [ -n "$back" ] && [ -z "$asking" ] && break
  past "$d" $END_S && break
  sleep 0.2
done
echo "new_pid=$(systemctl show -p MainPID --value $U) listening_after=${listen:-none} clients_back_after=${back:-none} clients_now=$(count 01)"
echo "request_after=$rc answered_after=${answered:-none} tries=$tries"
[ -e /tmp/ivx-e09-no-provider ] && systemctl start $SIM
exit 0
