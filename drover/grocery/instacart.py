#!/usr/bin/env python3
"""Sale items from chains whose own site is an Instacart storefront (ALDI, Price Chopper), per region's in-store shop.

The storefront serves Instacart's persisted GraphQL (CollectionProducts for the "sales" collection,
then Items for prices). A ZIP's Instacart shop collection lists delivery, pickup and "instore"
shops; the instore shop carries shelf prices (delivery is marked up), so it is used and the files
are not "online". A loyalty-card price (Price Chopper AdvantEdge) shows as priceString with the
shelf price in viewSection.priceString; that becomes `regular`.

Two Drover runs (profile `grocery`, same-origin fetches): the first resolves every pricetracker
region to its instore shop and that store's coordinates (ShopCollectionScoped +
GetRetailerLocationAddress), the second fetches each distinct shop within REACH_MI once.
zoneId does not change results (measured 2026-11-14, Chicago, zones 810 and 1). Hashes change
when Instacart redeploys; a run that writes nothing means re-reading them from the sales page's
network requests. An eval step has 30 s and one uncaught eval ends the whole Drover run (a top-level const
re-declared by the next eval was one), so
work is batched to fit and every fetch swallows its own failure (3 tries, then {}).
"""
import json, os, re, subprocess, sys, tempfile
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from common import REGIONS, item, miles, slug, write, REACH_MI

CHAINS = {"ALDI": ("https://www.aldi.us/store/aldi/storefront", "aldi"),
          "Price Chopper": ("https://shop.pricechopper.com/store/price-chopper-ny/storefront", "price-chopper-ny")}
ZONE = "810"
H = {"CP": "a80d1ffe6d0ff08306e1416c2ac26efb04e6f1a06cce2c9f84b8a26757f85553",
     "IT": "08669bc38e2fa5abb9f4f3cd69451bdecb4fbbe019ba5745e2d5d3edf6c4503f",
     "SC": "f20693c3c551f0e0fbdcac9b2ca7aa6db50f9224a39967ba5ac767bb2b598f85",
     "LOC": "b80a5ef08c6fe88df0b9a2e78a099dd6141345b213df0f9f517803674b6eee94"}
SHOTS = "/mnt/nas/data/.secrets/drover-profiles/grocery-shots"
DROVER = "/mnt/nas/data/code/drover/drover/flows/drover"
RESOLVE_BATCH, FETCH_BATCH = 6, 1

G = """const H=%s,g=async(op,v,h)=>{const u='/graphql?operationName='+op+'&variables='+encodeURIComponent(JSON.stringify(v))
+'&extensions='+encodeURIComponent(JSON.stringify({persistedQuery:{version:1,sha256Hash:H[h]}}));
for(let a=0;a<3;a++){try{const r=await fetch(u);if(r.ok)return await r.json()}catch(e){}await new Promise(s=>setTimeout(s,1500))}return {}};""" % json.dumps(H)

RESOLVE = "(async()=>{" + G + """const out={};await Promise.all(%(regions)s.map(async([z,la,lo])=>{
const r=await g('ShopCollectionScoped',{retailerSlug:%(retailer)s,postalCode:z,coordinates:{latitude:la,longitude:lo},addressId:null,
allowCanonicalFallback:true},'SC');const s=(r.data?.shopCollection?.shops||[]).find(s=>s.serviceType==='instore');if(!s)return;
const l=await g('GetRetailerLocationAddress',{id:s.retailerLocationId},'LOC');const c=l.data?.retailerLocation?.coordinates;
if(c)out[z]=[s.id,c.latitude,c.longitude]}));return JSON.stringify(out)})()"""

FETCH = "(async()=>{" + G + """const out={};await Promise.all(%(shops)s.map(async([shop,zip])=>{
const r=await g('CollectionProducts',{shopId:shop,postalCode:zip,zoneId:%(zone)s,slug:'dynamic_collection-sales',filters:[],first:1000,
showDebugInfo:false,ignoreAvailability:false},'CP');
const ids=[...new Set(JSON.stringify(r).match(/items_\\d+-\\d+/g)||[])],b=[],rows=[];for(let i=0;i<ids.length;i+=30)b.push(ids.slice(i,i+30));
for(const it of await Promise.all(b.map(x=>g('Items',{ids:x,shopId:shop,zoneId:%(zone)s,postalCode:zip},'IT')))){
for(const x of it.data?.items||[]){const c=x.price?.viewSection?.itemCard||{};
rows.push({name:x.name,brand:x.brandName,size:x.size,price:c.priceString,full:c.plainFullPriceString,unit:c.pricingUnitString,
reg:x.price?.viewSection?.priceString,url:x.evergreenUrl,img:x.viewSection?.itemImage?.url})}}
out[shop]=rows}));return JSON.stringify(out)})()"""


