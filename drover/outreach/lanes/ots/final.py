import json, sys, time, csv, collections, os
src, LOG, DONE, B = sys.argv[1:5]; d = time.strftime('%Y-%m-%d'); res = {}
for l in open(src):  # log + done rows were already written by post.py
    r = json.loads(l); _, k, u = r['key'].split('|', 2); st = r['status']; n = r['note']
    x = (st if st in ('submitted', 'noform') else 'failed:timeout-typing' if 'row wall' in n
         else 'failed:no-confirmation-may-have-sent' if 'no confirmation' in n
         else 'failed:required-field-not-sent' if 'required' in n
         else 'blocked' if 'captcha' in n else 'failed:' + st)
    res[k] = x
def wb(path):  # status onto the LATEST row per key; atomic replace
    rows = list(csv.reader(open(path), delimiter='\t')); h = rows[0]; ki, si = h.index('key'), h.index('status')
    lastidx = {r[ki]: i for i, r in enumerate(rows[1:], 1) if len(r) > si}
    for k, x in res.items():
        if k in lastidx: rows[lastidx[k]][si] = 'submitted:captcha' if x == 'submitted' else 'drover:' + x
    t = path + '.tmp'; csv.writer(open(t, 'w', newline=''), delimiter='\t', lineterminator='\n').writerows(rows); os.replace(t, path)
wb(f'{B}/contact-requests.tsv'); wb(f'{B}/data/ots-contact-forms.tsv')
c = collections.Counter(res.values()); print(len(res), dict(c))
