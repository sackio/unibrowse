#!/bin/bash
# server7 x2 (s0 dropped 11-26: node at 99% CPU requests, s0 sat Pending 35m) + worker16 x7 signup slots, one cron fork (business 11-23 11:02). Lives in a script because
# cron turns every unescaped % into a newline: the inline ${p%%:*} loop never ran (11-23 11:02-20:40).
cd /mnt/nas/data/code/drover/drover/outreach || exit 1
for p in s7b:server7:1 s7b:server7:2 w16:worker16:0 w16:worker16:1 w16:worker16:2 w16:worker16:3 w16:worker16:4 w16:worker16:5 w16:worker16:6; do
  t=${p%%:*}; r=${p#*:}; n=${r%%:*}; s=${r#*:}
  # hold-<node> holds an epoch: no NEW pods on that node until then (running pods finish). quantum-library 11-25 14:01.
  h=/tmp/drover-signups-hold-$n; [ -s "$h" ] && [ "$(date +%s)" -lt "$(cat "$h")" ] && continue
  NODE=$n SLOT=$s POD_MEM=1536Mi flock -n /tmp/drover-signups-$t-$s.lock timeout 3h ./run-signups.sh 40 1 >> /tmp/drover-signups-cron.log 2>&1 &
  sleep 5
done
wait
