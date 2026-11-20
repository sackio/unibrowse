#!/bin/bash
# Daytime signups cron: start slots $@ (default 0-9), 20s apart, and stop adding as soon as any
# signups pod is UNSCHEDULABLE (PodScheduled=False). A fresh pod is Pending for its first seconds
# while it schedules and pulls, so checking phase=Pending stopped every tick after slot 0.
K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"
cd "$(dirname "$0")"
for s in ${@:-0 1 2 3 4 5 6 7 8 9}; do
  $K get pods -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.status.conditions[?(@.type=="PodScheduled")].status}{"\n"}{end}' 2>/dev/null \
    | grep -q '^drover-signups-.* False$' && { echo "slots: stop at $s, a signups pod is unschedulable"; break; }
  SLOT=$s POD_MEM=1280Mi flock -n /tmp/drover-signups-cron-$s.lock timeout 3h ./run-signups.sh 40 1 &
  sleep 20
done
wait
