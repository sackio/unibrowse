import json, sys, time
d = time.strftime('%Y-%m-%d'); log = open(sys.argv[2], 'a'); done = open('/mnt/nas/data/code/business/outreach/data/wwsf-forms-done.tsv', 'a')
w = set(open(sys.argv[3]).read().split('\n')) if __import__('os').path.exists(sys.argv[3]) else set(); ws = open(sys.argv[3], 'a')
for l in open(sys.argv[1]):
    if not l.strip() or l in w or l.strip() in w: continue
    r = json.loads(l); w.add(l.strip()); ws.write(l.strip() + '\n'); _, org, u = r['key'].split('|', 2); st = r['status']; n = r['note']
    x = (st if st in ('submitted', 'noform') else 'failed:timeout-typing' if 'row wall' in n
         else 'failed:message-field-too-short' if 'reads back' in n else 'failed:no-confirmation-may-have-sent'
         if 'no confirmation' in n else 'failed:required-field-not-sent' if 'required' in n
         else 'failed:no-confirmation-may-have-sent' if st == 'unsure' or 'may have submitted' in n else 'blocked' if 'captcha' in n else 'failed:' + st)
    log.write(f"{d}\twwsf whereweserved vet-org partner contact-form pitch\t{(u.split('/')[2] if '//' in u else u.split('@')[-1])}\thello@inklingbook.com\t{x}\t{u}\n")
    done.write(f"{d}\t{org}\t{x}\t{n[:160].replace(chr(9), " ").replace(chr(10), " ")}\n")
    print(org, '|', x, '|', n[:160])
