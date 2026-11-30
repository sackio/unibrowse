#!/usr/bin/env python3
"""Logs of an outreach Job, with its ROW lines read from the NAS ledger instead of the pods.

A preempted pod's logs are gone with it, so `kubectl logs` alone loses every row it finished.
Each pod tees its ROW lines to data/drover-ledger/<job>-<uid>-<index>.rows (k8s/outreach-job.yaml),
which survives the pod. This prints the pods' non-ROW lines plus the ledger's ROW lines; a Job
launched before the ledger existed has no ledger files, and then its log ROW lines are used.

  joblogs.py <job-name>      drop-in for: kubectl -n drover logs -l job-name=<job> --tail=-1
"""
import glob, os, shlex, subprocess, sys, time

# run-signups.sh exports its $K (a containerised kubectl on hosts without one, e.g. server1).
K = shlex.split(os.environ["K"]) if os.environ.get("K") else ["kubectl", "--kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml", "-n", "drover"]
LEDGER = "/mnt/nas/data/code/business/outreach/data/drover-ledger"


def main(job):
    uid = subprocess.run(K + ["get", "job", job, "-o", "jsonpath={.metadata.uid}"],
                         capture_output=True, text=True).stdout.strip()
    logs = subprocess.run(K + ["logs", "-l", f"job-name={job}", "--tail=-1", "--max-log-requests=40"],
                          capture_output=True, text=True).stdout.splitlines(True)
    files = sorted(glob.glob(f"{LEDGER}/{job}-{uid}-*.rows")) if uid else []
    sys.stdout.writelines(l for l in logs if not (files and l.startswith("ROW ")))
    for f in files:
        sys.stdout.writelines(l for l in open(f) if l.startswith("ROW "))
    cutoff = time.time() - 14 * 86400
    for f in glob.glob(f"{LEDGER}/*"):
        if os.path.getmtime(f) < cutoff:
            os.remove(f)


if __name__ == "__main__":
    main(sys.argv[1])
