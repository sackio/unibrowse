#!/usr/bin/env python3
"""Free backlink lookup (Ahrefs free checker) for scripts: no model in the loop.

    scripts/backlinks.py [--mode exact|prefix|domain|subdomains] URL [URL ...]  -> JSON on stdout

Runs on DROVER (office, house egress, a logged-out profile `ahrefs-test`).
History: on 2026-11-11 Ahrefs' Turnstile cleared in no automated lane, so this drove Ben's
MacBook Chrome through Pushbuild Connect. Retested 2026-11-24 (unibrowse, p27): drover's
stock Xvfb + ANGLE/llvmpipe Chrome got the full result with no challenge, so the Mac lane
(and its input lock) is no longer needed. The ?input= URL auto-runs the check; the result
modal's innerText is read straight from the DOM.
"""
import argparse, json, os, pathlib, re, subprocess, sys, tempfile, urllib.parse

DROVER = "/mnt/nas/data/code/drover/drover/flows/drover"
PROFILE = os.environ.get("BACKLINKS_PROFILE", "ahrefs-test")
SHOTS = pathlib.Path("/mnt/nas/data/.secrets/drover-profiles") / f"{PROFILE}-shots"
DONE_RE = "Backlink profile for|Something went wrong"
READ_JS = ("(()=>{const h=[...document.querySelectorAll('h1,h2,h3,div')].find(e=>/^Backlink profile for/"
           ".test(e.textContent.trim())&&e.children.length<3);let m=h;for(let i=0;m&&i<8&&!/Anchor and target URL/"
           ".test(m.innerText);i++)m=m.parentElement;return (m||document.body).innerText})()")


def lookup(u, mode, wait):
    q = urllib.parse.quote(re.sub(r"^https?://", "", u), safe="")
    tag = "bl-" + re.sub(r"[^a-z0-9]+", "-", u.lower())[:60]
    steps = [{"do": "nav", "url": f"https://ahrefs.com/backlink-checker/?input={q}&mode={mode}"},
             {"do": "waitfor", "sel": "h1,h2,h3,div,p", "text": DONE_RE, "seconds": wait},
             {"do": "wait", "seconds": 2},
             {"do": "eval", "js": READ_JS, "as": tag, "write": f"/out/{tag}.txt"}]
    f = SHOTS / f"{tag}.txt"
    f.unlink(missing_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as t:
        json.dump(steps, t)
    try:
        p = subprocess.run([DROVER, "run", PROFILE, "--seat", os.environ.get("DROVER_SEAT", "unibrowse"),
                            "--steps", t.name, "--timeout", str(wait + 90)], capture_output=True, text=True)
    finally:
        os.unlink(t.name)
    if not f.exists():
        return {"error": "drover read nothing (exit %d): %s" % (p.returncode, (p.stdout + p.stderr)[-300:])}
    text = f.read_text(); f.unlink()
    return parse(text)


def norm(u):
    return re.sub(r"^(https?://)?(www\.)?", "", u.strip()).rstrip("/").lower()


def same(target, u):
    a, b = norm(target), norm(u)
    return a == b or a.startswith(b) or b.startswith(a)


def parse(text):
    t = [l.strip() for l in text.splitlines() if l.strip()]
    out = {"raw_lines": None}
    if "Something went wrong" in t:
        out["error"] = "ahrefs: Something went wrong (Ahrefs-side refusal, likely free-tier throttle; retry later)"
        del out["raw_lines"]
        return out
    try:
        i = next(k for k, l in enumerate(t) if l.startswith("Backlink profile for"))
    except StopIteration:
        out["error"] = "no results block (Turnstile or rate limit?)"
        out["raw_lines"] = t[:60]
        return out
    blk = t[i:]
    def after(label):
        try:
            v = blk[blk.index(label) + 1]
            return int(v.replace(",", "")) if re.fullmatch(r"[\d,]+", v) else v
        except (ValueError, IndexError):
            return None
    out.update(target=blk[0][len("Backlink profile for "):], domain_rating=after("Domain Rating"),
               backlinks=after("Backlinks"), linking_websites=after("Linking websites"))
    rows, k = [], blk.index("Anchor and target URL") + 1 if "Anchor and target URL" in blk else len(blk)
    while k < len(blk) and blk[k] not in ("Firehose",) and not blk[k].startswith("See all"):
        if re.fullmatch(r"\d{1,3}", blk[k]) and k + 2 < len(blk) and blk[k + 2].startswith("http"):
            row = {"dr": int(blk[k]), "title": blk[k + 1], "referring_url": blk[k + 2]}
            j, anchor = k + 3, []
            while j < len(blk) and not blk[j].startswith("http"):
                anchor.append(blk[j]); j += 1
            row["anchor"] = " ".join(anchor)
            row["target_url"] = blk[j] if j < len(blk) else None
            rows.append(row); k = j + 1
        else:
            k += 1
    out["top_backlinks"] = rows
    del out["raw_lines"]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="exact", choices=["exact", "prefix", "domain", "subdomains"])
    ap.add_argument("--wait", type=int, default=60, help="max seconds to wait for the result modal")
    ap.add_argument("urls", nargs="+")
    a = ap.parse_args()
    results = []
    for u in a.urls:
        r = lookup(u, a.mode, a.wait)
        if r.get("target") and not same(r["target"], u):
            r = {"error": "stale page: result target %r does not match input" % r["target"]}
        r["input"], r["mode"] = u, a.mode
        results.append(r)
    json.dump(results, sys.stdout, indent=1)
    print()


if __name__ == "__main__":
    main()
