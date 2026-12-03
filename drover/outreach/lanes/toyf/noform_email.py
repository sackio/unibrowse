# noform_email.py [YYYY-MM-DD]: toyf rows graded noform whose OWN contact page prints an email address -> toy email lane
# (thread-business-2 12-03 12:09: leads/toy-<aud>-drover-<date>.csv, name,site,email,kind; aud teams|poker|petloss only;
# toy_send.py globs leads/toy-<aud>-*.csv and runs each address through verify.check; texts A-C already cover these).
# Zero-LLM: one GET of the graded contact page through a US lease; mailto: links first, then plain text.
import csv, os, re, subprocess, sys, time, urllib.request
B = "/mnt/nas/data/code/business/outreach"; day = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y-%m-%d")
SUBJ = {"teams": "player cards for ", "poker": "a deck with your face on it", "petloss": "a keepsake for families after a pet dies"}
EM = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
BAD = re.compile(r"\.(png|jpe?g|gif|webp|svg)$|sentry|wixpress|example\.|domain\.com|email\.com|yourname|@2x|godaddy|squarespace|wordpress", re.I)
FREE = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "aol.com", "icloud.com", "live.com", "msn.com", "comcast.net", "att.net", "verizon.net", "sbcglobal.net", "ymail.com", "me.com", "protonmail.com"}
nf = {l.split("\t")[1] for l in open(f"{B}/data/toyf-forms-done.tsv") if l.startswith(day + "\t") and l.split("\t")[2] == "noform"}
if not nf: sys.exit(0)
src = {r["org"]: r for r in csv.DictReader(open(f"{B}/data/toy-forms.tsv"), delimiter="\t") if r["org"] in nf}
px = subprocess.run(["vpn-proxy", "lease", "us", "10"], capture_output=True, text=True, env={**os.environ, "LEASE_HOLDER": "thread-unibrowse-2"}).stdout.strip()
op = urllib.request.build_opener(urllib.request.ProxyHandler({"http": px, "https": px} if px else {}))
out = {}
for org, r in src.items():
    aud = next((a for a, s in SUBJ.items() if r["subject"].startswith(s)), None)
    if not aud: continue
    try: h = op.open(urllib.request.Request(r["form_url"], headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124 Safari/537.36"}), timeout=20).read(1500000).decode("utf-8", "replace")
    except Exception: continue
    ms = [m for m in re.findall(r'mailto:([^"\'?>\s]+)', h, re.I) + EM.findall(re.sub(r"(?s)<script.*?</script>", "", h)) if EM.fullmatch(m) and not BAD.search(m)]
    dom = org.split(":", 1)[-1]
    ms = [m for m in ms if m.split("@")[1].lower() in FREE or m.split("@")[1].lower().removeprefix("www.").endswith(dom.removeprefix("www."))]  # own domain or freemail only (business-2 12-03 12:10)
    if not ms: continue
    name = r["subject"][len(SUBJ["teams"]):] if aud == "teams" else dom
    out.setdefault(aud, []).append({"name": name, "site": f"https://{dom}", "email": ms[0].lower(), "kind": aud})
for aud, rows in out.items():
    f = f"{B}/leads/toy-{aud}-drover-{day}.csv"; have = {r["email"] for r in csv.DictReader(open(f))} if os.path.exists(f) else set()
    with open(f, "a", newline="") as fh:
        w = csv.DictWriter(fh, ["name", "site", "email", "kind"])
        if not have: w.writeheader()
        for r in rows:
            if r["email"] not in have: have.add(r["email"]); w.writerow(r)
print("noform->email:", {a: len(v) for a, v in out.items()}, "of", len(nf))
