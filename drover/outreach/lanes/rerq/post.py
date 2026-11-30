# rerq post.py: drover results -> status column of re-records-portal.tsv (thread-business-2 11-30 ASSIGN; filed:<ref> | needs-signup | no-form | fee-declined;
# anything else leaves the queue as blocked:/unsure: so it is never re-filed blind). Also appends rerq-done.tsv (the 25/weekday count).
import fcntl, json, os, re, sys, time
d = time.strftime('%Y-%m-%d'); O = '/mnt/nas/data/code/business/outreach/data'; SRC = f'{O}/re-records-portal.tsv'
log = open(sys.argv[2], 'a'); w = set(open(sys.argv[3]).read().split('\n')) if os.path.exists(sys.argv[3]) else set(); ws = open(sys.argv[3], 'a')
upd = {}
for l in open(sys.argv[1]):
    if not l.strip() or l.strip() in w: continue
    r = json.loads(l); w.add(l.strip()); ws.write(l.strip() + '\n'); _, area, u = r['key'].split('|', 2); st = r['status']; n = r['note'].replace('\t', ' ').replace('\n', ' ')
    if st == 'submitted':
        m = re.match(r'ref=([^|]*)\|', n); x = f"filed:{m.group(1)}" if m and m.group(1) else f"filed:{d} (no ref shown; rerq drover)"
    elif st in ('needs-signup', 'fee-declined'): x = f"{st} (rerq {d}: {n[:80]})"
    elif st == 'noform': x = f"no-form (rerq {d}: {n[:80]})"
    elif st == 'unsure' or 'no confirmation' in n or 'may-have-sent' in st: x = f"unsure: pressed submit, no confirmation (rerq {d}); do not re-file blind"
    else: x = f"blocked:{st} (rerq {d}: {n[:80]})"
    upd[(area, u)] = x
    log.write(f"{d}\trerq Returned Equity records request\t{(u.split('/')[2] if '//' in u else u)}\thello@returnedequity.com\t{x.split(' ')[0]}\t{u}\n")
    open(f'{O}/rerq-done.tsv', 'a').write(f"{d}\t{area}\t{x}\n")
    print(area, '|', st, '|', x[:160])
if upd:
    with open(SRC + '.lock', 'w') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        L = open(SRC).read().split('\n'); h = L[0].split('\t')
        ia, ip, ist = h.index('area'), h.index('portal'), h.index('status')
        for j in range(1, len(L)):
            r = L[j].split('\t')
            if len(r) > ist and (r[ia], r[ip].strip()) in upd and r[ist] == 'queued': r[ist] = upd.pop((r[ia], r[ip].strip())); L[j] = '\t'.join(r)
        open(SRC + '.new', 'w').write('\n'.join(L)); os.chmod(SRC + '.new', 0o644)
        os.replace(SRC + '.new', SRC)
