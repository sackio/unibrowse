"""Shared output for the grocery adapters (pricetracker contract, a0ph 2026-11-12).

One file per chain+ZIP at pricetracker/data/grocery/<chain-slug>-<zip>.json, written
atomically. price is per item (multi-buys divided); unit "lb" only when priced per pound.
"""
import datetime, json, math, os, re

OUT = "/mnt/nas/data/code/pricetracker/data/grocery"
ZIPS = ["02118", "01852", "01608", "01103", "02360"]
# pricetracker's region centres (226, nationwide; thread-pricetracker-5 2026-11-14): {slug,name,state,zip,lat,lon}
REGIONS = json.load(open("/mnt/nas/data/code/pricetracker/app/pt/data/grocery_regions.json"))["regions"]
REACH_MI = 25  # a region whose nearest store is farther than this gets no file for that chain


def miles(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = math.sin((lat2 - lat1) * p / 2) ** 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    return 7918 * math.asin(math.sqrt(a))


def nearest(stores, lat, lon):
    """stores: [(id, lat, lon)] -> (id, miles) of the closest one within REACH_MI, else None."""
    best = min(((s, miles(lat, lon, la, lo)) for s, la, lo in stores), key=lambda x: x[1], default=None)
    return best if best and best[1] <= REACH_MI else None


def slug(chain):
    return re.sub(r"[^a-z0-9]+", "-", chain.lower().replace("'", "")).strip("-")


def multi(text):
    """'2 for $5' -> (2.5, '2 for $5'); anything else -> (None, None)."""
    m = re.search(r"(\d+)\s*(?:for|/)\s*\$\s*(\d+(?:\.\d+)?)", text or "", re.I)
    return (round(float(m.group(2)) / int(m.group(1)), 2), m.group(0)) if m else (None, None)


def item(name, price, *, brand=None, unit="ea", size=None, regular=None, sale=False, multi=None,
         valid_to=None, url=None, img=None):
    return {"name": name, "brand": brand, "price": price, "unit": unit, "size": size,
            "regular": regular, "sale": bool(sale), "multi": multi, "valid_to": valid_to,
            "url": url, "img": img}


def write(chain, zip_, store_id, items, online=False):
    items = [i for i in items if i.get("name") and isinstance(i.get("price"), (int, float)) and i["price"] > 0]
    if not items:
        raise SystemExit(f"{chain} {zip_}: 0 items, not writing")
    d = {"chain": chain, "zip": zip_, "store_id": str(store_id),
         "fetched": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "items": items}
    if online:
        d["online"] = True
    p = f"{OUT}/{slug(chain)}-{zip_}.json"
    with open(p + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(p + ".tmp", p)
    print(f"{p} {len(items)} items")
