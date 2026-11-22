#!/usr/bin/env python3
"""TikTok hashtag videos and Creative Center top hashtags, through one drover session (signed out).

Replaces the unibrowse-sidecar macros tiktok-cc-hashtags / tiktok-tag-videos for scout's tiktok-trends.py
(Ben, unibrowse ask a0ab, 2026-11-22). Nothing is injected: the page's own signed api/challenge/item_list
responses are read over the CDP pipe (net_on/net_dump). Author/creator fields are never returned.

  tiktok_tags.py TAG [TAG ...] [--max 200] [--no-trends] [--profile tiktok-scout] [--seat scout]
Prints one JSON object: {"trends": [...], "videos": {tag: [item...]}, "errors": ["tag: why"]}.
Item shape = the macro's: {id, createTime, desc, stats{...}, challenges[], video{duration}, music{title}, isAd}.
Measured 2026-11-22: #foodchallenge 122 videos signed out.
"""
import argparse, json, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from live import Live  # noqa: E402

CC = "https://ads.tiktok.com/creative/creativeCenter/trends/hashtag"


def item(it, desc_max=300):
    s, s2 = it.get("stats") or {}, it.get("statsV2") or {}
    def num(k):
        v = s.get(k) if s.get(k) is not None else s2.get(k)
        return int(v) if v not in (None, "") else None
    d = it.get("desc")
    return {"id": it.get("id"), "createTime": it.get("createTime"), "desc": d[:desc_max] if isinstance(d, str) else d,
            "stats": {k: num(k) for k in ("playCount", "diggCount", "commentCount", "shareCount", "collectCount")},
            "challenges": [c.get("title") for c in it.get("challenges") or [] if c.get("title")],
            "video": {"duration": (it.get("video") or {}).get("duration")},
            "music": {"title": (it.get("music") or {}).get("title")}, "isAd": bool(it.get("isAd"))}


def collect(s, tag, mx):
    """Scroll the tag page until `mx` items, no more pages, or the list stops growing."""
    s.op("net_on", match="/api/challenge/item_list")
    s.nav("https://www.tiktok.com/tag/" + tag, settle=5)
    time.sleep(5)
    got, stall, more, seen = {}, 0, True, set()
    for _ in range(14):
        for _ in range(4):
            s.op("scroll", notches=-8); time.sleep(2)
        n0 = len(got)
        for r in s.op("net_dump", limit=4000000, timeout=120).get("requests") or []:
            if "item_list" not in r["url"] or not r.get("body"):
                continue
            try:
                j = json.loads(r["body"])
            except ValueError:
                continue
            more = bool(j.get("hasMore", True)) if r["url"] not in seen else more
            seen.add(r["url"])
            for it in j.get("itemList") or []:
                if it.get("id"):
                    got.setdefault(it["id"], item(it))
        if len(got) >= mx or (not more and got):
            break
        stall = stall + 1 if len(got) == n0 else 0
        if stall >= 2:
            break
    return list(got.values())[:mx]


def trends(s):
    s.nav(CC, settle=6)
    out = []
    for per in (7, 30):
        html = s.read("(async()=>{const r=await fetch('/creative/creativeCenter/trends/hashtag?period=%d&region=US&industry=27000000000',"
                      "{credentials:'include',headers:{accept:'text/html'}});return r.ok?await r.text():''})()" % per) or ""
        m = re.search(r'<script[^>]*id="__MODERN_ROUTER_DATA__"[^>]*>([\s\S]*?)</script>', html)
        if not m:
            continue
        qs = []
        def walk(o):
            if isinstance(o, dict):
                qs.extend(o.get("queries") if isinstance(o.get("queries"), list) else [])
                for v in o.values(): walk(v)
            elif isinstance(o, list):
                for v in o: walk(v)
        walk(json.loads(m[1]))
        q = next((q for q in qs if isinstance(q, dict) and (q.get("queryKey") or [])[:2] == ["popular", "hashtags"]), None)
        for pg in ((q or {}).get("state") or {}).get("data", {}).get("pages") or []:
            for h in pg.get("data") or []:
                out.append({k: v for k, v in h.items() if not re.search(r"creators?$", k, re.I)} | {"_period_days": per})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tags", nargs="*"); ap.add_argument("--max", type=int, default=200)
    ap.add_argument("--no-trends", action="store_true"); ap.add_argument("--profile", default="tiktok-scout"); ap.add_argument("--seat", default="scout")
    a = ap.parse_args()
    res = {"trends": [], "videos": {}, "errors": []}
    with Live(a.profile, seat=a.seat, ttl_min=240) as s:
        if not a.no_trends:
            try:
                res["trends"] = trends(s)
                if not res["trends"]: res["errors"].append("trends: no rows on the Creative Center page")
            except Exception as e:
                res["errors"].append("trends: " + str(e)[:200])
        for t in a.tags:
            try:
                res["videos"][t] = collect(s, t, a.max)
                if not res["videos"][t]: res["errors"].append(t + ": 0 items")
            except Exception as e:
                res["errors"].append("%s: %s" % (t, str(e)[:200]))
            print("%s: %d" % (t, len(res["videos"].get(t, []))), file=sys.stderr, flush=True)
    json.dump(res, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
