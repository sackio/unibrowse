# post.py: lcf results -> landedcost-sent.tsv (variant=form; Ben 11-25). Only a submitted form is contact; everything else is a SKIP row.
# A submitted row carries msg_id "form:submitted|<run id>" (LCF_RUN, set by run.sh) and REPLACES a same-day
# "SKIP form:noform" row for its domain instead of appending after it (thread-business-2 11-30: a daily count read stale SKIPs).
# A row blocked by a solver capacity error (NO_SLOT / not ready) is "SKIP form:blocked-retry": rows.py re-queues a domain
# whose only form row is that, so it gets exactly one more run; a submit also replaces it (thread-business-2 11-30).
import fcntl, json, os, re, sys, time
d = time.strftime('%Y-%m-%d'); run = os.environ.get('LCF_RUN', 'unknown')
LED = '/mnt/nas/data/code/business/outreach/landedcost-sent.tsv'
log = open(sys.argv[2], 'a')
w = set(open(sys.argv[3]).read().split('\n')) if os.path.exists(sys.argv[3]) else set(); ws = open(sys.argv[3], 'a')
new, sub = [], set()
for l in open(sys.argv[1]):
    if not l.strip() or l in w or l.strip() in w: continue
    r = json.loads(l); w.add(l.strip()); ws.write(l.strip() + '\n'); _, dom, u = r['key'].split('|', 2); st = r['status']; n = r['note']
    x = st if st in ('submitted', 'noform') else 'blocked' if 'captcha' in n else 'failed:' + st
    if x == 'blocked' and re.search(r'NO_SLOT|not ready after|broker unreachable', n): x = 'blocked-retry'
    log.write(f"{d}\tlcf Pushbuild Landed Cost form\t{dom}\thello@pushbuild.com\t{x}\t{u}\n")
    new.append(f"{d}\t{dom}\t{u}\thello@pushbuild.com\tform\t{'form:submitted|' + run if x == 'submitted' else 'SKIP form:' + x}\n")
    if x == 'submitted': sub.add(dom)
    print(dom, '|', x, '|', n[:160])
if new:
    with open(LED + '.lock', 'w') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        old = open(LED).readlines() if sub else []
        if sub and any(l.split('\t')[1] in sub and (l.startswith(d + '\t') and l.rstrip('\n').endswith('\tSKIP form:noform') or l.rstrip('\n').endswith('\tSKIP form:blocked-retry')) for l in old):
            keep = [l for l in old if not (l.split('\t')[1] in sub and (l.startswith(d + '\t') and l.rstrip('\n').endswith('\tSKIP form:noform') or l.rstrip('\n').endswith('\tSKIP form:blocked-retry')))]
            with open(LED + '.new', 'w') as f: f.writelines(keep + new)
            os.replace(LED + '.new', LED)
        else:
            with open(LED, 'a') as f: f.writelines(new)
