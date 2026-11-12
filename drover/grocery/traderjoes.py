#!/usr/bin/env python3
"""Trader Joe's shelf prices from traderjoes.com's own GraphQL, per nearest store.

The API is Akamai-walled to scripts, so it runs inside a Drover browser (profile `grocery`):
navigate to the site, then fetch /api/graphql same-origin. TJ has no weekly ad, so every
item is sale=false. Stores: brandify locator (the site's own), nearest per ZIP, 2026-11-12.
"""
import json, os, subprocess, sys, tempfile
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from common import item, write

STORES = {"02118": "500", "01852": "507", "01608": "508", "01103": "512", "02360": "513"}
SHOTS = "/mnt/nas/data/.secrets/drover-profiles/grocery-shots"
DROVER = "/mnt/nas/data/code/drover/drover/flows/drover"
PAGE = 1000
Q = ("query{products(filter:{store_code:{eq:\"%s\"},published:{eq:\"1\"},availability:{match:\"1\"}},"
     "pageSize:%d,currentPage:%d){total_count items{sku item_title sales_size sales_uom_description "
     "retail_price primary_image url_key}}}")


def steps():
    st = [{"do": "nav", "url": "https://www.traderjoes.com/home/products/category/food-8"}, {"do": "wait", "seconds": 6}]
    for code in STORES.values():
        for pg in (1, 2, 3):
            body = json.dumps({"query": Q % (code, PAGE, pg)})
            st.append({"do": "eval", "as": f"tj{code}p{pg}", "write": f"/out/tj-{code}-{pg}.json",
                       "js": "fetch('/api/graphql',{method:'POST',headers:{'content-type':'application/json'},body:%s}).then(r=>r.text())" % json.dumps(body)})
    return st


def main():
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(steps(), f)
    subprocess.run([DROVER, "run", "grocery", "--seat", "grocery-cron", "--steps", f.name, "--timeout", "600"],
                   stdout=subprocess.DEVNULL, check=True)
    os.remove(f.name)
    for z, code in STORES.items():
        items, seen = [], set()
        for pg in (1, 2, 3):
            try:
                d = json.load(open(f"{SHOTS}/tj-{code}-{pg}.json"))["data"]["products"]
            except (FileNotFoundError, ValueError, TypeError, KeyError):
                continue
            for p in d["items"]:
                if p["sku"] in seen:
                    continue
                seen.add(p["sku"])
                try:
                    price = float(p["retail_price"])
                except (TypeError, ValueError):
                    continue
                uom = (p.get("sales_uom_description") or "").strip()
                size = f'{p["sales_size"]:g} {uom}'.strip() if isinstance(p.get("sales_size"), (int, float)) else (uom or None)
                items.append(item(p["item_title"], price, brand="Trader Joe's", size=size,
                                  unit="lb" if uom.lower() in ("lb", "per lb") and p.get("sales_size") == 1 else "ea",
                                  url=f"https://www.traderjoes.com/home/products/pdp/{p['url_key']}",
                                  img="https://www.traderjoes.com" + (p.get("primary_image") or "")))
        write("Trader Joe's", z, code, items)


if __name__ == "__main__":
    main()
