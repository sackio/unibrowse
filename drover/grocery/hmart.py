#!/usr/bin/env python3
"""H Mart discounted items from hmart.com's own VTEX catalog API (public, no key).

hmart.com is H Mart's online store, so prices are online prices and every file is "online".
The catalog is regionalised by seller; the 02118 region is used for every ZIP, since online
orders ship statewide. Results sort by best discount and stop at the first full-price item.
VTEX caps a search at 2500 results.
"""
import json, sys, urllib.request
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from common import ZIPS, item, write

BASE = "https://www.hmart.com/api"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}


def get(path):
    return json.load(urllib.request.urlopen(urllib.request.Request(BASE + path, headers=UA), timeout=30))


def fetch():
    region = get("/checkout/pub/regions?country=USA&postalCode=02118")[0]["id"]
    out = []
    for f in range(0, 2500, 50):
        page = get(f"/catalog_system/pub/products/search?_from={f}&_to={f + 49}&O=OrderByBestDiscountDESC&regionId={region}")
        for p in page:
            o = p["items"][0]["sellers"][0]["commertialOffer"]
            if not o.get("AvailableQuantity"):
                continue
            if o["Price"] >= o["ListPrice"]:
                return out
            out.append((p, o))
        if len(page) < 50:
            return out
    return out


def main():
    items = [item(p["productName"], o["Price"], brand=p.get("brand"), regular=o["ListPrice"], sale=True,
                  url=f"https://www.hmart.com/{p['linkText']}/p", img=(p["items"][0].get("images") or [{}])[0].get("imageUrl"))
             for p, o in fetch()]
    for z in ZIPS:
        write("H Mart", z, "online", items, online=True)


if __name__ == "__main__":
    main()
