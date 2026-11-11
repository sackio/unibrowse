#!/usr/bin/env python3
"""Free backlink lookup (Ahrefs free checker) for scripts: no model in the loop.

    scripts/backlinks.py [--mode exact|prefix|domain|subdomains] URL [URL ...]  -> JSON on stdout

WHY THIS ROUTE (measured 2026-11-11, unibrowse seat): Ahrefs' free checker sits behind
Cloudflare Turnstile, which never cleared in ANY automated lane: container sidecars, drover,
a clean non-CDP Chrome on server3, Slipway, and office desktop Chrome with the unibrowse
debugger attached. It passes at once in Ben's MacBook Chrome driven by Pushbuild Connect
(real OS input, nothing attached). The ?input= URL auto-runs the check, and the page text is
read with cmd+a / cmd+c + pbpaste over ssh, which is exact (OCR was not).
Ben approved this lane for scout's backlink work, #unibrowse 2026-11-11 09:59.

Shares the Mac's input with alpaca etc: holds /tmp/mac-input.lock on the Mac while driving.
Needs /mnt/nas/data/.secrets/pushbuild-connect-agent.env (MCP, TOKEN).
"""
import argparse, json, os, re, subprocess, sys, time, urllib.parse, urllib.request

ENV = "/mnt/nas/data/.secrets/pushbuild-connect-agent.env"
ORG = "gOxJ7psahYWaGpN1"
MAC = "YZAnaBVzFrCq-_He"
MAC_SSH = ["ssh", "-p", "4999", "-o", "ConnectTimeout=8", "ben@192.168.1.215"]
BLANK = (2100, 750)  # INSIDE the result modal's blank header area (2560x1600 screenshot px).
# ⛔ Not the page margin: a click outside the modal DISMISSES it, which hid Ahrefs' own
# "Something went wrong" modal and read as "no results block" (scout, 11-11, 17/51 URLs).


def load_env():
    for line in open(ENV):
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.rstrip("\n").split("=", 1)
            os.environ.setdefault(k, v)


def mcp(name, args):
    req = urllib.request.Request(os.environ["MCP"], json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}).encode(),
        {"Authorization": "Bearer " + os.environ["TOKEN"], "content-type": "application/json",
         "accept": "application/json, text/event-stream"})
    t = urllib.request.urlopen(req, timeout=90).read().decode()
    t = t if t.startswith("{") else next(l[6:] for l in t.splitlines() if l.startswith("data: "))
    c = json.loads(t)["result"]["content"][0]["text"]
    try:
        return json.loads(c)
    except Exception:
        return c


def mac(cmd, inp=None):
    r = subprocess.run(MAC_SSH + [cmd], input=inp, capture_output=True, timeout=30)
    return r.stdout.decode("utf-8", "replace")


def start():
    for _ in range(6):
        r = mcp("connect_start", {"org": ORG, "device": MAC, "mode": "drive", "reason": "backlink lookup (scripts/backlinks.py)"})
        if isinstance(r, dict) and r.get("session"):
            return r["session"]
        if "[asleep]" in str(r):
            time.sleep(8)
            continue
        sys.exit("connect_start refused: " + str(r)[:200])
    sys.exit("connect_start: MacBook did not wake")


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
    ap.add_argument("--wait", type=int, default=45, help="max seconds to wait for Turnstile + results")
    ap.add_argument("urls", nargs="+")
    a = ap.parse_args()
    load_env()
    if "locked" not in mac("mkdir /tmp/mac-input.lock 2>/dev/null && echo backlinks.py > /tmp/mac-input.lock/owner && echo locked"):
        sys.exit("Mac input lock held by: " + mac("cat /tmp/mac-input.lock/owner").strip())
    s = None
    try:
        s = start()
        results = []
        for u in a.urls:
            q = urllib.parse.quote(re.sub(r"^https?://", "", u), safe="")
            mcp("connect_open", {"session": s, "url": f"https://ahrefs.com/backlink-checker/?input={q}&mode={a.mode}"})
            mac("pbcopy", inp=b"")  # clear, so a stale clipboard can never be read as this URL
            t0, r = time.time(), None
            time.sleep(8)
            while True:
                mcp("connect_click", {"session": s, "target": {"point": list(BLANK)}})
                mcp("connect_keys", {"session": s, "keys": "cmd+a"})
                mcp("connect_keys", {"session": s, "keys": "cmd+c"})
                time.sleep(1)
                r = parse(mac("LANG=en_US.UTF-8 pbpaste"))
                done = "Something went wrong" in str(r.get("error")) or (r.get("target") and same(r["target"], u))
                if done or time.time() - t0 > a.wait:
                    break
                time.sleep(4)
            if r.get("target") and not same(r["target"], u):
                r = {"error": "stale page: result target %r does not match input" % r["target"]}
            r["input"], r["mode"] = u, a.mode
            results.append(r)
            mcp("connect_keys", {"session": s, "keys": "cmd+w"})
            time.sleep(2)
        json.dump(results, sys.stdout, indent=1)
        print()
    finally:
        if s:
            mcp("connect_end", {"session": s})
        mac("rm -rf /tmp/mac-input.lock")


if __name__ == "__main__":
    main()
