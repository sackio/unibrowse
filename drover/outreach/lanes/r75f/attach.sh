#!/bin/bash
# r75 Pushbuild contact-form pitch (Ben #business-outreach 13:15 a93 + 13:20 a94): VPN, solver on, <=200/day (business-2 11-04 10:50, Ben 10:46) (Ben 10-30 12:01), dedupe on org.
set -u; D=$(cd "$(dirname "$0")" && pwd); umask 077
exec 9>"$D/.lock"; flock -n 9 || { echo "lane busy: a run is already in progress"; exit 0; }  # day and off-hours runs must not overlap (duplicate sends)
O=/mnt/nas/data/code/business/outreach/data; LOG=$O/browser-log.tsv
K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"  # barn again, priorityClass drover-batch (cluster 11-08 10:31, step 1: 4 pods); office docker runner kept as run.sh.office
LID=$(grep -oE "lease [0-9a-f]{8}" "$D/err" | grep -oE "[0-9a-f]{8}$" | tail -1); EXIT=unknown  # attach: runner died after apply (11-09 09:42)
cap() { $K logs -l job-name=drover-r75 --tail=-1 --max-log-requests=10 2>/dev/null | grep '^ROW ' | cut -c5- >> "$D/rows.all"; }
: > "$D/rows.all"; rm -f "$D/written"
# done rows are written every poll (business-3 10-30 13:27), so a killed shard loses nothing already submitted
post() { cap; python3 "$D/post.py" "$D/rows.all" "$LOG" "$D/written"; }
until $K get job drover-r75 -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do post; sleep 30; done
post; rm -f "$D/written"
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/exitledger.py "$D/rows.all" r75 "$EXIT"
$K logs -l job-name=drover-r75 --tail=40 --prefix --max-log-requests=10 > "$D/pods.log" 2>&1  # why a shard failed (11-09: six jobs died together at 08:50, cause unread)
$K delete job drover-r75 >/dev/null; $K delete secret drover-proxy-r75 >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1
