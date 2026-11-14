#!/usr/bin/env python3
"""Wegmans Shoppers Club deals from wegmans.com's own Algolia index (public search key the site ships).

Per-store prices: price_inStoreLoyalty is the club price, price_inStore the regular one; a
"Buy 2 for $13.00" loyalty discount is divided to a per-item price. Weighted items are priced
per lb from the unit-price string. Algolia pages stop at 1000 hits, so the store's deals are
fetched per top-level category (split again by sub-category when one is over 1000).
Every pricetracker region gets its nearest open Wegmans (site's /api/stores) within REACH_MI.
"""
import datetime, json, re, sys, urllib.parse, urllib.request
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from common import REGIONS, item, multi, nearest, write

URL = "https://QGPPR19V8V-dsn.algolia.net/1/indexes/*/queries"
HDR = {"X-Algolia-Application-Id": "QGPPR19V8V", "X-Algolia-API-Key": "9a10b1401634e9a6e55161c3a60c200d",
       "Content-Type": "application/json"}
ATTRS = ("productName,consumerBrandName,packSize,price_inStore,price_inStoreLoyalty,loyaltyInstoreDiscount,"
         "isSoldByWeight,slug,images,objectID")


def query(params):
    body = json.dumps({"requests": [{"indexName": "products", "params": params}]}).encode()
    return json.load(urllib.request.urlopen(urllib.request.Request(URL, body, HDR), timeout=30))["results"][0]


def esc(s):
    return '"' + s.replace('"', '\\"') + '"'


def hits(base, facet=None, value=None):
    """Every hit for base AND facet:value, paged."""
    f = base + (f" AND {facet}:{esc(value)}" if facet else "")
    out, page = [], 0
    while True:
        r = query(f"query=&hitsPerPage=1000&page={page}&filters={urllib.parse.quote(f)}&attributesToRetrieve={ATTRS}")
        out += r["hits"]
        page += 1
        if page >= r["nbPages"]:
            return out


def fetch(store):
    base = f"storeNumber:{store} AND isLoyalty:true AND isSoldAtStore:true"
    seen, out = set(), []
    lvl0 = query(f"query=&hitsPerPage=0&filters={urllib.parse.quote(base)}&facets=[\"categories.lvl0\"]&maxValuesPerFacet=100")
    for c0, n0 in lvl0["facets"].get("categories.lvl0", {}).items():
        groups = [("categories.lvl0", c0)]
        if n0 > 1000:
            f0 = base + f" AND categories.lvl0:{esc(c0)}"
            sub = query(f"query=&hitsPerPage=0&filters={urllib.parse.quote(f0)}&facets=[\"categories.lvl1\"]&maxValuesPerFacet=200")
            groups = [("categories.lvl1", c1) for c1 in sub["facets"].get("categories.lvl1", {})]
        for fac, v in groups:
            for h in hits(base, fac, v):
                if h["objectID"] not in seen:
                    seen.add(h["objectID"])
                    out.append(h)
    return out


def per_lb(p):
    m = re.match(r"\$(\d+(?:\.\d+)?)/lb", (p or {}).get("unitPrice", ""))
    return float(m.group(1)) if m else None


def convert(h):
    reg, club = h.get("price_inStore") or {}, h.get("price_inStoreLoyalty") or {}
    disc = (h.get("loyaltyInstoreDiscount") or [{}])[0]
    each, mtext = multi(disc.get("name"))
    if h.get("isSoldByWeight"):
        unit, regular, price = "lb", per_lb(reg), per_lb(club) or per_lb(reg)
    else:
        unit, regular, price = "ea", reg.get("amount"), club.get("amount") or each or reg.get("amount")
    if not price:
        return None
    exp = disc.get("expiryDate")
    valid_to = exp[:10] if exp and exp[:10] < (datetime.date.today() + datetime.timedelta(days=60)).isoformat() else None
    return item(h["productName"], round(price, 2), brand=h.get("consumerBrandName") or None, unit=unit,
                size=h.get("packSize"), regular=regular, sale=bool(regular and price < regular) or bool(mtext),
                multi=mtext, valid_to=valid_to, url=f"https://www.wegmans.com/shop/product/{h['slug']}",
                img=(h.get("images") or [None])[0])


def stores():
    req = urllib.request.Request("https://www.wegmans.com/api/stores", headers={"User-Agent": "Mozilla/5.0 Chrome/131"})
    return [(s["storeNumber"], s["latitude"], s["longitude"]) for s in json.load(urllib.request.urlopen(req, timeout=30))
            if s.get("openState") == "Open" and s.get("latitude")]


def main():
    all_stores, cache = stores(), {}
    for r in REGIONS:
        n = nearest(all_stores, r["lat"], r["lon"])
        if not n:
            continue
        if n[0] not in cache:
            cache[n[0]] = [i for i in map(convert, fetch(n[0])) if i]
        write("Wegmans", r["zip"], n[0], cache[n[0]])


if __name__ == "__main__":
    main()
