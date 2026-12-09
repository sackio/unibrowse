#!/bin/bash
# server7 dropped 11-28 (s2 OOMKilled 03:01 + 05:16 at 1536Mi, node ~97% mem requests) + worker16 x7 signup slots, one cron fork (business 11-23 11:02). Lives in a script because
# POD_MEM 1536Mi->2Gi 11-29 (thread-business-2): s0 OOMKilled 01:11 + 02:34 at 1536Mi, job FailedIndexes.
# cron turns every unescaped % into a newline: the inline ${p%%:*} loop never ran (11-23 11:02-20:40).
cd /mnt/nas/data/code/drover/drover/outreach || exit 1
# 11-27 cluster: worker16 is quantum-library's qlib-build reserve, no drover grant; slots moved to untainted batch-cpu (no NODE = template nodeSelector).
# 11-30 09:00 quantum-library (msg 92b45ad9): worker16 grant back, 2 pods x 1536Mi (3Gi; quantum-library 09:01: <=4Gi so a 12Gi battery fits; held to 15:30Z for engine-7 via hold-worker16 on server1). SLOT 7-10 so job names never collide with any::0-6.
for p in any::0 any::1 any::2 any::3 any::4 any::5 any::6 w16:worker16:7 w16:worker16:8; do
  t=${p%%:*}; r=${p#*:}; n=${r%%:*}; s=${r#*:}
  # hold-<node> holds an epoch: no NEW pods on that node until then (running pods finish). quantum-library 11-25 14:01.
  h=/tmp/drover-signups-hold-${n:-any}; [ -s "$h" ] && [ "$(date +%s)" -lt "$(cat "$h")" ] && continue
  # business-2 12-02: skip a pinned node that is cordoned or carries a taint we don't tolerate (worker16 p20-leg 12-01: w16-s8 sat Pending 34m)
  if [ -n "$n" ]; then tt=$(kubectl get node "$n" -o jsonpath='{.spec.unschedulable}{range .spec.taints[*]} {.key}{end}' 2>/dev/null) || continue
    case " $tt " in *true*) continue;; esac; for k in $tt; do [ "$k" = qlib-build ] || continue 2; done; fi
  mem=2Gi  # request 2Gi / limit 3Gi all shards 12-01 (unibrowse: heavy pages spike past 2Gi; s2 + w16-s8 OOM 11-30 22:20)
  # business 12-08 23:26: one UNPAID retry pass over the toy+pb captcha-held keys on slots any::3-6 while fresh rows are scarce (no solver secret, no Slipway); a row that fails again stays held.
  cr=/mnt/nas/data/code/business/outreach/data/drover-signups-capretry.keys; CR=; SP=1; case $p in any::[3-6]) [ -s "$cr" ];; *) false;; esac && { CR=$cr; SP=; }
  CAPRETRY=$CR SIGNUP_PAID=$SP NODE=$n SLOT=$s POD_MEM=$mem POD_MEM_LIMIT=3Gi flock -n /tmp/drover-signups-$t-$s.lock timeout 3h ./run-signups.sh 40 1 >> /tmp/drover-signups-cron.log 2>&1 &
  sleep 5
done
wait
