#!/usr/bin/env python3
"""BJ's grocery deals from bjs.com's own Constructor.io search (public key the site ships).

Prices are club-agnostic in this feed, so every ZIP gets the same items (every ZIP has a
club nearby). price = max_price minus a "$X off" coupon when there is one; regular = max_price.
"""
import json, re, sys, urllib.request
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from common import ZIPS, item, write

API = "https://ac.cnstrc.com/browse/collection_id/grocery-deals?key=key_2i36vP8QTs3Ati4x&page={}&num_results_per_page=200"


def fetch():
    out, page = [], 1
    while True:
        r = json.load(urllib.request.urlopen(API.format(page), timeout=30))["response"]
        out += r["results"]
        if not r["results"] or len(out) >= r["total_num_results"]:
            return out
        page += 1


def main():
    items = []
    for r in fetch():
        d = r["data"]
        f = {x["name"]: x["values"][0] for x in d.get("facets", []) if x.get("values")}
        reg = f.get("max_price") or f.get("min_price")
        if not reg:
            continue
        off = re.search(r"\$(\d+(?:\.\d+)?) off", d.get("coupon") or "")
        price = round(reg - float(off.group(1)), 2) if off else reg
        items.append(item(r["value"], price, regular=reg, sale=bool(off), unit="lb" if f.get("weighted_item") == "Y" else "ea",
                          url="https://www.bjs.com" + d.get("url", ""), img=d.get("image_url")))
    for z in ZIPS:
        write("BJ's", z, "club-agnostic", items)


if __name__ == "__main__":
    main()
