#!/usr/bin/env python3
"""Whole Foods weekly sales from each store's own sales-flyer page (__NEXT_DATA__ promotions).

price = the sale price, else the Prime member price (then "prime": true); a percent-off promo
with no price is skipped. Store per ZIP: nearest store, from the store pages (2026-11-12).
"""
import json, re, sys, urllib.request
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from common import item, multi, write

STORES = {"02118": "10513", "01852": "10371", "01608": "10619", "01103": "10012", "02360": "10159"}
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


def promos(store):
    req = urllib.request.Request(f"https://www.wholefoodsmarket.com/sales-flyer?store-id={store}", headers={"User-Agent": UA})
    h = urllib.request.urlopen(req, timeout=30).read().decode()
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', h, re.S)
    return json.loads(m.group(1))["props"]["pageProps"]["promotions"]


def main():
    for z, store in STORES.items():
        items = []
        for p in promos(store):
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
        write("Whole Foods", z, store, items)


if __name__ == "__main__":
    main()
