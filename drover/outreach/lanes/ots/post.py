# usage: post.py rows.all LOG DONE writtenfile — appends each NEW ROW line to browser-log + ots-forms-done as it lands
import json, sys, time, os
src, LOG, DONE, W = sys.argv[1:5]; d = time.strftime('%Y-%m-%d')
w = set(open(W).read().split('\n')) if os.path.exists(W) else set(); ws = open(W, 'a')
log = open(LOG, 'a'); done = open(DONE, 'a')
for l in open(src):
    l = l.strip()
    if not l or l in w: continue
    r = json.loads(l); w.add(l); ws.write(l + '\n'); _, k, u = r['key'].split('|', 2); st = r['status']; n = r['note']
    x = (st if st in ('submitted', 'noform') else 'failed:timeout-typing' if 'row wall' in n
         else 'failed:no-confirmation-may-have-sent' if 'no confirmation' in n
         else 'failed:required-field-not-sent' if 'required' in n
         else 'failed:no-confirmation-may-have-sent' if st == 'unsure' or 'may have submitted' in n else 'blocked' if 'captcha' in n else 'failed:' + st)
    log.write(f"{d}\tots town contact form\t{(u.split('/')[2] if '//' in u else u.split('@')[-1])}\t{r['address']}\t{x}\t{u}\n")
    done.write(f"{d}\t{k}\t{u}\t{x}\t{n[:160].replace(chr(9), " ").replace(chr(10), " ")}\n")
