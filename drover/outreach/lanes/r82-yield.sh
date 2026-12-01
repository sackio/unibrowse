#!/bin/bash
# business-2 11-20 10:28 (Ben: Trip at Hand last): suspend Job drover-r82 while any other drover pod
# is unschedulable; resume it after 20 min with none. In-flight rows become may-have-sent (ledger).
K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"
M=/tmp/r82-yield.since; LOG=/tmp/r82-yield.log
# PARKED 12-01 (Ben #journeyfolio 09:10, Trip at Hand parked indefinitely; business-2): never resume or touch drover-r82.
exit 0
$K get job drover-r82 >/dev/null 2>&1 || exit 0
P=$($K get pods -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.status.conditions[?(@.type=="PodScheduled")].status}{"\n"}{end}' 2>/dev/null | grep ' False$' | grep -v '^drover-r82-' | cut -d' ' -f1)
SUS=$($K get job drover-r82 -o jsonpath='{.spec.suspend}')
if [ -n "$P" ]; then
  date +%s > $M
  [ "$SUS" = true ] || { $K patch job drover-r82 --type=merge -p '{"spec":{"suspend":true}}' >/dev/null && echo "$(date '+%F %T') suspend r82 for: $(echo $P)" >> $LOG; }
elif [ "$SUS" = true ] && [ -f $M ] && [ $(( $(date +%s) - $(cat $M) )) -ge 1200 ]; then
  $K patch job drover-r82 --type=merge -p '{"spec":{"suspend":false}}' >/dev/null && echo "$(date '+%F %T') resume r82" >> $LOG; rm -f $M
fi
