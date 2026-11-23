# nosolicit.py rows.tsv proxy log: before any browser touches a row, drop
#  - 'nosolicit': the form page states no solicitations / unsolicited / marketing (Ben business/a0lg, legal condition 1)
#  - 'named': form_url is a person's email, or the form asks for a named person (business-2 11-08 10:28, Ben a0lk, UK)
# Each dropped row is appended to the CASL done log (url+date+result, never rewritten) and browser-log.
import csv, re, sys, time, html, os, requests
p, proxy, logp = sys.argv[1:4]
DONE = os.environ.get('NS_DONE', '/mnt/nas/data/code/business/outreach/data/r75intl-forms-done.tsv')
LABEL = os.environ.get('NS_LABEL', 'r75intl Pushbuild contact-form note (CA/AU/GB)'); FROM = os.environ.get('NS_FROM', 'hello@pushbuild.com')
NO = re.compile(r"no\s+(un)?solicit|not\s+accept\w*\s+(any\s+)?(un)?solicit|no\s+unsolicited"
                r"|no\s+(sales|marketing)\s+(pitches|inquiries|enquiries|messages|calls|solicitations)|no\s+marketing"
                r"|unsolicited\s+(\w+\s+){0,3}(are|is|will)\s+not", re.I)
NAMED = re.compile(r"(person|staff\s+member|employee|individual)\s+(you\s+)?(wish|want|would\s+like)\s+to\s+(contact|reach|message)"
                   r"|select\s+(a\s+)?(staff\s+member|recipient|person|contact\s+person)", re.I)
EMAIL = re.compile(r"(mailto:)?[^@/\s]+@[^@/\s]+\.[a-z]{2,}", re.I)
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'

def why_skip(u):
    if EMAIL.fullmatch(u.split('://')[-1]): return 'named'
    try:
        t = requests.get(u, proxies={'http': proxy, 'https': proxy}, timeout=25, headers={'User-Agent': UA}).text
        t = html.unescape(re.sub(r'<script.*?</script>|<style.*?</style>|<[^>]+>', ' ', t, flags=re.S | re.I))
    except Exception:
        return ''  # unreadable here: finding no statement is not proof there is none
    return 'nosolicit' if NO.search(t) else 'named' if NAMED.search(t) else ''

R = list(csv.DictReader(open(p, encoding='utf-8'), delimiter='\t', quoting=csv.QUOTE_NONE))
d = time.strftime('%Y-%m-%d'); keep = []; n = 0
with open(DONE, 'a') as done, open(logp, 'a') as log:
    for r in R:
        u = r['url'].strip(); why = why_skip(u)
        if not why: keep.append(r); continue
        org = r['key'].split('|', 2)[1]; host = u.split('/')[2] if '//' in u else u.split('@')[-1]; n += 1
        done.write(f"{d}\t{org}\t{u}\t{why}\n")
        log.write(f"{d}\t{LABEL}\t{host}\t{FROM}\t{why}\t{u}\n")
        print(org, '|', why)
if R:
    with open(p, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, list(R[0].keys()), delimiter='\t', lineterminator='\n', quoting=csv.QUOTE_NONE, quotechar=None)
        w.writeheader(); w.writerows(keep)
sys.stderr.write(f"nosolicit/named: {n} skipped, {len(keep)} kept\n")
