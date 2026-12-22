#!/bin/sh
# E09 on the target (the rig puts it there): the Databroker killed with its clients connected. No ss in the image:
# /proc/net/tcp(6), port 55555 = D903. Prints key=value lines the case reads.
U=kuksa-databroker
REQ="ivx-flexgw-sim --request v2 Vehicle.Cabin.HVAC.Station.Row1.Driver.Temperature 22.5"
up() { cut -d' ' -f1 /proc/uptime; }
count() { awk -v st="$1" 'NR>1 { split($2,a,":"); if (a[2]=="D903" && $4==st) n++ } END { print n+0 }' /proc/net/tcp /proc/net/tcp6; }
$REQ >/tmp/e09-before.txt 2>&1; echo "request_before=$?"
pid=$(systemctl show -p MainPID --value $U); clients=$(count 01); echo "pid=$pid listening=$(count 0A) clients=$clients"
t0=$(up); kill -KILL $pid
listen=""; back=""
while :; do
  t=$(up); d=$(awk -v a=$t -v b=$t0 'BEGIN{printf "%.2f", a-b}')
  np=$(systemctl show -p MainPID --value $U)
  if [ -z "$listen" ] && [ "$np" != "$pid" ] && [ "$np" != 0 ] && [ "$(count 0A)" -gt 0 ]; then listen=$d; fi
  if [ -n "$listen" ] && [ -z "$back" ] && [ "$(count 01)" -ge "$clients" ]; then back=$d; fi
  [ -n "$back" ] && break
  awk -v d=$d 'BEGIN{exit !(d > 20)}' && break
  sleep 0.2
done
echo "new_pid=$(systemctl show -p MainPID --value $U) listening_after=${listen:-none} clients_back_after=${back:-none} clients_now=$(count 01)"
$REQ >/tmp/e09-after.txt 2>&1; echo "request_after=$?"; tail -2 /tmp/e09-after.txt | cut -c1-160
