#!/usr/bin/env python3
"""Whole Foods weekly sales from each store's own sales-flyer page (__NEXT_DATA__ promotions).

price = the sale price, else the Prime member price (then "prime": true); a percent-off promo
with no price is skipped. Every pricetracker region gets its nearest store within REACH_MI. The store
list (id + geocode) comes from the 561 pages in the stores sitemap, cached in CACHE for a week
(thread-pricetracker-5 2026-11-17; was 5 hand-picked ZIPs).
"""
import concurrent.futures, json, os, re, sys, time, urllib.request
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from common import REGIONS, item, multi, nearest, write

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "wholefoods-stores.json")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def money(s):
    """'$2.49/lb' -> (2.49, 'lb'); '2 for $5' -> (2.5, 'ea'); else (None, None)."""
    s = (s or "").strip()
    each, _ = multi(s)
    if each:
        return each, "ea"
    m = re.search(r"\$\s*(\d+(?:\.\d+)?)", s) or re.search(r"(\d+)\s*¢", s)
    if not m:
        return None, None
    v = float(m.group(1)) / (100 if "¢" in m.group(0) else 1)
    return round(v, 2), "lb" if re.search(r"/\s*lb|\blb\b", s, re.I) else "ea"


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30).read().decode()


def store_page(url):
    try:
        h = get(url)
    except Exception:                                   # noqa: BLE001  a dead store page drops that store only
        return None
    sid = re.search(r"store-id=(\d+)", h)
    geo = re.search(r'"geocode":\{"latitude":(-?[\d.]+),"longitude":(-?[\d.]+)', h)
    return (sid.group(1), float(geo.group(1)), float(geo.group(2))) if sid and geo else None


def stores():
    if os.path.exists(CACHE) and time.time() - os.path.getmtime(CACHE) < 7 * 86400:
        return [tuple(s) for s in json.load(open(CACHE))]
    urls = re.findall(r"<loc>([^<]+/stores/[^<]+)</loc>", get("https://www.wholefoodsmarket.com/sitemap/sitemap-stores.xml"))
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        found = [s for s in ex.map(store_page, urls) if s]
    if len(found) < len(urls) // 2:
        raise SystemExit(f"Whole Foods: only {len(found)} of {len(urls)} store pages parsed, keeping the old list")
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(sorted(set(found)), open(CACHE + ".tmp", "w"))
    os.replace(CACHE + ".tmp", CACHE)
    return sorted(set(found))


def promos(store):
    for wait in (30, 90, 0):           # the site 429s after ~110 flyers back to back (2026-11-17)
        try:
            h = get(f"https://www.wholefoodsmarket.com/sales-flyer?store-id={store}")
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 or not wait:
                raise
            time.sleep(wait)
    time.sleep(1)
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', h, re.S)
    return json.loads(m.group(1))["props"]["pageProps"]["promotions"]


def main():
    all_stores, cache = stores(), {}
    for r in REGIONS:
        n = nearest(all_stores, r["lat"], r["lon"])
        if not n:
            continue
        z, store = r["zip"], n[0]
        if store in cache:
            if cache[store]:
                write("Whole Foods", z, store, cache[store])
            continue
        items = []
        try:
            flyer = promos(store)
        except Exception as e:                          # noqa: BLE001  one store must not stop the rest
            print(f"Whole Foods {z} store {store} FAILED {type(e).__name__}: {e}"[:200], flush=True)
            if getattr(e, "code", None) == 429:         # still limited after backing off: stop, keep earlier files
                break
            continue
        for p in flyer:
            reg, runit = money(p.get("regularPrice"))
            price, unit = money(p.get("salePrice"))
            prime = price is None
            if prime:
                price, unit = money(p.get("primePrice"))
            if price is None and reg:   # "25% off" with a regular price
                pct = re.search(r"(\d+)%\s*off", (p.get("salePrice") or p.get("primePrice") or ""), re.I)
                prime = not re.search(r"\d+%", p.get("salePrice") or "")
                if pct:
                    price, unit = round(reg * (1 - int(pct.group(1)) / 100), 2), runit
            if price is None:
                continue
            it = item(p.get("productName"), price, brand=p.get("originBrandName") or None, unit=unit,
                      size=p.get("packageSize") or None, regular=reg, sale=True,
                      multi=multi(p.get("salePrice") or p.get("primePrice"))[1],
                      valid_to=(p.get("endDate") or "")[:10] or None,
                      url=f"https://www.wholefoodsmarket.com/sales-flyer?store-id={store}", img=p.get("productImage"))
            if prime:
                it["prime"] = True
            items.append(it)
        cache[store] = items
        if items:
            write("Whole Foods", z, store, items)


if __name__ == "__main__":
    main()
