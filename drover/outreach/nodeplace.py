#!/usr/bin/env python3
"""stdin outreach-job.yaml -> stdout, pinned to one qf-shard node by hostname (NODE env).

cluster 11-20 10:31 (quantum-engine OK 10:30, via business-2): worker27 takes drover-signups at any
hour, max 7 pods, nodeSelector hostname, toleration qf-shard=reserved:NoSchedule, 1 CPU / 1.5Gi
request == limit. A shard-node failure may evict these pods: the ledger + .started resume in
outreach-job.yaml records the in-flight row as may-have-sent and the rest are picked again.
"""
import os, re, sys
node = os.environ["NODE"]
y = sys.stdin.read()
y, n = re.subn(r"nodeSelector: \{workload-tier: batch-cpu\}",
               "nodeSelector: {kubernetes.io/hostname: %s}\n      tolerations:\n"
               "        - {key: qf-shard, operator: Equal, value: reserved, effect: NoSchedule}" % node, y)
assert n == 1, "nodeSelector not found"
sys.stdout.write(y)
