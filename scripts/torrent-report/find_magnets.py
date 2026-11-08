#!/usr/bin/env python3
"""Find public torrent listings for a title and emit magnet links for an
infringement report. Lists only: nothing is downloaded, and every request
goes through a VPN, never the house IP: by default the NordVPN -> Mullvad
double tunnel (see the find-magnets wrapper), or one NordVPN exit's proxy.

Sources: Knaben (aggregates TPB, 1337x, TGx, Nyaa, ...) and apibay (TPB's
API, which also gives each listing's file list). Matches are ranked by how
closely the release name fits the query, then by seeders. A listing whose
files are executables or archives with no video is flagged FAKE: those are
malware bait riding the title, not copies of the work.

TV: season packs and episodes are parsed from the release name and, where a
file list exists, counted from it (S01E01 ... in file names). Audio and
subtitle languages come from name tags (ENG, MULTi, iTA, VOSTFR, ESub ...) and
from subtitle files in the list (.en.srt, English.srt, Subs/Spanish.ass).

  find_magnets.py "you can see everything" --year 2026
  find_magnets.py "severance" --season 2 --pack --subs --lang en
  find_magnets.py "title" --min-score 0.8 --json out.json --html out.html
  find_magnets.py --csv titles.csv --html report.html      # bulk: one search per row
"""
from concurrent.futures import ThreadPoolExecutor
import argparse, csv, datetime as dt, html, io, json, re, sys, threading, time, urllib.parse, urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/128 Safari/537.36"
VIDEO = (".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".ts", ".webm")
BAIT = (".exe", ".msi", ".scr", ".bat", ".cmd", ".lnk", ".zip", ".rar", ".7z", ".iso")
SUBS = (".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt", ".sup")
# Name/file tokens -> ISO 639-1. Only tokens that are unambiguous in release names.
LANGS = {
    "en": ("eng", "english"), "es": ("spa", "spanish", "esp", "espanol", "latino", "castellano"),
    "fr": ("fre", "fra", "french", "vff", "vf", "truefrench", "vostfr"), "de": ("ger", "deu", "german"),
    "it": ("ita", "italian"), "pt": ("por", "portuguese", "ptbr", "dublado"), "ru": ("rus", "russian"),
    "ja": ("jpn", "japanese"), "ko": ("kor", "korean"), "zh": ("chi", "chs", "cht", "chinese", "mandarin"),
    "hi": ("hin", "hindi"), "ar": ("ara", "arabic"), "nl": ("dut", "nld", "dutch"), "pl": ("pol", "polish"),
    "tr": ("tur", "turkish"), "sv": ("swe", "swedish"), "da": ("dan", "danish"), "no": ("nor", "norwegian"),
    "fi": ("fin", "finnish"), "he": ("heb", "hebrew"), "uk": ("ukr", "ukrainian"),
}
TOKEN_LANG = {t: code for code, toks in LANGS.items() for t in toks}
SUB_TAGS = {"subs", "subbed", "esub", "esubs", "msub", "msubs", "multisub", "multisubs", "hardsub", "softsub", "vostfr", "subtitles"}
TRACKERS = ["udp://tracker.opentrackr.org:1337/announce", "udp://open.stealth.si:80/announce",
            "udp://tracker.torrent.eu.org:451/announce", "udp://exodus.desync.com:6969/announce"]


class UI:
    """Live progress on stderr (--progress). Plain ANSI, no dependencies; silent when off."""
    on = False
    C = {"dim": "2", "b": "1", "g": "32", "r": "31", "y": "33", "c": "36", "m": "35"}
    t0 = time.time()
    stats = {"retries": 0, "failed": 0, "magnets": 0, "fake": 0, "empty": 0, "done": 0}
    total = 0
    status_shown = False

    @classmethod
    def c(cls, color, text):
        return f"\033[{cls.C[color]}m{text}\033[0m" if cls.on else str(text)

    @classmethod
    def log(cls, text):
        if not cls.on:
            return
        with LOCK:
            sys.stderr.write("\r\033[K" + text + "\n")
            cls._status()

    @classmethod
    def status(cls, text=None):
        if not cls.on:
            return
        with LOCK:
            if text is not None:
                cls.current = text
            cls._status()

    @classmethod
    def _status(cls):
        n, t = cls.stats["done"], max(cls.total, 1)
        el = time.time() - cls.t0
        eta = (el / n * (t - n)) if n else 0
        w = 24
        bar = "█" * (w * n // t) + "░" * (w - w * n // t)
        s = cls.stats
        line = (f"{cls.c('c', bar)} {n}/{cls.total}  {fmt_t(el)} elapsed" + (f", ~{fmt_t(eta)} left" if n else "")
                + f"  │ {cls.c('g', str(s['magnets']) + ' magnets')}  {cls.c('y', str(s['retries']) + ' retries')}"
                + f"  {cls.c('r', str(s['failed']) + ' failed')}  │ " + cls.c("dim", getattr(cls, "current", ""))[:200])
        sys.stderr.write("\r\033[K" + line)
        sys.stderr.flush()

    @classmethod
    def end(cls):
        if cls.on:
            sys.stderr.write("\r\033[K")
            sys.stderr.flush()


LOCK = threading.Lock()


def fmt_t(sec):
    sec = int(sec)
    return f"{sec // 60}m{sec % 60:02d}s" if sec >= 60 else f"{sec}s"


def fetch(opener, url, data=None, timeout=30, tries=3, what=None):
    """GET/POST JSON with retries (backoff 2s, 5s); each retry is shown in the progress UI."""
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
    if data is not None:
        req.add_header("Content-Type", "application/json")
    what = what or urllib.parse.urlsplit(url).hostname
    for attempt in range(1, tries + 1):
        try:
            with opener.open(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:
            if attempt == tries:
                raise
            with LOCK:
                UI.stats["retries"] += 1
            UI.log(UI.c("y", f"    ↻ {what}: {str(e)[:80]} — retry {attempt + 1}/{tries}"))
            time.sleep((2, 5)[attempt - 1] if attempt <= 2 else 5)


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


def tv_info(name):
    """Seasons and episode named in a release title, and whether it is a pack."""
    n = name.lower()
    eps = re.findall(r"s(\d{1,2})[ ._-]?e(\d{1,3})", n)
    rng = re.search(r"s(\d{1,2})[ ._-]*(?:-|to)[ ._-]*s?(\d{1,2})\b", n) or \
          re.search(r"seasons?[ ._-]*(\d{1,2})[ ._-]*(?:-|to|and|&)[ ._-]*(\d{1,2})", n)
    if rng:
        seasons = list(range(int(rng.group(1)), int(rng.group(2)) + 1))
    else:
        seasons = sorted({int(x) for x in re.findall(r"\bs(\d{1,2})(?!\d)(?![ ._-]?e\d)", n)}
                         | {int(x) for x in re.findall(r"season[ ._-]*(\d{1,2})", n)}
                         | {int(a) for a, _ in eps})
    complete = bool(re.search(r"\bcomplete\b|\bintegrale\b|\bcollection\b", n))
    single_ep = len(eps) == 1 and not rng
    return {"seasons": seasons, "episode": int(eps[0][1]) if single_ep else None,
            "pack": bool(seasons or complete) and not single_ep, "complete": complete}


def languages(name, files):
    """Audio tags in the name, subtitle languages from name tags and subtitle files."""
    toks = words(name)
    audio = sorted({TOKEN_LANG[t] for t in toks if t in TOKEN_LANG and t != "vostfr"})
    multi = any(t in ("multi", "dual", "dualaudio") for t in toks)
    subs = set()
    if "vostfr" in toks:
        subs.add("fr")
    sub_files = 0
    for f, _ in files or []:
        fl = f.lower()
        if not fl.endswith(SUBS):
            continue
        sub_files += 1
        for t in words(fl.rsplit(".", 1)[0]):
            if t in TOKEN_LANG or t in LANGS:
                subs.add(TOKEN_LANG.get(t, t if t in LANGS else None))
    subs.discard(None)
    tagged = any(t in SUB_TAGS for t in toks) or bool(re.search(r"\be[ ._-]?subs?\b", name.lower()))
    return {"audio": audio, "multi_audio": multi, "subs": sorted(subs), "sub_files": sub_files,
            "subs_evident": bool(sub_files or tagged or subs)}


def file_episodes(files):
    """(season, episode) pairs present as video files."""
    out = set()
    for f, _ in files or []:
        if f.lower().endswith(VIDEO):
            m = re.search(r"s(\d{1,2})[ ._-]?e(\d{1,3})", f.lower()) or re.search(r"\b(\d{1,2})x(\d{2})\b", f.lower())
            if m:
                out.add((int(m.group(1)), int(m.group(2))))
    return sorted(out)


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
        return [(f["name"][0], f["size"][0]) for f in fetch(opener, f"https://apibay.org/f.php?id={tpb_id}", tries=2, what="file list")]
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


def write_html(path, groups, checked_at):
    """groups: [(label, rows)]. One heading per label; one 'copy all' across them."""
    cards, every = [], []
    for label, rows in groups:
      cards.append(f"<h1 class=q>{html.escape(label)}</h1>" + ('' if rows else '<p class=m>No matches.</p>'))
      every += rows
      for r in rows:
          files = "".join(f"<li>{html.escape(n)} · {s/1e9:.2f} GB</li>" for n, s in (r.get("files") or []))
          pages = "".join(f"<li>{html.escape(p)}</li>" for p in sorted(r["pages"]))
          cards.append(f"""<section class="{'fake' if r['verdict'] == 'FAKE' else ''}">
  <h2>{html.escape(r['name'])}</h2><dl>
  <dt>Verdict</dt><dd>{r['verdict']} · match {r['score']}</dd>
  {f"<dt>Content</dt><dd>{html.escape(r['summary'])}</dd>" if r.get('summary') else ''}
  <dt>Infohash</dt><dd><code>{r['hash']}</code></dd>
  <dt>Size</dt><dd>{r['bytes']/1e9:.2f} GB · S {r['seeders']} / L {r['leechers']}</dd>
  <dt>Sites</dt><dd>{html.escape(', '.join(sorted(r['sites'])))}</dd>
  <dt>Added</dt><dd>{r['added']}{' by ' + html.escape(r['uploader']) if r.get('uploader') else ''}</dd>
  </dl>{'<p>Listing pages:</p><ul>' + pages + '</ul>' if pages else ''}
  {'<p>Files:</p><ul>' + files + '</ul>' if files else ''}
  <textarea readonly rows=3>{html.escape(r['magnet'])}</textarea>
  <button onclick="cp(this.previousElementSibling,this)">Copy magnet</button></section>""")
    real = "\n".join(dict.fromkeys(r["magnet"] for r in every if r["verdict"] != "FAKE"))
    doc = f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Torrent report</title><style>
:root{{--bg:#fff;--fg:#1a1a1a;--mut:#666;--bd:#ddd;--ac:#0b5cad;--bad:#b3261e}}
@media(prefers-color-scheme:dark){{:root{{--bg:#151515;--fg:#eee;--mut:#aaa;--bd:#333;--ac:#6aaefc;--bad:#f2b8b5}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,sans-serif;margin:0;padding:16px;max-width:780px}}
h1{{font-size:20px;margin:0 0 4px}}h1.q{{font-size:17px;margin:22px 0 8px}}p.m{{color:var(--mut);margin:0 0 16px}}
section{{border:1px solid var(--bd);border-radius:8px;padding:12px;margin:0 0 14px}}section.fake{{border-color:var(--bad)}}
h2{{font-size:15px;margin:0 0 8px;word-break:break-all}}dl{{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;margin:0 0 8px;font-size:13px}}
dt{{color:var(--mut)}}dd{{margin:0;word-break:break-all}}ul{{font-size:13px;margin:4px 0 8px;padding-left:18px;word-break:break-all}}
textarea{{width:100%;box-sizing:border-box;font:12px ui-monospace,monospace;background:transparent;color:var(--fg);border:1px solid var(--bd);border-radius:6px;padding:6px}}
button{{margin-top:6px;padding:8px 14px;border:0;border-radius:6px;background:var(--ac);color:#fff;font-weight:600}}
</style><h1>Torrent listings</h1>
<p class=m>Checked {checked_at} over a VPN from public index data. Nothing was downloaded, so the content of each file is unverified. "FAKE" means the file list holds executables or archives and no video. Episode counts and subtitle files come from the listing's file list (The Pirate Bay only); languages otherwise come from tags in the release name.</p>
{''.join(cards)}
<section><h2>All non-fake magnets</h2><textarea readonly rows=6>{html.escape(real)}</textarea>
<button onclick="cp(this.previousElementSibling,this)">Copy all</button></section>
<script>function cp(t,b){{t.select();(navigator.clipboard?navigator.clipboard.writeText(t.value):Promise.reject()).catch(()=>document.execCommand('copy')).finally(()=>b.textContent='Copied')}}</script>"""
    open(path, "w").write(doc)


def describe(r):
    tv, lg = r["tv"], r["lang"]
    bits = []
    if tv["episode"] is not None:
        bits.append(f"S{tv['seasons'][0]:02d}E{tv['episode']:02d}")
    elif tv["pack"]:
        bits.append(("complete " if tv["complete"] else "") +
                    ("S" + ",".join(f"{x:02d}" for x in tv["seasons"]) if tv["seasons"] else "pack"))
    if tv["files_episodes"]:
        bits.append(f"{len(tv['files_episodes'])} eps in files")
    if lg["audio"] or lg["multi_audio"]:
        bits.append("audio " + "/".join(lg["audio"] + (["multi"] if lg["multi_audio"] else [])))
    if lg["subs_evident"]:
        bits.append("subs " + ("/".join(lg["subs"]) if lg["subs"] else "yes") +
                    (f" ({lg['sub_files']} files)" if lg["sub_files"] else ""))
    return " · ".join(bits)


def search(opener, a):
    rows, errors = [], []
    for name, fn in (("knaben", knaben), ("apibay", apibay)):
        UI.status(f"{label(a)} · asking {name}")
        try:
            got = fn(opener, a.query)
            rows += got
            UI.log(f"    {name:7} {len(got):4} listings")
        except Exception as e:
            errors.append(f"{name}: {e}")
            UI.log(UI.c("r", f"    {name:7} FAILED: {str(e)[:100]}"))
    for r in rows:
        r["score"] = score(a.query, a.year, r["name"])
    merged = merge(rows)
    rows = [r for r in merged if r["score"] >= a.min_score]
    UI.log(UI.c("dim", f"    {len(merged)} unique, {len(rows)} match the title (score ≥ {a.min_score})"))

    # Name-only pass first: season/episode/pack need no network, and file lists
    # cost one request each, so fetch them only for the leading candidates.
    def keep_name(r):
        tv = r["tv"] = tv_info(r["name"])
        if a.season is not None:
            if a.season not in tv["seasons"] and not (tv["complete"] and not tv["seasons"]):
                return False
            if a.episode is not None and not tv["pack"] and tv["episode"] != a.episode:
                return False
        return not (a.pack and not tv["pack"])
    rows = [r for r in rows if keep_name(r)]
    rows.sort(key=lambda r: (-r["score"], -r["seeders"]))
    rows = rows[: a.limit * (6 if a.subs or a.lang else 3)]

    # TPB file lists: the only source that shows what a listing actually contains.
    tpb_ids = {r["hash"]: r["tpb_id"] for r in rows if r.get("tpb_id")}
    if rows and len(tpb_ids) < len(rows):
        try:
            for t in apibay(opener, a.query):
                tpb_ids.setdefault(t["hash"], t["tpb_id"])
        except Exception:
            pass
    checked = [0]
    def files_for(r):
        out = tpb_files(opener, tpb_ids[r["hash"]]) if r["hash"] in tpb_ids else None
        with LOCK:
            checked[0] += 1
        UI.status(f"{label(a)} · checking file lists {checked[0]}/{len(rows)}")
        return out
    with ThreadPoolExecutor(8) as pool:
        lists = list(pool.map(files_for, rows))
    for r, files in zip(rows, lists):
        r["files"] = files
        r["verdict"] = verdict(files)
        r["magnet"] = magnet(r)
        r["tv"]["files_episodes"] = file_episodes(files)
        r["lang"] = languages(r["name"], files)
    if not a.include_fake:
        rows = [r for r in rows if r["verdict"] != "FAKE"]

    def keep(r):
        tv, lg = r["tv"], r["lang"]
        if a.season is not None and a.episode is not None and tv["pack"] and tv["files_episodes"] and \
                (a.season, a.episode) not in tv["files_episodes"]:
            return False
        if a.subs and not lg["subs_evident"]:
            return False
        return all(code in lg["audio"] or code in lg["subs"] for code in a.lang)
    rows = [r for r in rows if keep(r)]
    rows.sort(key=lambda r: (-r["score"], r["verdict"] != "video", -len(r["tv"]["files_episodes"]), -r["seeders"]))
    rows = rows[: a.limit]

    for r in rows:
        r["summary"] = describe(r)
    fake = sum(r["verdict"] == "FAKE" for r in rows)
    with LOCK:
        UI.stats["magnets"] += len(rows); UI.stats["fake"] += fake; UI.stats["empty"] += not rows
        UI.stats["failed"] += bool(errors)
    if rows:
        UI.log(UI.c("g", f"    ✓ {len(rows)} magnets") + (UI.c("r", f" ({fake} FAKE)") if fake else "")
               + UI.c("dim", f" · top seeders {max(r['seeders'] for r in rows)}"))
        for r in rows[:3]:
            UI.log(UI.c("dim", f"      {r['seeders']:>5} seeds  {r['bytes'] / 1e9:5.1f} GB  {r['name'][:90]}"))
        if len(rows) > 3:
            UI.log(UI.c("dim", f"      … and {len(rows) - 3} more"))
    else:
        UI.log(UI.c("y", "    ∅ nothing found"))
    return rows, errors



CSV_COLUMNS = ("query", "year", "season", "episode", "pack", "subs", "lang", "min_score", "limit", "include_fake")


def csv_link(opener, url, cap=2_000_000):
    """Text of a shared CSV link: Google Sheets/Dropbox/OneDrive rewritten to their raw-download form."""
    u = urllib.parse.urlsplit(url.strip())
    m = re.match(r"/spreadsheets/d/([\w-]+)", u.path)
    if u.hostname == "docs.google.com" and m:
        gid = re.search(r"gid=(\d+)", u.fragment + "&" + u.query)
        url = f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv" + (f"&gid={gid.group(1)}" if gid else "")
    elif (u.hostname or "").endswith("dropbox.com"):
        q = [(k, v) for k, v in urllib.parse.parse_qsl(u.query) if k != "dl"] + [("dl", "1")]
        url = urllib.parse.urlunsplit(u._replace(query=urllib.parse.urlencode(q)))
    elif u.hostname in ("1drv.ms", "onedrive.live.com") and "download=1" not in u.query:
        url += ("&" if u.query else "?") + "download=1"
    with opener.open(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as resp:
        body, ctype = resp.read(cap + 1), resp.headers.get("Content-Type", "")
    if len(body) > cap:
        sys.exit(f"{url}: over {cap // 1_000_000} MB")
    if "html" in ctype:
        sys.exit(f"{url}: got a web page, not a CSV (is it shared as 'anyone with the link'?)")
    return body.decode("utf-8-sig", "replace")


def csv_jobs(path, base, opener=None):
    """One argparse-like namespace per CSV row; blank cells inherit the command line.
    `path` is a file, or an http(s) link to one (fetched through `opener`, i.e. the VPN)."""
    truthy = {"1", "y", "yes", "true", "x"}
    jobs = []
    if re.match(r"https?://", path):
        f = io.StringIO(csv_link(opener, path), newline="")
    else:
        f = open(path, newline="", encoding="utf-8-sig")
    with f:
        rd = csv.DictReader(f)
        cols = {c.strip().lower() for c in rd.fieldnames or []}
        if "query" not in cols:
            sys.exit(f"{path}: needs a 'query' header column (got {sorted(cols)})")
        unknown = cols - set(CSV_COLUMNS)
        if unknown:
            sys.exit(f"{path}: unknown columns {sorted(unknown)}; allowed: {', '.join(CSV_COLUMNS)}")
        for n, raw in enumerate(rd, start=2):
            row = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
            if not row.get("query") or row["query"].startswith("#"):
                continue
            j = argparse.Namespace(**vars(base))
            j.query = row["query"]
            try:
                for k in ("year", "season", "episode", "limit"):
                    if row.get(k):
                        setattr(j, k, int(row[k]))
                if row.get("min_score"):
                    j.min_score = float(row["min_score"])
            except ValueError as e:
                sys.exit(f"{path} line {n}: {e}")
            for k in ("pack", "subs", "include_fake"):
                if row.get(k):
                    setattr(j, k, row[k].lower() in truthy)
            if row.get("lang"):
                j.lang = [c.strip().lower() for c in re.split(r"[;|/ ]+", row["lang"]) if c.strip()]
            if j.episode is not None and j.season is None:
                sys.exit(f"{path} line {n}: episode needs a season")
            jobs.append(j)
    return jobs


def label(a):
    bits = [a.query] + ([str(a.year)] if a.year else [])
    if a.season is not None:
        bits.append(f"S{a.season:02d}" + (f"E{a.episode:02d}" if a.episode is not None else ""))
    if a.pack: bits.append("packs")
    if a.subs: bits.append("subs")
    if a.lang: bits.append("lang " + "/".join(a.lang))
    return " · ".join(bits)


def print_rows(rows):
    for r in rows:
        print(f"{r['score']:.2f} {r['verdict']:9} S{r['seeders']:<5} {r['bytes']/1e9:6.2f}GB "
              f"{r['added']} {r['name']}\n     {r['hash']}  {', '.join(sorted(r['sites']))}"
              + (f"\n     {r['summary']}" if r["summary"] else ""))
    if not rows:
        print("no matches at or above --min-score")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query", nargs="?", help="title to search; omit with --csv")
    ap.add_argument("--csv", help="bulk: a CSV file or a link to one (Google Sheets, Dropbox, OneDrive, any URL); one search per row (columns: " + ", ".join(CSV_COLUMNS) + ")")
    ap.add_argument("--year", type=int, help="release year; a name carrying it ranks higher")
    ap.add_argument("--proxy", default="http://127.0.0.1:18888",
                    help="VPN exit proxy (vpn-proxy list), or 'none' when already inside the Mullvad tunnel")
    ap.add_argument("--min-score", type=float, default=0.5, help="drop matches below this (0-1)")
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--season", type=int, help="TV: keep releases covering this season")
    ap.add_argument("--episode", type=int, help="TV: with --season, keep that episode or a pack holding it")
    ap.add_argument("--pack", action="store_true", help="TV: season/complete packs only, no single episodes")
    ap.add_argument("--lang", action="append", default=[], help="require this language in audio or subs, ISO 639-1 (en, es, fr...); repeatable")
    ap.add_argument("--subs", action="store_true", help="require evidence of subtitles (sub files or a SUBS/ESub tag)")
    ap.add_argument("--include-fake", action=argparse.BooleanOptionalAction, default=True,
                    help="keep FAKE listings in the output (default on; --no-include-fake hides them)")
    ap.add_argument("--json", help="write the full result as JSON")
    ap.add_argument("--html", help="write a copy-button report page")
    ap.add_argument("--csv-out", help="write every result as CSV, one magnet per row")
    ap.add_argument("--progress", action="store_true", help="live progress on stderr: each search, sources, retries, findings")
    a = ap.parse_args()
    UI.on = a.progress
    if bool(a.query) == bool(a.csv):
        ap.error("give a query or --csv, not both")

    if a.proxy == "none":
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            ip = fetch(opener, "https://am.i.mullvad.net/json", timeout=20)
        except Exception as e:
            sys.exit(f"cannot confirm the Mullvad tunnel ({e}); refusing to search")
        if not ip.get("mullvad_exit_ip"):
            sys.exit(f"egress {ip.get('ip')} is not a Mullvad exit; refusing to search")
        print(f"egress {ip['ip']} {ip.get('country')} via Mullvad {ip.get('mullvad_exit_ip_hostname')}", file=sys.stderr)
    else:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": a.proxy, "https": a.proxy}))
        try:
            ip = fetch(opener, "https://ipinfo.io/json", timeout=15)
            print(f"egress {ip.get('ip')} {ip.get('country')} {ip.get('org')}", file=sys.stderr)
        except Exception as e:
            sys.exit(f"proxy {a.proxy} is not answering ({e}); refusing to search without the VPN")

    if a.csv:
        UI.log(f"reading list: {a.csv}")
    jobs = csv_jobs(a.csv, a, opener) if a.csv else [a]
    UI.log(f"{len(jobs)} searches queued\n")
    if not jobs:
        sys.exit(f"{a.csv}: no rows with a query")
    checked_at = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")
    groups, report = [], []
    UI.total, UI.t0 = len(jobs), time.time()
    for i, j in enumerate(jobs, 1):
        UI.log(UI.c("b", f"[{i}/{len(jobs)}] {label(j)}"))
        rows, errors = search(opener, j)
        UI.stats["done"] += 1
        UI.status("")
        if a.csv:
            print(f"\n== {label(j)}")
        print_rows(rows)
        for e in errors:
            print("source failed:", e, file=sys.stderr)
        groups.append((label(j), rows))
        report.append({"query": j.query, "year": j.year, "season": j.season, "episode": j.episode,
                       "pack": j.pack, "subs": j.subs, "lang": j.lang, "errors": errors,
                       "results": [dict(r, sites=sorted(r["sites"]), pages=sorted(r["pages"])) for r in rows]})

    if UI.on:
        st = UI.stats
        UI.end()
        sys.stderr.write(UI.c("b", f"\nDone in {fmt_t(time.time() - UI.t0)}: ") + f"{len(jobs)} searches, "
                         + UI.c("g", f"{st['magnets']} magnets") + f" ({st['fake']} FAKE), "
                         + UI.c("y", f"{st['empty']} with nothing found") + f", {st['retries']} retries, "
                         + UI.c("r", f"{st['failed']} with a source failure") + "\n")
    if a.json:
        json.dump({"checked_at": checked_at, "searches": report} if a.csv else dict(report[0], checked_at=checked_at),
                  open(a.json, "w"), indent=2)
    if a.html:
        write_html(a.html, groups, checked_at)
    if a.csv_out:
        with open(a.csv_out, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["query", "year", "season", "episode", "name", "magnet", "info_hash",
                        "size_gb", "seeders", "leechers", "verdict", "score", "checked_at"])
            for q in report:
                if not q["results"]:
                    w.writerow([q["query"], q["year"] or "", "" if q["season"] is None else q["season"],
                                "" if q["episode"] is None else q["episode"], "(no results)"] + [""] * 7 + [checked_at])
                for r in q["results"]:
                    w.writerow([q["query"], q["year"] or "", "" if q["season"] is None else q["season"],
                                "" if q["episode"] is None else q["episode"], r["name"], r["magnet"], r["hash"],
                                f"{r['bytes'] / 1e9:.2f}", r["seeders"], r.get("leechers", ""),
                                r["verdict"], r["score"], checked_at])


if __name__ == "__main__":
    main()
