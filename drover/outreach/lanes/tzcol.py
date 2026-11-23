# tzcol.py <rows.tsv>: stamp each row's recipient zone as a `tz` column and hold rows whose send window is closed
# (Ben, #business 2026-10-31 18:11, via business-3: Mon-Fri 08:30-11:30 / 13:00-15:30 recipient-local, ET fallback).
# Held rows are dropped from this run and stay undone for a later one. lane.py (image 2026-10-31win) re-checks
# `tz` per row in the pod, so a window that closes mid-run stops sending. Exit 3 when no row is open now.
import sys, re, csv, os
sys.path.insert(0, '/mnt/nas/data/code/business/outreach/bin')
import sendwin as sw
import datetime
# Contact forms only (Ben accepted a0lp, #business 11-08 10:50): weekday business windows plus evenings after 16:00
# recipient-local, and weekends. Email senders keep bin/sendwin.py (weekday-only). Overnight stays closed.
FORM_WD = ((datetime.time(8, 30), datetime.time(11, 30)), (datetime.time(13, 0), datetime.time(15, 30)), (datetime.time(16, 0), datetime.time(21, 0)))
FORM_WE = ((datetime.time(9, 0), datetime.time(20, 0)),)
def form_open(z):
    t = datetime.datetime.now(datetime.timezone.utc).astimezone(z or sw.ET)
    return any(a <= t.time() < b for a, b in (FORM_WD if t.weekday() < 5 else FORM_WE))
AU = {'NSW': 'Australia/Sydney', 'ACT': 'Australia/Sydney', 'VIC': 'Australia/Melbourne', 'TAS': 'Australia/Hobart', 'QLD': 'Australia/Brisbane',
      'SA': 'Australia/Adelaide', 'NT': 'Australia/Darwin', 'WA': 'Australia/Perth'}
p = sys.argv[1]
# unibrowse 11-21: an empty or header-less rows file is an upstream crash, not a closed window (exit 3 hid it 11-12..18)
_h = open(p, encoding='utf-8').readline().rstrip('\n').split('\t')
if 'url' not in _h or 'key' not in _h:
    sys.stderr.write(f"TZCOL-ERROR: {p} has no url/key header (row builder or capskip failed upstream)\n"); print(f"TZCOL-ERROR: {p} has no url/key header"); sys.exit(2)
R = list(csv.DictReader(open(p, encoding='utf-8'), delimiter='\t', quoting=csv.QUOTE_NONE))
cols = list(R[0].keys()) if R else None   # no `tz` column: lane.py in the pod would re-gate on weekday-only windows (image 2026-11-05net2)
keep, held, src = [], {}, {}
for r in R:
    st = ''
    m = re.match(r'ots\|lib:([A-Z]{2})\d', r['key'])                 # OTS library keys carry the state
    if m: st = m[1]
    if not st: st = (r.get('region') or '').strip().upper()            # r75intl: province/state code (business-2 11-08 10:30)
    if not st: st = os.environ.get('TZCOL_STATE', '')                # lane-wide state, e.g. r48 is all CA firms
    if not st:                                                       # ci.<town>.<st>.us style hosts
        m = re.search(r'\.([a-z]{2})\.us$', sw._dom(r['url']))
        if m: st = m[1].upper()
    co = (r.get('country') or '').strip().upper()                   # r75intl rows carry country + region
    if co == 'AU' and st in AU: z = __import__('zoneinfo').ZoneInfo(AU[st])   # sendwin has no AU states
    else: z = sw.zone(st, co, r['url']) if st else sw.zone_of(r['url'], country=co)
    tz = getattr(z, 'key', None) or 'America/New_York'
    src[('state' if st else 'lookup' if z else 'ET-fallback')] = src.get('state' if st else 'lookup' if z else 'ET-fallback', 0) + 1
    if form_open(z): keep.append(r)
    else: held[tz] = held.get(tz, 0) + 1
if cols:
    with open(p, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, cols, delimiter='\t', lineterminator='\n', quoting=csv.QUOTE_NONE, quotechar=None); w.writeheader(); w.writerows(keep)
sys.stderr.write(f"tzcol: {len(keep)} open, {sum(held.values())} held {held}; zone source {src}\n")
sys.exit(0 if keep else 3)
