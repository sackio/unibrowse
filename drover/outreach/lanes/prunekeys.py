#!/usr/bin/env python3
"""Tell running shards which batch rows their queue has since dropped.

    prunekeys.py <rows.tsv> <queue.tsv> [ledger]

A lane cuts its batch (rows.tsv) from the queue once, at job start. An org pruned from
the queue afterwards was still worked from that snapshot (thread-business-2 2026-11-23:
pedicurechairplus, gedwage, messiah48111). run.sh calls this every poll; it appends the
key of every batch row whose org is no longer in the queue's `org` column to the shared
ledger file, which lane.py re-reads before each row. Keys carry the lane prefix
(`inkf|org|url`), so one file serves every lane. Idempotent; prints the count added.
"""
import csv, sys

rows, queue = sys.argv[1], sys.argv[2]
ledger = sys.argv[3] if len(sys.argv) > 3 else \
    "/mnt/nas/data/code/business/outreach/data/drover-ledger/pruned-keys.txt"
try:
    live = {r["org"] for r in csv.DictReader(open(queue), delimiter="\t")}
except (OSError, KeyError):
    sys.exit(0)                      # unreadable or org-less queue: prune nothing rather than everything
if not live:
    sys.exit(0)                      # an empty read (mid-rewrite) must not prune the whole batch
try:
    have = {l.strip() for l in open(ledger)}
except OSError:
    have = set()
new = []
for r in csv.DictReader(open(rows), delimiter="\t"):
    k = r.get("key") or ""
    parts = k.split("|")
    if len(parts) >= 3 and parts[1] not in live and k not in have:
        new.append(k)
if new:
    with open(ledger, "a") as f:
        f.write("\n".join(new) + "\n")
print(len(new))
