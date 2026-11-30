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
# server7 is not a qf-shard node: the toleration there is refused by lab-qfshard-guard (11-20 17:52).
# quantum-library 11-20 21:02: worker16 (taint qlib-build) takes up to 7 until it DMs for the node back.
taint = {"server7": None, "worker16": "qlib-build"}.get(node, "qf-shard")  # worker16 grant back 11-30 09:00, max 4 pods x 1536Mi (quantum-library msg 92b45ad9)
tol = "" if taint is None else ("\n      tolerations:\n"
       "        - {key: %s, operator: Equal, value: reserved, effect: NoSchedule}" % taint)
y, n = re.subn(r"nodeSelector: \{workload-tier: batch-cpu\}",
               "nodeSelector: {kubernetes.io/hostname: %s}%s" % (node, tol), y)
assert n == 1, "nodeSelector not found"
# cluster 11-20 17:44 (via business): server7 takes 3 pods when pinned here; lift the yaml's NotIn [server7].
if node == "server7":
    y, m = re.subn(r"operator: NotIn, values: \[server7\]", "operator: NotIn, values: [none]", y)
    assert m == 1, "server7 exclusion not found"
sys.stdout.write(y)
