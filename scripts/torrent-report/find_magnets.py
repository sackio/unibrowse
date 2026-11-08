#!/usr/bin/env python3
"""Find public torrent listings for a title and emit magnet links for an
infringement report. Lists only: nothing is downloaded, and every request
goes through a VPN exit's HTTP proxy (vpn-proxy), never the house IP.

Sources: Knaben (aggregates TPB, 1337x, TGx, Nyaa, ...) and apibay (TPB's
API, which also gives each listing's file list). Matches are ranked by how
closely the release name fits the query, then by seeders. A listing whose
files are executables or archives with no video is flagged FAKE: those are
malware bait riding the title, not copies of the work.

  find_magnets.py "you can see everything" --year 2026
  find_magnets.py "title" --min-score 0.8 --json out.json --html out.html
"""
import argparse, datetime as dt, html, json, re, sys, urllib.parse, urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/128 Safari/537.36"
VIDEO = (".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".ts", ".webm")
BAIT = (".exe", ".msi", ".scr", ".bat", ".cmd", ".lnk", ".zip", ".rar", ".7z", ".iso")
TRACKERS = ["udp://tracker.opentrackr.org:1337/announce", "udp://open.stealth.si:80/announce",
            "udp://tracker.torrent.eu.org:451/announce", "udp://exodus.desync.com:6969/announce"]


def fetch(opener, url, data=None, timeout=30):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def words(s):
    return [w for w in re.split(r"[^a-z0-9]+", s.lower()) if w]


def score(query, year, name):
    """Fraction of query words present, in order, plus a year match."""
    q, n = words(query), words(name)
    if not q:
        return 0.0
    present = sum(w in n for w in q) / len(q)
    joined, phrase = " ".join(n), " ".join(q)
    s = present * 0.7 + (0.2 if phrase in joined else 0)
    if year:
        s += 0.1 if str(year) in n else -0.4
    return round(max(0.0, min(1.0, s)), 2)


def knaben(opener, query):
    body = json.dumps({"search_type": "100%", "search_field": "title", "query": query,
                       "size": 100, "hide_xxx": True, "order_by": "seeders"}).encode()
    out = []
    for h in fetch(opener, "https://api.knaben.org/v1", body).get("hits", []):
        if not h.get("hash"):
            continue
        out.append({"name": h.get("title", ""), "hash": h["hash"].upper(),
                    "bytes": h.get("bytes") or 0, "seeders": h.get("seeders") or 0,
                    "leechers": h.get("peers") or 0, "site": h.get("tracker", "?"),
                    "added": (h.get("date") or "")[:10], "page": h.get("details") or "",
                    "via": "knaben"})
        m = re.search(r"thepiratebay/description\.php\?id=(\d+)", h.get("details") or "")
        if m:
            out[-1]["tpb_id"] = m.group(1)
    return out


def apibay(opener, query):
    out = []
    for t in fetch(opener, "https://apibay.org/q.php?" + urllib.parse.urlencode({"q": query, "cat": 0})):
        if t.get("id") in (None, "0"):
            continue
        out.append({"name": t["name"], "hash": t["info_hash"].upper(), "bytes": int(t["size"]),
                    "seeders": int(t["seeders"]), "leechers": int(t["leechers"]),
                    "site": "The Pirate Bay",
                    "added": dt.datetime.fromtimestamp(int(t["added"]), dt.timezone.utc).strftime("%Y-%m-%d"),
                    "page": f"https://thepiratebay.org/description.php?id={t['id']}",
                    "uploader": f"{t['username']} ({t['status']})", "tpb_id": t["id"], "via": "apibay"})
    return out


def tpb_files(opener, tpb_id):
    try:
        return [(f["name"][0], f["size"][0]) for f in fetch(opener, f"https://apibay.org/f.php?id={tpb_id}")]
    except Exception:
        return None


def verdict(files):
    if files is None:
        return "unchecked"
    names = [n.lower() for n, _ in files]
    if any(n.endswith(VIDEO) for n in names):
        return "video"
    if any(n.endswith(BAIT) for n in names):
        return "FAKE"
    return "no-video"


def magnet(r):
    tr = "".join("&tr=" + urllib.parse.quote(t, safe="") for t in TRACKERS)
    return f"magnet:?xt=urn:btih:{r['hash']}&dn={urllib.parse.quote(r['name'])}{tr}"


def merge(rows):
    """One row per infohash; keep the richest record and every site seen."""
    by = {}
    for r in rows:
        cur = by.get(r["hash"])
        if not cur:
            by[r["hash"]] = dict(r, sites={r["site"]}, pages={r["page"]} - {""})
            continue
        cur["sites"].add(r["site"])
        cur["pages"] |= {r["page"]} - {""}
        cur["seeders"] = max(cur["seeders"], r["seeders"])
        cur["leechers"] = max(cur["leechers"], r["leechers"])
        for k in ("tpb_id", "uploader"):
            cur.setdefault(k, r.get(k)) if r.get(k) else None
    return list(by.values())


def write_html(path, query, rows, checked_at):
    cards = []
    for r in rows:
        files = "".join(f"<li>{html.escape(n)} · {s/1e9:.2f} GB</li>" for n, s in (r.get("files") or []))
        pages = "".join(f"<li>{html.escape(p)}</li>" for p in sorted(r["pages"]))
        cards.append(f"""<section class="{'fake' if r['verdict'] == 'FAKE' else ''}">
<h2>{html.escape(r['name'])}</h2><dl>
<dt>Verdict</dt><dd>{r['verdict']} · match {r['score']}</dd>
<dt>Infohash</dt><dd><code>{r['hash']}</code></dd>
<dt>Size</dt><dd>{r['bytes']/1e9:.2f} GB · S {r['seeders']} / L {r['leechers']}</dd>
<dt>Sites</dt><dd>{html.escape(', '.join(sorted(r['sites'])))}</dd>
<dt>Added</dt><dd>{r['added']}{' by ' + html.escape(r['uploader']) if r.get('uploader') else ''}</dd>
</dl>{'<p>Listing pages:</p><ul>' + pages + '</ul>' if pages else ''}
{'<p>Files:</p><ul>' + files + '</ul>' if files else ''}
<textarea readonly rows=3>{html.escape(r['magnet'])}</textarea>
<button onclick="cp(this.previousElementSibling,this)">Copy magnet</button></section>""")
    real = "\n".join(r["magnet"] for r in rows if r["verdict"] != "FAKE")
    doc = f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Torrent report</title><style>
:root{{--bg:#fff;--fg:#1a1a1a;--mut:#666;--bd:#ddd;--ac:#0b5cad;--bad:#b3261e}}
@media(prefers-color-scheme:dark){{:root{{--bg:#151515;--fg:#eee;--mut:#aaa;--bd:#333;--ac:#6aaefc;--bad:#f2b8b5}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,sans-serif;margin:0;padding:16px;max-width:780px}}
h1{{font-size:20px;margin:0 0 4px}}p.m{{color:var(--mut);margin:0 0 16px}}
section{{border:1px solid var(--bd);border-radius:8px;padding:12px;margin:0 0 14px}}section.fake{{border-color:var(--bad)}}
h2{{font-size:15px;margin:0 0 8px;word-break:break-all}}dl{{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;margin:0 0 8px;font-size:13px}}
dt{{color:var(--mut)}}dd{{margin:0;word-break:break-all}}ul{{font-size:13px;margin:4px 0 8px;padding-left:18px;word-break:break-all}}
textarea{{width:100%;box-sizing:border-box;font:12px ui-monospace,monospace;background:transparent;color:var(--fg);border:1px solid var(--bd);border-radius:6px;padding:6px}}
button{{margin-top:6px;padding:8px 14px;border:0;border-radius:6px;background:var(--ac);color:#fff;font-weight:600}}
</style><h1>Torrent listings: {html.escape(query)}</h1>
<p class=m>Checked {checked_at} over a VPN exit from public index data. Nothing was downloaded, so the content of each file is unverified. "FAKE" means the file list holds executables or archives and no video.</p>
{''.join(cards) or '<p>No matches.</p>'}
<section><h2>All non-fake magnets</h2><textarea readonly rows=6>{html.escape(real)}</textarea>
<button onclick="cp(this.previousElementSibling,this)">Copy all</button></section>
<script>function cp(t,b){{t.select();(navigator.clipboard?navigator.clipboard.writeText(t.value):Promise.reject()).catch(()=>document.execCommand('copy')).finally(()=>b.textContent='Copied')}}</script>"""
    open(path, "w").write(doc)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query")
    ap.add_argument("--year", type=int, help="release year; a name carrying it ranks higher")
    ap.add_argument("--proxy", default="http://127.0.0.1:18888", help="VPN exit proxy (vpn-proxy list)")
    ap.add_argument("--min-score", type=float, default=0.6, help="drop matches below this (0-1)")
    ap.add_argument("--limit", type=int, default=25)
    ap.add_argument("--include-fake", action="store_true", help="keep FAKE listings in the output")
    ap.add_argument("--json", help="write the full result as JSON")
    ap.add_argument("--html", help="write a copy-button report page")
    a = ap.parse_args()

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": a.proxy, "https": a.proxy}))
    try:
        ip = fetch(opener, "https://ipinfo.io/json", timeout=15)
        print(f"egress {ip.get('ip')} {ip.get('country')} {ip.get('org')}", file=sys.stderr)
    except Exception as e:
        sys.exit(f"proxy {a.proxy} is not answering ({e}); refusing to search without the VPN")

    rows, errors = [], []
    for name, fn in (("knaben", knaben), ("apibay", apibay)):
        try:
            rows += fn(opener, a.query)
        except Exception as e:
            errors.append(f"{name}: {e}")
    for r in rows:
        r["score"] = score(a.query, a.year, r["name"])
    rows = [r for r in merge(rows) if r["score"] >= a.min_score]

    # TPB file lists: the only source that shows what a listing actually contains.
    tpb_ids = {r["hash"]: r["tpb_id"] for r in rows if r.get("tpb_id")}
    if rows and len(tpb_ids) < len(rows):
        try:
            for t in apibay(opener, a.query):
                tpb_ids.setdefault(t["hash"], t["tpb_id"])
        except Exception:
            pass
    for r in rows:
        r["files"] = tpb_files(opener, tpb_ids[r["hash"]]) if r["hash"] in tpb_ids else None
        r["verdict"] = verdict(r["files"])
        r["magnet"] = magnet(r)
    if not a.include_fake:
        rows = [r for r in rows if r["verdict"] != "FAKE"]
    rows.sort(key=lambda r: (-r["score"], r["verdict"] != "video", -r["seeders"]))
    rows = rows[: a.limit]

    checked_at = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")
    for r in rows:
        print(f"{r['score']:.2f} {r['verdict']:9} S{r['seeders']:<5} {r['bytes']/1e9:6.2f}GB "
              f"{r['added']} {r['name']}\n     {r['hash']}  {', '.join(sorted(r['sites']))}")
    if not rows:
        print("no matches at or above --min-score")
    for e in errors:
        print("source failed:", e, file=sys.stderr)

    if a.json:
        out = [dict(r, sites=sorted(r["sites"]), pages=sorted(r["pages"])) for r in rows]
        json.dump({"query": a.query, "year": a.year, "checked_at": checked_at,
                   "errors": errors, "results": out}, open(a.json, "w"), indent=2)
    if a.html:
        write_html(a.html, a.query, rows, checked_at)


if __name__ == "__main__":
    main()
