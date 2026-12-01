# rows.py <outreach dir>: IFTA free-beta contact-form rows (Ben #business-outreach 11-21 10:07, freelance ask aj5,
# text approved thread-business-2/a12). 1 per org, hot=1 first, bodies A/B/C rotated per audience, signed "Sam, Pushbuild".
import csv, glob, os, sys
O = sys.argv[1]
T = {"bookkeepers": [
    "Saw you work with trucking clients. The 4Q IFTA return is due Jan 31, and our tool does most of it from Xero: it reads the fuel bills already there, takes miles from the ELD export, and gives the return by state with surcharges. We're looking for a few firms to try it free for 3 months. Read-only Xero access: https://iftaapp.pushbuild.com",
    "Quick one for firms with trucking clients on Xero. Pushbuild IFTA builds the quarterly fuel tax return from the fuel bills in Xero plus the client's ELD mileage CSV, every state, surcharges included. Free for 3 months for beta firms (normally $15/mo per fleet): https://iftaapp.pushbuild.com",
    "If IFTA season means pulling fuel receipts out of Xero by hand, this could save you a few hours in January. Connect a client's Xero (read-only), upload their ELD miles, and you get the 4Q return by state. Free for 3 months: https://iftaapp.pushbuild.com"],
    "fleets": [
    "If your books are in Xero, this could take most of the work out of the 4Q IFTA return due Jan 31. It reads your fuel bills from Xero, takes miles from your ELD CSV and lays out the return by state, surcharges included. Free for 3 months while we're in beta (normally $15/mo, any fleet size): https://iftaapp.pushbuild.com",
    "We built an IFTA tool for small fleets on Xero and need a few to run it on their 4Q return. Connect Xero (read-only), upload the ELD miles file, get the return by state. Free for 3 months: https://iftaapp.pushbuild.com",
    "Short note from Pushbuild. Our IFTA app turns the fuel bills in your Xero account and your ELD mileage into the quarterly return, every state, surcharges included. Beta users get 3 months free: https://iftaapp.pushbuild.com"]}
SUBJ = {"bookkeepers": "IFTA returns from Xero for your trucking clients", "fleets": "your 4Q IFTA return from Xero"}  # fleets subject: Ben-approved (business/a0vu)


def dom(u):
    d = (u.split("/")[2].lower() if "//" in u else u.lower()).split(":")[0]
    return d[4:] if d.startswith("www.") else d


skip = set()
for f in (f"{O}/data/ifta-sent.tsv", f"{O}/data/ifta-forms-done.tsv"):
    if os.path.exists(f):
        skip |= {l.split("\t")[1].strip().lower() for l in open(f) if "\t" in l}
rows = []
for f in sorted(glob.glob(f"{O}/leads/ifta-*.csv")):
    fb = os.path.basename(f)
    fleet_file = "fleets" in fb or "carriers" in fb
    for r in csv.DictReader(open(f)):
        aud = "fleets" if fleet_file or (r.get("kind") or "").strip().lower() in ("trucking", "carrier", "fleet") else "bookkeepers"  # ifta-news leads are fleets (kind=trucking)
        u = (r.get("form_url") or "").strip()
        if u.startswith("http"):
            rows.append((r.get("hot") != "1", aud, r, u))
rows.sort(key=lambda x: x[0])
seen, n = set(), {"bookkeepers": 0, "fleets": 0}
print("url\taddress\tfirst\tlast\tkey\ttown\tsubject\tmessage")
for _, aud, r, u in rows:
    d = dom(u)
    org = " ".join((r.get("org") or d).split())
    if d in skip or org.lower() in skip or d in seen:
        continue
    seen.add(d)
    m = T[aud][n[aud] % 3] + "\\n\\nSam, Pushbuild"
    n[aud] += 1
    print("\t".join([u, "hello@pushbuild.com", "Sam", "Ortiz", f"ifta|{d}|{u}", org, SUBJ[aud], m]))
