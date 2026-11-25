# post.py: lcf results -> landedcost-sent.tsv (variant=form; Ben 11-25). Only a submitted form is contact; everything else is a SKIP row.
import json, sys, time
d = time.strftime('%Y-%m-%d'); log = open(sys.argv[2], 'a'); done = open('/mnt/nas/data/code/business/outreach/landedcost-sent.tsv', 'a')
w = set(open(sys.argv[3]).read().split('\n')) if __import__('os').path.exists(sys.argv[3]) else set(); ws = open(sys.argv[3], 'a')
for l in open(sys.argv[1]):
    if not l.strip() or l in w or l.strip() in w: continue
    r = json.loads(l); w.add(l.strip()); ws.write(l.strip() + '\n'); _, dom, u = r['key'].split('|', 2); st = r['status']; n = r['note']
    x = st if st in ('submitted', 'noform') else 'blocked' if 'captcha' in n else 'failed:' + st
    log.write(f"{d}\tlcf Pushbuild Landed Cost form\t{dom}\thello@pushbuild.com\t{x}\t{u}\n")
    done.write(f"{d}\t{dom}\t{u}\thello@pushbuild.com\tform\t{'form:submitted' if x == 'submitted' else 'SKIP form:' + x}\n")
    print(dom, '|', x, '|', n[:160])
