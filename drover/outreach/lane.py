#!/usr/bin/env python3
"""The outreach contact-form lane on Drover.

In a pod (k8s/outreach-job.yaml), `run` takes this pod's shard of the rows and
gives each row a fresh browser:

  lane.py run --rows /lane/rows.tsv --config /lane/contact-config.json [--dry]

On the host, `pick` writes the rows still to do and `harvest` folds the pods'
verdicts into the lane's ONE results file:

  lane.py pick --queue Q.tsv --results R.tsv [--limit N] > rows.tsv
  lane.py harvest --results R.tsv < pod-logs

⛔ These are real town contact forms: a duplicate is a second message to a
stranger. So a key already in the results file is never picked, shards are
disjoint, a pod is never retried (a retry would re-send its rows), and harvest
appends only keys the file does not hold yet. The results file has one writer:
harvest, on the host.
"""
import argparse, csv, datetime, json, os, re, subprocess, sys, time, urllib.parse, zoneinfo

COLS = ["url", "address", "first", "last", "key", "town"]


def read_tsv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def done_keys(results):
    try:
        return {r["key"] for r in read_tsv(results)}
    except FileNotFoundError:
        return set()


def retryable(results):
    """Drover rows that stopped before the submit press, run once only: a
    `blocked` note without the `kind|button|outcome` a press writes, or an
    `error` (pre-press by construction, see run()). v1 rows (notes not
    starting "drover ") are never retried: some bought a token whose callback
    may have sent. Ben, ask unibrowse/a4o, 2026-10-25."""
    try:
        rows = read_tsv(results)
    except FileNotFoundError:
        return set()
    seen = {}
    for r in rows:
        seen.setdefault(r["key"], []).append(r)
    return {k for k, rs in seen.items() if len(rs) == 1 and rs[0]["note"].startswith("drover ")
            and (rs[0]["status"] == "error" or (rs[0]["status"] == "blocked" and "|" not in rs[0]["note"]
                                                  and "x:Runtime.evaluate gave no answer" not in rs[0]["note"]))}


