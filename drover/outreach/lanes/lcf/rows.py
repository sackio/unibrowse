# rows.py <outreach dir>: Landed Cost contact-form rows (Ben #freelance-apps 11-25 17:06, freelance/a0lh). A store gets its
# /pages/contact form only when it has no usable email: no address in the leads, or its email was skipped (landedcost-sent.tsv
# SKIP row). Text A-C and subjects are the approved email text (a0wg), read from bin/landedcost_send.py so the two never drift.
# MAX rows per run; blocked rows (captcha, never solved) do not count as contact.
import csv, datetime, glob, os, re, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor
O = sys.argv[1]; P = os.path.dirname(O); MAX = 600  # 25->600 all rows (freelance.apps 11-29, Ben #freelance-apps 13:39); O = outreach/data (listing url); bin, leads, sent log live in its parent
src = open(f"{P}/bin/landedcost_send.py").read()
ns = {"__file__": f"{P}/bin/landedcost_send.py"}
exec("import pathlib\nD = pathlib.Path(__file__).resolve().parent.parent\n" + src[src.index("LF ="):src.index("def published")], ns)
if not os.path.exists(f"{P}/data/landedcost-listing.url"): sys.exit("ROWS-BUILD-FAILED: no listing url")
TXT, SUBJ = ns["TXT"], ns["SUBJ"]
EM = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
log = [l.split("\t") for l in open(f"{P}/landedcost-sent.tsv").read().splitlines()[1:] if l.count("\t") >= 5]
emailed = {l[1] for l in log if not l[5].startswith("SKIP") and l[4] != "form"}
skipped = {l[1] for l in log if l[5].startswith("SKIP") and l[4] != "form" and l[5][5:] not in ns["CATCH"]}  # pre-a0lh catch-all skips go back to email
fl = [l[1] for l in log if l[4] == "form"]
retry = {x for x in fl if fl.count(x) == 1 and any(l[1] == x and l[4] == "form" and l[5] == "SKIP form:blocked-retry" for l in log)}
formed = set(fl) - retry
nfr = {x for x in set(fl) if fl.count(x) == 1 and all(l[5] == "SKIP form:noform" for l in log if l[1] == x and l[4] == "form")}  # ONE re-probe: a 2nd noform row ends it (12-03: 53/110 noform were 2nd-4th tries) - {l.split("\t")[0] for l in (open(f"{P}/data/lcf-noform.tsv").read().splitlines() if os.path.exists(f"{P}/data/lcf-noform.tsv") else [])}
formed -= nfr  # noform at /pages/contact only: one re-probe of the other paths (12-01); kept only if a form is found elsewhere  # one more run for a solver-capacity block (post.py, thread-business-2 11-30)
# Contact-page precheck (freelance-12 12-01: 97/116 noform; most stores 404 on /pages/contact). Probe the usual Shopify paths and keep
# the first that serves a contact form; 403/429/timeouts stay "unknown" and go to the browser at /pages/contact. A store with no form
# on any path is cached in data/lcf-noform.tsv for 30 days so it is not re-probed or re-queued.
PATHS = ["/pages/contact", "/pages/contact-us", "/contact", "/pages/contact-1"]
FORM = re.compile(r'form_type"? value="contact"|contact\[email\]|id="ContactForm|class="contact-form', re.I)
NF = f"{P}/data/lcf-noform.tsv"
cut = str(datetime.date.today() - datetime.timedelta(days=30))
nof = {l.split("\t")[0] for l in (open(NF).read().splitlines() if os.path.exists(NF) else []) if l.count("\t") and l.split("\t")[1] >= cut}
def probe(d, fu=""):
    unknown = False
    fp = re.sub(r"^https?://[^/]+", "", fu or "")
    for pth in ([fp] if fp.startswith("/") and fp not in PATHS else []) + PATHS:
        try:
            q = urllib.request.Request(f"https://{d}{pth}", headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"})
            with urllib.request.urlopen(q, timeout=8) as r:
                if FORM.search(r.read(600000).decode("utf-8", "replace")): return f"https://{d}{pth}"
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429, 503): unknown = True
        except Exception: unknown = True
    return f"?https://{d}/pages/contact" if unknown else None  # "?" = unconfirmed (blocked/rate-limited probe): never cached
cands, seen = [], set()
print("url\taddress\tfirst\tlast\tkey\ttown\tsubject\tmessage")
for f in sorted(glob.glob(f"{P}/leads/landedcost-stores-*.csv")):  # all files (business-2 11-29: the 11-29 file is email-only; [-1:] dropped the 521 older form rows)
    for r in csv.DictReader(open(f, errors="replace")):
        d = (r.get("domain") or "").strip().lower()
        if not d or d in seen or d in emailed or d in formed or d in nof: continue
        if EM.search(r.get("emails") or "") and d not in skipped: continue  # email still queued: that goes first
        seen.add(d); cands.append((d, " ".join((r.get("name") or d).split()), r.get("form_url") or ""))
        if len(cands) >= MAX * 2: break
    if len(cands) >= MAX * 2: break
n, out, miss = 0, [], []
with ThreadPoolExecutor(32) as ex:
    for (d, org, _), url in zip(cands, ex.map(lambda c: probe(c[0], c[2]), cands)):
        if n >= MAX: break
        if d in nfr and url.lstrip("?") in {l[2] for l in log if l[1] == d and l[4] == "form"}: url = None  # re-probe found the same page the browser already graded noform
        if not url: miss.append(d); continue
        if url[0] == "?":
            if d in nfr: continue  # unconfirmed re-probe: skip this run, do not cache
            url = url[1:]
        m = "Hi there,\\n\\n" + TXT[n % 3] + "\\n\\nSam, Pushbuild"
        out.append("\t".join([url, "hello@pushbuild.com", "Sam", "Ortiz", f"lcf|{d}|{url}", org, SUBJ[n % 2], m]))
        if d in retry: out.insert(0, out.pop())  # re-queued rows go first so this run reaches them
        n += 1
if miss:
    with open(NF, "a") as fh: fh.write("".join(f"{d}\t{datetime.date.today()}\n" for d in miss))
print(f"lcf precheck: {len(cands)} probed-pool, {n} rows, {len(miss)} no contact form", file=sys.stderr)
print("\n".join(out))
