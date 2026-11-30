# rows.py <outreach dir>: Landed Cost contact-form rows (Ben #freelance-apps 11-25 17:06, freelance/a0lh). A store gets its
# /pages/contact form only when it has no usable email: no address in the leads, or its email was skipped (landedcost-sent.tsv
# SKIP row). Text A-C and subjects are the approved email text (a0wg), read from bin/landedcost_send.py so the two never drift.
# MAX rows per run; blocked rows (captcha, never solved) do not count as contact.
import csv, glob, os, re, sys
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
formed = set(fl) - retry  # one more run for a solver-capacity block (post.py, thread-business-2 11-30)
seen, n, out = set(), 0, []
print("url\taddress\tfirst\tlast\tkey\ttown\tsubject\tmessage")
for f in sorted(glob.glob(f"{P}/leads/landedcost-stores-*.csv")):  # all files (business-2 11-29: the 11-29 file is email-only; [-1:] dropped the 521 older form rows)
    for r in csv.DictReader(open(f, errors="replace")):
        d = (r.get("domain") or "").strip().lower()
        if not d or d in seen or d in emailed or d in formed: continue
        if EM.search(r.get("emails") or "") and d not in skipped: continue  # email still queued: that goes first
        seen.add(d)
        org = " ".join((r.get("name") or d).split())
        m = "Hi there,\\n\\n" + TXT[n % 3] + "\\n\\nSam, Pushbuild"
        out.append("\t".join([f"https://{d}/pages/contact", "hello@pushbuild.com", "Sam", "Ortiz", f"lcf|{d}|https://{d}/pages/contact", org, SUBJ[n % 2], m]))
        if d in retry: out.insert(0, out.pop())  # re-queued rows go first so this run reaches them
        n += 1
        if n >= MAX: break
    if n >= MAX: break
print("\n".join(out))