def pick(a):
    done = done_keys(a.results)
    rows = [r for r in read_tsv(a.queue) if r["key"] not in done]
    if a.retry:
        again = retryable(a.results)
        rows = [r for r in read_tsv(a.queue) if r["key"] in again]
    if a.keys:
        want = set(open(a.keys[1:]).read().split() if a.keys.startswith("@") else a.keys.split(","))
        rows = [r for r in read_tsv(a.queue) if r["key"] in want]   # explicit keys: the caller's call
    seen = set()  # the queue carries exact-duplicate rows; run() sends every row it
    rows = [r for r in rows if not (r["key"] in seen or seen.add(r["key"]))]  # is handed, so one key twice = two sends. Dedupe by key, keep order.
    if a.limit and not a.keys and not a.no_mix_cap:
        rows = mix_cap(rows, a.limit)
    rows = rows[: a.limit] if a.limit else rows
    w = csv.DictWriter(sys.stdout, COLS, delimiter="\t", extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    print(f"picked {len(rows)} row(s)", file=sys.stderr)


# Batch mix caps (business 2026-11-04 09:01): Squarespace (49% blocked since 11-03)
# and Duda are each held to 10% of a batch, and pb rows to under 50%, so a tier
# refill cannot tilt a batch onto the platforms that block. Platform and brand come
# from data/drover-formcheck.tsv by domain; a domain it lacks is uncapped.
# --no-mix-cap lifts it.
FORMCHECK = "/mnt/nas/data/code/business/outreach/data/drover-formcheck.tsv"
CAPS = {"squarespace": 0.10, "duda": 0.10}
PB_CAP = 1.01  # pb cap lifted 2026-11-04: it held only until the 2Captcha top-up (09:04), and Ben 10:46 wants pb at full speed


def mix_cap(rows, limit):
    try:
        fc = {r["domain"].lower(): r for r in read_tsv(FORMCHECK)}
    except OSError:
        return rows
    dom = lambda u: re.sub(r"^www\.", "", urllib.parse.urlsplit(u).netloc.lower())
    n, pb, out = {}, 0, []
    for r in rows:
        f = fc.get(dom(r.get("url") or ""), {})
        plat = (f.get("platform") or "").lower()
        is_pb = (r.get("key") or "").startswith("pb|") or f.get("brand") == "pb"
        if plat in CAPS and n.get(plat, 0) + 1 > CAPS[plat] * limit:
            continue
        if is_pb and pb + 1 >= PB_CAP * limit:
            continue
        n[plat] = n.get(plat, 0) + 1; pb += is_pb; out.append(r)
        if len(out) >= limit:
            break
    return out


WINDOWS = ((datetime.time(8, 30), datetime.time(11, 30)), (datetime.time(13, 0), datetime.time(15, 30)))


def window_open(tz):
    """Send window in the recipient's zone, Mon-Fri 08:30-11:30 and 13:00-15:30 (Ben, #business 2026-10-31 18:11;
    same windows as business/outreach/bin/sendwin.py, which stamps the row's `tz` on the host)."""
    t = datetime.datetime.now(zoneinfo.ZoneInfo(tz))
    return t.weekday() < 5 and any(lo <= t.time() < hi for lo, hi in WINDOWS)


def run(a):
    rows = read_tsv(a.rows)
    i, n = int(os.environ.get("JOB_COMPLETION_INDEX", "0")), int(os.environ.get("DROVER_SHARDS", "1"))
    pruned_f = os.environ.get("DROVER_PRUNED", "/ledger/pruned-keys.txt")
    for r in rows[i::n]:
        # A row its lane's queue dropped AFTER this batch was cut is not sent: run.sh writes
        # those keys to the shared ledger every poll (keys carry the lane prefix, so one file
        # serves every lane). Read per row, so a prune lands within one row. (thread-business-2
        # 2026-11-23: pruned orgs were still worked from the snapshot.) No ROW => stays undone.
        try:
            with open(pruned_f) as pf:
                if r["key"] in {l.strip() for l in pf}:
                    print(f"PRUNED {r['key']}", file=sys.stderr, flush=True)
                    continue
        except OSError:
            pass
        # A row with a `tz` column is sent only inside its window; a closed one prints no ROW, so it stays
        # undone for a later run. Rows without `tz` are not gated (lanes that predate it).
        if r.get("tz") and not window_open(r["tz"]):
            print(f"WINDOW closed {r['tz']} {r['key']}", file=sys.stderr, flush=True)
            continue
        cmd =["python3", a.worker, "contact", "--row", json.dumps(r), "--config", a.config]
        if a.dry:
            cmd.append("--dry")
        t0 = time.time()
        # ⛔ A row that dies after the worker printed PRESSED may have reached
        # the town, so it is `unsure`, which nothing re-runs; before that it is
        # `error`, which the lane may sweep.
        def died(err, why):
            pressed = "PRESSED" in (err or "")
            return {"status": "unsure" if pressed else "error",
                    "note": ("submit pressed, then " if pressed else "") + why[:200]}
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=a.row_wall)
            try:
                out = json.loads(p.stdout.strip().splitlines()[-1])
            except (ValueError, IndexError):
                out = died(p.stderr, (p.stderr.strip().splitlines() or ["no output"])[-1])
        except subprocess.TimeoutExpired as e:
            err = e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or "")
            out = died(err, f"row wall {a.row_wall}s")
        if out.get("status") == "egress":   # proxy/VPN exit dead: no ROW (row stays undone), stop the shard
            print(f"EGRESS-DEAD {r['key']}: {out.get('note', '')}", file=sys.stderr, flush=True)
            sys.exit(4)
        out.update(key=r["key"], address=r["address"], seconds=out.get("seconds", round(time.time() - t0, 1)))
        print("ROW " + json.dumps(out), flush=True)


def harvest(a):
    done = done_keys(a.results) - retryable(a.results)
    if a.keys:                                         # a re-run the operator asked for by key (Ben, ask unibrowse/a4s)
        done -= set(open(a.keys[1:]).read().split() if a.keys.startswith("@") else a.keys.split(","))
    new = []
    for line in sys.stdin:
        line = line.split("ROW ", 1)[-1] if "ROW " in line else ""
        if not line.strip():
            continue
        r = json.loads(line)
        if r["key"] in done or r["status"] == "dry":
            continue
        done.add(r["key"])
        note = f"drover {r.get('exitIp') or '?'} {r.get('seconds')}s: {r.get('note', '')}".replace("\t", " ").replace("\n", " ")
        new.append("\t".join([r["key"], r.get("address", ""), r["status"], note]))
    if new:
        with open(a.results, "a") as f:
            f.write("\n".join(new) + "\n")
    print(f"appended {len(new)} row(s) to {a.results}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("pick"); p.add_argument("--queue", required=True); p.add_argument("--results", required=True)
    p.add_argument("--limit", type=int); p.add_argument("--keys", help="comma-separated keys, ignoring results (dry timing runs)")
    p.add_argument("--retry", action="store_true", help="the once-only retry set (see retryable)")
    p.add_argument("--no-mix-cap", action="store_true", help="lift the Squarespace/Duda/pb batch caps (mix_cap)")
    p = sp.add_parser("run"); p.add_argument("--rows", required=True); p.add_argument("--config", required=True)
    p.add_argument("--dry", action="store_true"); p.add_argument("--row-wall", type=int, default=420)
    p.add_argument("--worker", default="/opt/drover/worker/drover_worker.py")
    p = sp.add_parser("harvest"); p.add_argument("--results", required=True)
    p.add_argument("--keys", help="keys (comma-separated or @file) the results file may take once more")
    a = ap.parse_args()
    {"pick": pick, "run": run, "harvest": harvest}[a.cmd](a)


if __name__ == "__main__":
    main()
