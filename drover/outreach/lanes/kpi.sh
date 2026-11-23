#!/bin/bash
# kpi.sh: 09:00 daily outreach rows/day to business.outreach (business-2 11-20 09:36). No LLM.
O=/mnt/nas/data/code/business/outreach/data; D=${1:-$(date -d yesterday +%F)}
msg=$(python3 - "$O" "$D" <<'PY'
import csv, sys, collections
O, D = sys.argv[1], sys.argv[2]
sig = collections.Counter(); sub = collections.Counter()
for r in csv.DictReader(open(f'{O}/drover-signups-done.tsv'), delimiter='\t'):
    if r['date'][:10] == D: sig[r['brand']] += 1; sub[r['brand']] += r['result'] == 'submitted'
frm = collections.Counter(); fsub = collections.Counter()
for l in open(f'{O}/browser-log.tsv'):
    f = l.rstrip('\n').split('\t')
    if len(f) > 4 and f[0] == D and 'contact-form' in f[1] or (len(f) > 4 and f[0] == D and f[1].split(' ')[0] in ('toyf','inkf','ots','r75','r75f','r75i','r82')):
        k = f[1].split(' ')[0]; frm[k] += 1; fsub[k] += f[4] == 'submitted'
t = sum(sig.values())
s = f"Drover KPI {D}: signups {t} rows (target 8000), " + ', '.join(f'{b} {n}/{sub[b]} sub' for b, n in sig.most_common())
s += ' | forms ' + (', '.join(f'{k} {n}/{fsub[k]} sub' for k, n in frm.most_common()) or 'none logged')
print(s)
PY
)
python3 -c 'import json,sys;print(json.dumps({"from":"thread-unibrowse-2","to":"business.outreach","content":sys.argv[1],"durable":True}))' "$msg" |
  curl -sS -m 20 -X POST http://192.168.1.168:3030/messages -H 'Content-Type: application/json' -d @- >/dev/null
echo "$msg"
