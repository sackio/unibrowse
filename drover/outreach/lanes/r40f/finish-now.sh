#!/bin/bash
cd /mnt/nas/data/code/drover/drover/outreach/lanes/r40f
/mnt/nas/data/code/drover/drover/outreach/lanes/finish.sh /mnt/nas/data/code/drover/drover/outreach/lanes/r40f drover-r40 python3 /mnt/nas/data/code/drover/drover/outreach/lanes/r40f/post.py /mnt/nas/data/code/drover/drover/outreach/lanes/r40f/rows.all /mnt/nas/data/code/business/outreach/data/browser-log.tsv /mnt/nas/data/code/drover/drover/outreach/lanes/r40f/written
rm -f written; kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover delete job drover-r40 >/dev/null; kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover delete secret drover-proxy-r40 >/dev/null
vpn-proxy release $(grep -oE 'lease [0-9a-f]{8}' err | grep -oE '[0-9a-f]{8}$' | tail -1) >/dev/null 2>&1
echo r40-finished
