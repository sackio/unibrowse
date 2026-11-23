# exitledger.py rows.all lane exit_ip: one line per lane run to data/drover-exit-ledger.tsv (per-exit block rate, business 11-08 10:32)
import json, sys, time, collections
rows, lane, ip = sys.argv[1:4]; c = collections.Counter()
for l in dict.fromkeys(open(rows)):  # cap() re-appends every poll; count each row once
    try: r = json.loads(l)
    except Exception: continue
    n, st = r.get("note", ""), r.get("status", "?")
    c["blocked" if st != "submitted" and ("captcha" in n or "challenge" in n or "403" in n or "blocked" in st) else st] += 1
if sum(c.values()):
    with open("/mnt/nas/data/code/business/outreach/data/drover-exit-ledger.tsv", "a") as f:
        f.write("\t".join([time.strftime("%Y-%m-%d %H:%M"), lane, ip, str(sum(c.values())), str(c["submitted"]), str(c["blocked"]), str(c["noform"]), json.dumps(dict(c))]) + "\n")
