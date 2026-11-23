# nobuy.py <rows.tsv> <retry-keys-file>: mark RETRY_KEYS rows nobuy=1 so contact.py never buys a captcha solve on a
# retry of a row that failed for a non-captcha reason (business-2 11-23, Ben #business 09:39). Captcha-skipped rows
# come back by moving data/captcha-skipped.keys aside, not through RETRY_KEYS, so they can still buy.
import csv, sys
p, rk = sys.argv[1], sys.argv[2]
RT = {l.strip() for l in open(rk) if l.strip()}; RT |= {x.lower() for x in RT}
rd = csv.DictReader(open(p, encoding="utf-8", newline=""), delimiter="\t", quoting=csv.QUOTE_NONE); R = list(rd)
fn = rd.fieldnames + ([] if "nobuy" in rd.fieldnames else ["nobuy"]); n = 0
for r in R:
    k = r.get("key") or ""; parts = k.split("|")
    hit = {k, r.get("url") or ""} | ({parts[1], parts[1].lower()} if len(parts) > 1 else set())
    r["nobuy"] = "1" if hit & RT else (r.get("nobuy") or ""); n += r["nobuy"] == "1"
with open(p, "w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, fn, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE, quotechar=None); w.writeheader(); w.writerows(R)
print(f"nobuy: {n} of {len(R)} retry rows will not buy a solve")
