#!/usr/bin/env python3
"""stdin outreach-job.yaml -> stdout, placed on cluster's qf-shard night slot instead of batch-cpu.

cluster via business 11-18 09:47: slot A on qf-shard, 16:30-03:30 ET, <=2cpu/<=4.5Gi per pod,
priorityClassName lab-batch, label lab-window=qfshard, toleration qf-shard=reserved:NoSchedule,
nodeAffinity lab-window In [open], hostname podAntiAffinity on that label (namespaceSelector {}).
Pods are killed at 03:30: the ledger + .started resume in outreach-job.yaml covers a killed chunk.
"""
import re, sys
y = sys.stdin.read()
y = y.replace("labels: {outreach-pod: drover}", "labels: {outreach-pod: drover, lab-window: qfshard}")
y = re.sub(r"priorityClassName: \S+", "priorityClassName: lab-batch", y)
y = re.sub(r"\n\s*nodeSelector: \{workload-tier: batch-cpu\}", "", y)
aff = """      tolerations:
        - {key: qf-shard, operator: Equal, value: reserved, effect: NoSchedule}
      affinity:
        nodeAffinity:
          requiredDuringSchedulingIgnoredDuringExecution:
            nodeSelectorTerms:
              - matchExpressions:
                  - {key: lab-window, operator: In, values: [open]}
        podAntiAffinity:
          requiredDuringSchedulingIgnoredDuringExecution:
            - labelSelector: {matchLabels: {lab-window: qfshard}}
              namespaceSelector: {}
              topologyKey: kubernetes.io/hostname
"""
y, n = re.subn(r"      affinity:\n(?:        .*\n|\s*#.*\n)*?(?=      topologySpreadConstraints:)", aff, y)
assert n == 1, "affinity block not found"
sys.stdout.write(y)
