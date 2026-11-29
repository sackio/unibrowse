#!/bin/bash
# server7 dropped 11-28 (s2 OOMKilled 03:01 + 05:16 at 1536Mi, node ~97% mem requests) + worker16 x7 signup slots, one cron fork (business 11-23 11:02). Lives in a script because
# POD_MEM 1536Mi->2Gi 11-29 (thread-business-2): s0 OOMKilled 01:11 + 02:34 at 1536Mi, job FailedIndexes.
# cron turns every unescaped % into a newline: the inline ${p%%:*} loop never ran (11-23 11:02-20:40).
cd /mnt/nas/data/code/drover/drover/outreach || exit 1
# 11-27 cluster: worker16 is quantum-library's qlib-build reserve, no drover grant; slots moved to untainted batch-cpu (no NODE = template nodeSelector).
for p in any::0 any::1 any::2 any::3 any::4 any::5 any::6; do
  t=${p%%:*}; r=${p#*:}; n=${r%%:*}; s=${r#*:}
  # hold-<node> holds an epoch: no NEW pods on that node until then (running pods finish). quantum-library 11-25 14:01.
  h=/tmp/drover-signups-hold-${n:-any}; [ -s "$h" ] && [ "$(date +%s)" -lt "$(cat "$h")" ] && continue
  NODE=$n SLOT=$s POD_MEM=2Gi flock -n /tmp/drover-signups-$t-$s.lock timeout 3h ./run-signups.sh 40 1 >> /tmp/drover-signups-cron.log 2>&1 &
  sleep 5
done
wait
