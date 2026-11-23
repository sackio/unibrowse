#!/bin/bash
# finish.sh <lane-dir> <job> <post-cmd...>: takes over polling for a job whose run.sh wrapper was stopped
# (run.sh was edited mid-run; bash reads scripts lazily, so the original wrapper could not be trusted to finish)
set -u; D=$1; J=$2; shift 2
K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"
cap() { $K logs -l job-name=$J --tail=-1 --max-log-requests=10 2>/dev/null | grep '^ROW ' | cut -c5- >> "$D/rows.all"; }
post() { cap; "$@"; }
until $K get job $J -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do post "$@"; sleep 30; done
post "$@"
