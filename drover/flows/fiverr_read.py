#!/usr/bin/env python3
"""Logged-out reads of Fiverr search and gig pages, with no LLM per page.

    fiverr_read.py URLS.txt --out DIR [--seat S] [--profile fiverr-read]
                   [--egress house|us-vpn] [--batch 10]

URLS.txt has one URL per line (search /search/gigs?query=... or a gig
/<user>/<slug>). For each page, DIR/<key>.json is the page's own
`#perseus-initial-props` JSON: listings for a search, and packages,
description, faq, seller and reviews for a gig. DIR/index.tsv holds one
line per URL: url, status (ok | px | noprops | missing), file.
Re-running skips URLs already `ok`, so an interrupted run resumes.

PerimeterX ("It needs a human touch", a press-and-hold button) comes and goes
with the IP's reputation: it walled every page on 2026-11-23 and none on
11-24 07:30 EST. A walled page gets one retry that holds the button with real
XTEST input (drover `clickxy` + `hold`). That is Ben's standing instruction for
captchas the fleet can see (#unibrowse 2026-10-23). If the retry fails too, the
page is recorded as `px` and the run carries on.
"""
import argparse, hashlib, json, os, pathlib, random, re, subprocess, sys, urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
DROVER = HERE / "drover"
PROFILES = pathlib.Path("/mnt/nas/data/.secrets/drover-profiles")

READ_JS = ("(()=>{if(document.querySelector('#px-captcha'))return 'PX';"
           "const p=document.querySelector('#perseus-initial-props');"
           "return p?p.textContent:'NOPROPS'})()")


def key(url):
    u = urllib.parse.urlsplit(url)
    if u.path.startswith("/search/"):
        q = urllib.parse.parse_qs(u.query).get("query", [""])[0]
        base = "search-" + re.sub(r"[^a-z0-9]+", "-", q.lower()).strip("-")
    else:
        base = "gig-" + re.sub(r"[^a-z0-9]+", "-", u.path.lower()).strip("-")
    return base[:90] + "-" + hashlib.sha1(url.encode()).hexdigest()[:6]


def run(profile, seat, egress, steps):
    d = pathlib.Path(os.environ.get("TMPDIR_FR", "/tmp")) / f"fr-steps-{os.getpid()}.json"
    d.write_text(json.dumps(steps))
    try:
        p = subprocess.run([str(DROVER), "run", profile, "--seat", seat, "--steps", str(d),
                            "--egress", egress, "--timeout", str(60 + 30 * len(steps))],
                           capture_output=True, text=True)
    finally:
        d.unlink(missing_ok=True)
    return p.returncode, (p.stdout + p.stderr)[-1500:]


def page_steps(url, tag, hold=False):
    st = [{"do": "nav", "url": url}, {"do": "wait", "seconds": round(random.uniform(4, 7), 1)}]
    if hold:
        st += [{"do": "clickxy", "sel": "#px-captcha", "hold": round(random.uniform(9, 12), 1)},
               {"do": "wait", "seconds": 8}]
    st += [{"do": "eval", "js": READ_JS, "as": tag, "write": f"/out/{tag}.txt"},
           {"do": "wait", "seconds": round(random.uniform(3, 6), 1)}]
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("urls"); ap.add_argument("--out", required=True)
    ap.add_argument("--seat", default="unibrowse"); ap.add_argument("--profile", default="fiverr-read")
    ap.add_argument("--egress", default="house", choices=["house", "us-vpn"])
    ap.add_argument("--batch", type=int, default=10)
    a = ap.parse_args()

    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    shots = PROFILES / f"{a.profile}-shots"
    idx = out / "index.tsv"
    status = {}
    if idx.exists():
        for line in idx.read_text().splitlines():
            u, s, f = (line.split("\t") + ["", ""])[:3]
            status[u] = (s, f)
    urls = [l.strip() for l in open(a.urls) if l.strip() and not l.startswith("#")]
    todo = [u for u in dict.fromkeys(urls) if status.get(u, ("",))[0] != "ok"]
    print(f"{len(urls)} url(s), {len(todo)} to read", file=sys.stderr)

    def collect(batch):
        walled = []
        for u in batch:
            tag = "fr-" + key(u)
            f = shots / f"{tag}.txt"
            v = f.read_text() if f.exists() else None
            f.unlink(missing_ok=True)
            if v is None:
                status[u] = ("missing", "")
            elif v == "PX":
                status[u] = ("px", ""); walled.append(u)
            elif v == "NOPROPS":
                status[u] = ("noprops", "")
            else:
                name = key(u) + ".json"
                (out / name).write_text(v)
                status[u] = ("ok", name)
        idx.write_text("".join(f"{u}\t{s}\t{f}\n" for u, (s, f) in status.items()))
        return walled

    for i in range(0, len(todo), a.batch):
        batch = todo[i:i + a.batch]
        steps = [s for u in batch for s in page_steps(u, "fr-" + key(u))]
        rc, tail = run(a.profile, a.seat, a.egress, steps)
        walled = collect(batch)
        if rc:
            print(f"batch {i // a.batch}: drover exit {rc}\n{tail}", file=sys.stderr)
        for u in walled:                                   # one held retry per walled page
            run(a.profile, a.seat, a.egress, page_steps(u, "fr-" + key(u), hold=True))
            collect([u])
        n = {}
        for s, _ in status.values():
            n[s] = n.get(s, 0) + 1
        print(f"batch {i // a.batch}: {n}", file=sys.stderr, flush=True)
    bad = [u for u in urls if status.get(u, ("",))[0] != "ok"]
    print(json.dumps({"ok": len(urls) - len(bad), "not_ok": len(bad), "index": str(idx)}))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
