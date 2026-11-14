#!/usr/bin/env python3
"""Sale items from chains whose own site is an Instacart storefront (ALDI, Price Chopper), per ZIP's in-store shop.

The storefront serves Instacart's persisted GraphQL (CollectionProducts for the "sales" collection,
then Items for prices). Each ZIP's Instacart shop collection lists delivery, pickup and
"instore" shops; the instore shop carries shelf prices (delivery is marked up), so it is used
and the files are not "online". A loyalty-card price (Price Chopper AdvantEdge) shows as
priceString with the shelf price in viewSection.priceString; that becomes `regular`. Runs inside a Drover browser (profile `grocery`), same-origin.
Shop ids: ShopCollectionScoped per ZIP, 2026-11-14; a ZIP whose nearest store is over ~25
miles away is left out (Price Chopper 02360: Milford, 40 mi). Hashes change when Instacart redeploys;
a run that writes nothing means re-reading them from the sales page's network requests.
"""
import json, os, re, subprocess, sys, tempfile
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from common import item, slug, write

CHAINS = {
    "ALDI": ("https://www.aldi.us/store/aldi/storefront",
             {"02118": "515002", "01852": "515449", "01608": "516885", "01103": "516429", "02360": "515411"}),
    # nearest stores: Marlborough (02118 24 mi, 01852 22 mi), Worcester, Windsor CT (01103 16 mi)
    "Price Chopper": ("https://shop.pricechopper.com/store/price-chopper-ny/storefront",
                      {"02118": "597670", "01852": "597670", "01608": "597706", "01103": "598058"}),
}
ZONE = "810"
CP = "a80d1ffe6d0ff08306e1416c2ac26efb04e6f1a06cce2c9f84b8a26757f85553"
IT = "08669bc38e2fa5abb9f4f3cd69451bdecb4fbbe019ba5745e2d5d3edf6c4503f"
SHOTS = "/mnt/nas/data/.secrets/drover-profiles/grocery-shots"
DROVER = "/mnt/nas/data/code/drover/drover/flows/drover"

JS = """(async()=>{const g=async(op,v,h)=>{const u='/graphql?operationName='+op+'&variables='+encodeURIComponent(JSON.stringify(v))
+'&extensions='+encodeURIComponent(JSON.stringify({persistedQuery:{version:1,sha256Hash:h}}));return (await fetch(u)).json()};
const shop=%(shop)s,zip=%(zip)s,zone=%(zone)s;
const r=await g('CollectionProducts',{shopId:shop,postalCode:zip,zoneId:zone,slug:'dynamic_collection-sales',filters:[],first:1000,
showDebugInfo:false,ignoreAvailability:false},%(cp)s);
const ids=[...new Set(JSON.stringify(r).match(/items_\\d+-\\d+/g)||[])],out=[];
const batches=[];for(let i=0;i<ids.length;i+=30)batches.push(ids.slice(i,i+30));
const res=await Promise.all(batches.map(b=>g('Items',{ids:b,shopId:shop,zoneId:zone,postalCode:zip},%(it)s)));
for(const it of res){for(const x of it.data?.items||[]){const c=x.price?.viewSection?.itemCard||{};
out.push({name:x.name,brand:x.brandName,size:x.size,price:c.priceString,full:c.plainFullPriceString,unit:c.pricingUnitString,badge:x.price?.viewSection?.badge?.offerLabelString,reg:x.price?.viewSection?.priceString,loy:c.loyaltyProgramLabelString,
url:x.evergreenUrl,img:x.viewSection?.itemImage?.url})}}
return JSON.stringify(out)})()"""


def money(s):
    m = re.search(r"\$(\d+(?:\.\d+)?)", s or "")
    return float(m.group(1)) if m else None


def steps():
    st = []
    for chain, (home, shops) in CHAINS.items():
        st += [{"do": "nav", "url": home}, {"do": "wait", "seconds": 6}]
        for z, shop in shops.items():
            js = JS % {k: json.dumps(v) for k, v in dict(shop=shop, zip=z, zone=ZONE, cp=CP, it=IT).items()}
            st.append({"do": "eval", "as": f"{slug(chain)}{z}", "write": f"/out/{slug(chain)}-{z}.json", "js": js})
    return st


def main():
    for chain, (home, shops) in CHAINS.items():
        for z in shops:
            try:
                os.remove(f"{SHOTS}/{slug(chain)}-{z}.json")
            except FileNotFoundError:
                pass
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(steps(), f)
    subprocess.run([DROVER, "run", "grocery", "--seat", "grocery-cron", "--steps", f.name, "--timeout", "600"],
                   stdout=subprocess.DEVNULL, check=True)
    os.remove(f.name)
    for chain, (home, shops) in CHAINS.items():
        for z, shop in shops.items():
            convert(chain, home, z, shop)


def convert(chain, home, z, shop):
    try:
        rows = json.load(open(f"{SHOTS}/{slug(chain)}-{z}.json"))
    except (FileNotFoundError, ValueError):
        print(f"{chain} {z}: no data")
        return
    items, base = [], home.rsplit("/", 1)[0]
    for r in rows:
        price, full, reg = money(r.get("price")), money(r.get("full")), money(r.get("reg"))
        if not full and reg and price and reg > price:  # Price Chopper: card price vs shelf price
            full = reg
        lb = "/lb" in (r.get("price") or "") or (r.get("unit") or "").strip().lower() in ("per lb", "lb")
        items.append(item(r["name"], price, brand=(r.get("brand") or "").title() or None, unit="lb" if lb else "ea",
                          size=r.get("size"), regular=full, sale=bool(full and price and price < full),
                          url=f"{base}/products/{r['url']}" if r.get("url") else None, img=r.get("img")))
    write(chain, z, shop, items)


if __name__ == "__main__":
    main()