def money(s):
    m = re.search(r"\$(\d+(?:\.\d+)?)", s or "")
    return float(m.group(1)) if m else None


def drover(steps, timeout):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(steps, f)
    r = subprocess.run([DROVER, "run", "grocery", "--seat", "grocery-cron", "--steps", f.name, "--timeout", str(timeout)],
                       capture_output=True, text=True, check=True)
    os.remove(f.name)
    errs = [l.strip()[:160] for l in r.stdout.splitlines() if " error " in l]
    if errs:
        print(f"{len(errs)} step errors, first: {errs[0]}")


def shots(prefix):
    """Merge every <prefix>-*.json the last run wrote, then delete them."""
    out = {}
    for n in sorted(os.listdir(SHOTS)):
        if n.startswith(prefix + "-") and n.endswith(".json"):
            try:
                out.update(json.load(open(f"{SHOTS}/{n}")))
            except ValueError:
                print(f"{n}: unreadable")
            os.remove(f"{SHOTS}/{n}")
    return out


def batches(xs, n):
    return [xs[i:i + n] for i in range(0, len(xs), n)]


def main():
    regions = [[r["zip"], r["lat"], r["lon"]] for r in REGIONS]
    for chain in CHAINS:
        shots(f"ic-{slug(chain)}")  # clear anything a failed run left
    st = []
    for chain, (home, retailer) in CHAINS.items():
        st += [{"do": "nav", "url": home}, {"do": "wait", "seconds": 6}]
        for i, b in enumerate(batches(regions, RESOLVE_BATCH)):
            st.append({"do": "eval", "write": f"/out/ic-{slug(chain)}-res-{i}.json",
                       "js": RESOLVE % {"regions": json.dumps(b), "retailer": json.dumps(retailer)}})
    drover(st, 3000)

    plan, st = {}, []
    for chain, (home, retailer) in CHAINS.items():
        found = shots(f"ic-{slug(chain)}-res")
        reach = {z: s for z, (s, la, lo) in found.items()
                 if miles(la, lo, *next((r[1], r[2]) for r in regions if r[0] == z)) <= REACH_MI}
        plan[chain] = reach
        shops = sorted({(s, z) for z, s in reach.items()}, key=lambda x: x[0])
        uniq = list({s: [s, z] for s, z in shops}.values())
        print(f"{chain}: {len(found)} regions resolved, {len(reach)} within {REACH_MI} mi, {len(uniq)} shops")
        st += [{"do": "nav", "url": home}, {"do": "wait", "seconds": 6}]
        for i, b in enumerate(batches(uniq, FETCH_BATCH)):
            st.append({"do": "eval", "write": f"/out/ic-{slug(chain)}-items-{i}.json",
                       "js": FETCH % {"shops": json.dumps(b), "zone": json.dumps(ZONE)}})
    drover(st, 3000)

    for chain, (home, _) in CHAINS.items():
        rows = shots(f"ic-{slug(chain)}-items")
        for z, shop in plan[chain].items():
            if shop in rows:
                write(chain, z, shop, convert(home, rows[shop]))
            else:
                print(f"{chain} {z}: shop {shop} not fetched")


def convert(home, rows):
    items, base = [], home.rsplit("/", 1)[0]
    for r in rows:
        price, full, reg = money(r.get("price")), money(r.get("full")), money(r.get("reg"))
        if not full and reg and price and reg > price:  # Price Chopper: card price vs shelf price
            full = reg
        lb = "/lb" in (r.get("price") or "") or (r.get("unit") or "").strip().lower() in ("per lb", "lb")
        items.append(item(r["name"], price, brand=(r.get("brand") or "").title() or None, unit="lb" if lb else "ea",
                          size=r.get("size"), regular=full, sale=bool(full and price and price < full),
                          url=f"{base}/products/{r['url']}" if r.get("url") else None, img=r.get("img")))
    return items


if __name__ == "__main__":
    main()
