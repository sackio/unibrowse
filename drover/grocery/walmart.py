#!/usr/bin/env python3
"""Walmart grocery Rollbacks at each pricetracker region's nearest Walmart (thread-pricetracker-5 2026-11-17).

walmart.com refuses plain HTTP (307 to a block page), so this runs in a Drover browser (serve mode,
throwaway profile). Store per region: the store-finder page for the region ZIP (25 mi) lists stores
nearest first; "Make this my store" on the first one sets the assortmentStoreId cookie, and every
same-origin fetch after that is priced for that store (measured 2026-11-17: stores 2903 -> 3520).
A ?stores= URL param and a script-set cookie do NOT change the store; the store-finder GraphQL
replayed outside the app returns 429. Items: the Food category filtered to Rollback, PAGES pages of
~50, each page's __NEXT_DATA__ reduced in the page to compact rows.
"""
import json, os, re, subprocess, sys, tempfile, time, urllib.request
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from common import REGIONS, REACH_MI, item, write

IMAGE = "192.168.1.168:32000/drover/worker:2026-11-14nc"
PORT, DISPLAY = 8795, ":185"
PAGES = 10
BROWSE = "/browse/food/976759?facet=special_offers%3ARollback&page="

ROWS = """(async()=>{const r=await fetch(%s,{credentials:'include'});const t=await r.text();
const m=t.match(/<script id="__NEXT_DATA__"[^>]*>([\\s\\S]*?)<\\/script>/);if(!m)return {status:r.status};
const d=JSON.parse(m[1]),sr=d.props.pageProps.initialData.searchResult;const rows=[];
for(const st of sr.itemStacks||[])for(const i of st.items||[]){if(!i.usItemId)continue;const p={};
for(const l of i.priceInfo?.priceDetails?.priceLines||[]){p[l.lineType]=Object.fromEntries((l.values||[]).map(v=>[v.key,v.value]))}
rows.push({name:i.name,brand:i.brand||null,url:i.canonicalUrl,img:i.imageInfo?.thumbnailUrl,unit:i.salesUnitType,p})}
const s=(t.match(/"assortmentStoreId":"?(\\d+)/)||t.match(/"storeId":"?([1-9]\\d*)/)||[])[1];
return {status:r.status,store:s,max:sr.paginationV2?.maxPage,rows}})()"""

FIRST = """(()=>{const b=[...document.querySelectorAll('button')].find(b=>b.innerText.trim()=='Make this my store');
if(!b)return null;let p=b;for(let i=0;i<4&&!/#\\d+/.test(p.innerText);i++)p=p.parentElement;
const t=p.innerText,id=(t.match(/#(\\d+)/)||[])[1],mi=(t.match(/([\\d.]+) miles? away/)||[])[1];
b.setAttribute('data-x','mine');return [id,mi?parseFloat(mi):null]})()"""


def op(**c):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}", json.dumps(c).encode(), method="POST")
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read() or b"{}")


def ev(expr):
    return op(op="eval", expr=expr).get("value")


def store_cookie():
    return re.search(r"(?:^|; )assortmentStoreId=(\d+)", ev("document.cookie") or "")


def pin(zip_):
    """Make the nearest Walmart to zip_ this browser's store -> (store id, miles) or None."""
    op(op="navigate", url=f"https://www.walmart.com/store-finder?location={zip_}&distance={REACH_MI}", settle=6)
    first = ev(FIRST)
    if not first or not first[0] or (first[1] or 0) > REACH_MI:
        return None
    op(op="act", do="click", sel="[data-x=mine]")
    for _ in range(10):
        time.sleep(1)
        c = store_cookie()
        if c and c.group(1) == first[0]:
            return first
    raise RuntimeError(f"{zip_}: store {first[0]} did not take (cookie {c and c.group(1)})")


def money(v):
    m = re.search(r"(\d+(?:\.\d+)?)", v or "")
    return float(m.group(1)) if m else None


def convert(r):
    p = r["p"]
    price = money((p.get("DISCOUNTED_PRICE") or p.get("CURRENT_PRICE") or {}).get("PRICE"))
    if not price or "OPTIONS_RANGE" in p:          # a variant range has no single shelf price
        return None
    regular = money((p.get("COMPARISON") or {}).get("WAS_PRICE"))
    unit = "ea"
    if "SOLD_BY_WEIGHT" in p and r["unit"] != "EACH_WEIGHT":   # EACH_WEIGHT is priced per piece (est.)
        per = re.match(r"\$(\d+(?:\.\d+)?)/lb", (p.get("UNIT_PRICE") or {}).get("UNIT_PRICE", ""))
        if per:
            price, unit, regular = float(per.group(1)), "lb", None
    return item(r["name"], round(price, 2), brand=r["brand"], unit=unit, regular=regular,
                sale=bool(regular and price < regular), url="https://www.walmart.com" + (r["url"] or "").split("?")[0],
                img=(r["img"] or "").split("?")[0] or None)


def fetch(store):
    out, seen = [], set()
    for page in range(1, PAGES + 1):
        res = ev(ROWS % json.dumps(BROWSE + str(page))) or {}
        if res.get("store") != store:
            raise RuntimeError(f"page {page}: priced for store {res.get('store')}, expected {store} (status {res.get('status')})")
        for r in res.get("rows", []):
            it = convert(r)
            if it and it["url"] not in seen:
                seen.add(it["url"])
                out.append(it)
        if page >= (res.get("max") or 0):
            break
    return out


def main():
    only = set(sys.argv[1:])           # optional ZIPs, for a trial run
    prof = tempfile.mkdtemp(prefix="walmart-")
    os.chmod(prof, 0o777)
    name = f"grocery-walmart-{os.getpid()}"
    subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "--network", "host", "--memory", "2g",
                    "--shm-size=512m", "--security-opt", "seccomp=unconfined", "-e", "DROVER_PROFILE=/prof",
                    "-e", f"DROVER_DISPLAY={DISPLAY}", "-v", f"{prof}:/prof", IMAGE, "serve", "--port", str(PORT)],
                   check=True, capture_output=True)
    cache, fails = {}, 0
    try:
        time.sleep(12)
        op(op="navigate", url="https://www.walmart.com/", settle=5)
        for r in REGIONS:
            if only and r["zip"] not in only:
                continue
            try:
                s = pin(r["zip"])
                if not s:
                    continue
                if s[0] not in cache:
                    cache[s[0]] = fetch(s[0])
                write("Walmart", r["zip"], s[0], cache[s[0]])
            except Exception as e:                                # noqa: BLE001  one region must not stop the rest
                fails += 1
                print(f"Walmart {r['zip']} FAILED {type(e).__name__}: {e}"[:300], flush=True)
                if fails >= 10 and not cache:
                    raise SystemExit("Walmart: 10 failures and nothing fetched, stopping")
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        subprocess.run(["rm", "-rf", prof])


if __name__ == "__main__":
    main()
