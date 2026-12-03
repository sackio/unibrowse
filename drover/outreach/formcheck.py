#!/usr/bin/env python3
"""Zero-LLM signup-form check of a domain's home page, in drover-formcheck.tsv's columns.

Same rule as smbdb/requests/drover_formcheck.py (a <form> with an email input, no textarea/password,
subscribe wording = has_form 1), plus the evidence Drover's "no-signup-form" note cannot give:
HTTP status, bot walls, and JS-only newsletter vendors. One GET of / per domain (robots.txt honoured).

  formcheck.py queue  [--brands pb,re,ink] [--limit N]   check unchecked pickable signup rows, append each to formcheck.tsv as it finishes
  formcheck.py split  YYYY-MM-DD                          re-check that day's signup noform domains, print the split

Egress: $PROXY (e.g. a `vpn-proxy lease us` URL, passed by env, never argv); unset = direct.
(business-2 12-03 09:01: refill queued crawl rows unchecked since 11-30; 12-02 noform 28%.)
"""
import collections, csv, os, re, sys, time, urllib.request, urllib.robotparser
from concurrent.futures import ThreadPoolExecutor

O = "/mnt/nas/data/code/business/outreach"
OUT = os.environ.get("OUT", f"{O}/data/drover-formcheck.tsv")
UA = "smbdb-crawler/1.0 (+https://pushbuild.com; admin@pushbuild.com)"
EMAIL_IN = re.compile(r"<input[^>]+(type=[\"']?email|name=[\"'][^\"']*e-?mail|placeholder=[\"'][^\"']*e-?mail)", re.I)
KW = re.compile(r"subscri|newsletter|sign ?up|mailing list|join (our|the)|stay (in touch|updated|informed)|e-?news|get (updates|offers|deals)|notify|insider|vip|club", re.I)
WALL = re.compile(r"cf-chl|challenge-platform|just a moment\.\.\.|captcha-delivery\.com|_incapsula_|px-captcha|/akam/|access denied</title>|attention required", re.I)
VENDOR = re.compile(r"klaviyo|list-manage\.com|chimpstatic|mc\.us\d|ctctcdn|convertkit|mailerlite|omnisend|hsforms|privy|justuno|sendinblue|brevo|popupsmart|optinmonster", re.I)
TIER_A = {"Squarespace", "Wix", "Shopify", "Square Online", "Joomla"}
px = os.environ.get("PROXY")
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({"http": px, "https": px} if px else {}))


def get(u):
    try:
        r = OPEN.open(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=25)
        return r.status, r.read(2000000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try: body = e.read(200000).decode("utf-8", "replace")
        except Exception: body = ""
        return e.code, body
    except Exception:
        return None, None


def check(d):
    """-> (has_form '1'|'0'|'', evidence)."""
    rp = urllib.robotparser.RobotFileParser()
    _, rb = get(f"https://{d}/robots.txt"); rp.parse((rb or "").splitlines())
    if not rp.can_fetch(UA, f"https://{d}/"):
        return "", "robots"
    time.sleep(1.05)
    st, h = get(f"https://{d}/")
    if st is None:
        st, h = get(f"http://{d}/")
    if st is None:
        return "0", "unreachable"
    if WALL.search((h or "")[:200000]):
        return "0", f"wall-{st}"
    if st >= 400:
        return "0", f"http-{st}"
    best = ""
    for f in re.findall(r"(?is)<form\b.*?</form>", h):
        lf = f.lower()
        if re.search(r"unsubscri|comment-form|jp-carousel|notify me of (new|follow)", lf): continue
        if EMAIL_IN.search(f) and "<textarea" not in lf and 'type="password"' not in lf and "type='password'" not in lf:
            best = best or "email-form"
            if KW.search(re.sub(r"(?s)<script.*?</script>", "", f)):
                return "1", "subscribe-form"
    if best:
        return "0", best
    return "0", "vendor-js" if VENDOR.search(h) else "no-email-form"


def run(doms, brand, plat, sink=None):
    """sink(row) is called as each domain finishes, so a killed run keeps what it checked."""
    rows, held = {}, []
    with ThreadPoolExecutor(int(os.environ.get("THREADS", "24"))) as ex:
        for d, (hf, ev) in zip(doms, ex.map(check, doms)):
            p = plat.get(d, "")
            rows[d] = [d, hf, ev, p, ("A" if p in TIER_A else "B") if hf == "1" else "C" if hf == "0" else "", brand.get(d, ""), time.strftime("%F")]
            if not sink: continue
            if ev == "unreachable":  # 12-03: a dead proxy made 5.3k of 17.3k rows 'unreachable'; hold them until a reachable row proves egress works
                held.append(rows[d])
                if len(held) >= 100: print(f"ABORT: 100 unreachable in a row, egress dead; {len(held)} held rows dropped", file=sys.stderr); sys.stdout.flush(); os._exit(3)
                continue
            for r in held + [rows[d]]: sink(r)
            held = []
    for r in held: sink(r)
    return rows


def platforms(doms):
    try:
        import duckdb
        c = duckdb.connect(); c.sql("SET temp_directory='/tmp'")
        c.execute("CREATE TEMP TABLE q(domain VARCHAR)"); c.executemany("INSERT INTO q VALUES (?)", [(d,) for d in doms])
        return dict(c.sql(f"SELECT domain, any_value(coalesce(platform, '')) FROM '{O}/leads/us-crawl-forms.parquet' JOIN q USING (domain) GROUP BY 1").fetchall())
    except Exception as e:
        print("platform lookup skipped:", e, file=sys.stderr); return {}


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "queue":
        brands = set((sys.argv[sys.argv.index("--brands") + 1] if "--brands" in sys.argv else "pb,re,ink").split(","))
        lim = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 10 ** 9
        done = {l.split("\t", 1)[0] for l in open(OUT)}
        tried = {l.split("\t", 1)[0].split("|")[1] for l in open(f"{O}/data/drover-signups-lane.tsv") if l.count("|") >= 2}
        brand = {}
        for r in csv.DictReader(open(f"{O}/data/drover-signups.tsv"), delimiter="\t"):
            d = r["domain"]
            if r["brand"] in brands and d not in done and d not in tried and d not in brand:
                brand[d] = r["brand"]
        doms = list(brand)[:lim]
        plat = platforms(doms)
        with open(OUT, "a", newline="") as f:  # 12-03: rows append as checked (a run killed at 85 min lost everything)
            w = csv.writer(f, delimiter="\t")
            res = run(doms, brand, plat, sink=lambda r: (w.writerow(r), f.flush()))
        print("checked", len(doms), collections.Counter((r[5], r[1], r[2]) for r in res.values()).most_common())
    elif mode == "split":
        day = sys.argv[2]
        brand = {}
        for r in csv.reader(open(f"{O}/data/drover-signups-done.tsv"), delimiter="\t"):
            if len(r) >= 5 and r[0].startswith(day) and r[4] == "noform": brand.setdefault(r[2], r[1])
        res = run(list(brand), brand, {})
        c = collections.Counter(r[2] for r in res.values())
        for ev, n in c.most_common(): print(f"{n}\t{ev}")
        for b in sorted(set(brand.values())):
            print(b, dict(collections.Counter(r[2] for r in res.values() if r[5] == b).most_common()))
        if os.environ.get("SAVE"):
            with open(os.environ["SAVE"], "w") as f:
                csv.writer(f, delimiter="\t").writerows(res.values())
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
