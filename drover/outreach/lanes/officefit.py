# officefit.py <rows.tsv>: office docker runs one shard, has no deadline and no per-row tz gate. Order rows by when their own
# zone's form window closes and keep only those that finish before it at 135 s/row (measured 11-22: 102 rows in 224 min). Exit 3 = none.
import csv, sys, datetime
p = sys.argv[1]
exec(open(__file__.replace("officefit.py", "tzcol.py")).read().split("p = sys.argv[1]")[0])
def left(r):
    t = datetime.datetime.now(datetime.timezone.utc).astimezone(sw.zone_of(r["url"], country=(r.get("country") or "")) or sw.ET)
    return max([(t.replace(hour=b.hour, minute=b.minute, second=0, microsecond=0) - t).total_seconds()
                for a, b in (FORM_WD if t.weekday() < 5 else FORM_WE) if a <= t.time() < b] or [0])
rd = csv.DictReader(open(p, encoding="utf-8", newline=""), delimiter="\t", quoting=csv.QUOTE_NONE)
R = [(left(r), r) for r in rd]; keep = []
for s, r in sorted(R, key=lambda x: x[0]):
    if (len(keep) + 1) * 135 <= s: keep.append(r)
with open(p, "w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, rd.fieldnames, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE, quotechar=None); w.writeheader(); w.writerows(keep)
print(f"officefit: {len(keep)} of {len(R)} rows fit their window"); sys.exit(0 if keep else 3)
