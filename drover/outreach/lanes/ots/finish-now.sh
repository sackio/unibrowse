#!/bin/bash
cd /mnt/nas/data/code/drover/drover/outreach/lanes/ots
/mnt/nas/data/code/drover/drover/outreach/lanes/finish.sh /mnt/nas/data/code/drover/drover/outreach/lanes/ots drover-ots python3 /mnt/nas/data/code/drover/drover/outreach/lanes/ots/post.py /mnt/nas/data/code/drover/drover/outreach/lanes/ots/rows.all /mnt/nas/data/code/business/outreach/data/browser-log.tsv /mnt/nas/data/code/business/outreach/data/ots-forms-done.tsv /mnt/nas/data/code/drover/drover/outreach/lanes/ots/written
rm -f written; sort -u rows.all > rows.jsonl
python3 final.py rows.jsonl /mnt/nas/data/code/business/outreach/data/browser-log.tsv /mnt/nas/data/code/business/outreach/data/ots-forms-done.tsv /mnt/nas/data/code/business/outreach
kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover delete job drover-ots >/dev/null; kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover delete secret drover-proxy-ots >/dev/null
vpn-proxy release $(grep -oE 'lease [0-9a-f]{8}' err | grep -oE '[0-9a-f]{8}$' | tail -1) >/dev/null 2>&1
echo ots-finished
