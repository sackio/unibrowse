# sweep2.py: read-only forum sweep in a drover live session (US VPN); appends <=5 new 0-reply how-to questions per site
import sys, json, time, csv, re, datetime
sys.path.insert(0, "/mnt/nas/data/code/drover/drover/flows")
from live import Live
OUT = '/mnt/nas/data/code/business/outreach/leads/community-questions-browser.csv'
seen = {r['url'] for r in csv.DictReader(open(OUT))}
now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None); cut = (now - datetime.timedelta(hours=48)).strftime('%Y-%m-%dT%H')
HOW = re.compile(r'\?|how|help|can i|anyone|best way|issue|problem|error|not working|setup|set up|integrat|automat|form|webhook|trigger|sync', re.I)
PROMO = re.compile(r'i built|i made|launch|check out|my (app|tool|saas)|hiring|for hire|giveaway|promo|what.s the trickiest|share your', re.I)
RJS_OLDREDDIT_NEEDS_LOGIN = r"""JSON.stringify([...document.querySelectorAll('div.thing[data-permalink]')].map(x=>[(x.querySelector('a.title')||{}).textContent||'','https://www.reddit.com'+x.dataset.permalink,new Date(+x.dataset.timestamp).toISOString(),+(x.dataset.commentsCount||0),'',(x.querySelector('.linkflairlabel')||{}).textContent||'']))"""
RJS = r"""(async()=>{const m=new Map();const f=()=>document.querySelectorAll('shreddit-post').forEach(x=>m.set(x.getAttribute('permalink'),[x.getAttribute('post-title'),'https://www.reddit.com'+x.getAttribute('permalink'),x.getAttribute('created-timestamp')||'',+x.getAttribute('comment-count'),((x.querySelector('[slot=text-body]')||{}).textContent||'').replace(/\s+/g,' ').trim().slice(0,400),((x.querySelector('shreddit-post-flair')||{}).textContent||'').trim()]));f();for(let i=0;i<8;i++){window.scrollBy(0,1400);await new Promise(r=>setTimeout(r,900));f()}return JSON.stringify([...m.values()])})()"""
# inSided topic list: each topic row carries its reply count and a <time datetime>
IJS = r"""(()=>{const out=[];const S=new Set();document.querySelectorAll('a[href]').forEach(a=>{const h=a.href;if(!/-\d{4,}$/.test(h.split('?')[0])||S.has(h)||a.innerText.trim().length<12)return;let c=a;for(let i=0;i<6&&c.parentElement;i++){c=c.parentElement;if(/repl|comment|answer/i.test(c.innerText)||c.querySelector('time'))break}if(!c)return;S.add(h);const t=c.querySelector('time');const rm=(c.innerText.match(/(\d+)\s*(repl|comment|answer)/i)||[])[1];out.push([a.innerText.trim().split('\n')[0],h,t?t.getAttribute('datetime')||'':'',rm===undefined?-1:+rm,/best answer|solved|answered/i.test(c.innerText)?1:0])});return JSON.stringify(out)})()"""
rows, report = [], []
def take(site, items, how=True, extra=None):
    n = 0
    for title, url, ts, cc, solved in items:
        if url in seen or (ts and ts[:13] < cut) or cc != 0 or solved or PROMO.search(title): continue
        if how and not HOW.search(title): continue
        if extra and not extra(title): continue
        rows.append([site, title.replace(',', ' ')[:200], url, (ts or '')[:10], 3]); seen.add(url); n += 1
        if n >= 5: break
    report.append(f"{site}:{len(items)}->{n}")
with Live("aff-pushbuild", "thread-unibrowse-2", "us-vpn", ttl_min=40) as s:
    for site, u in [("community.airtable.com", "https://community.airtable.com/"), ("community.zapier.com", "https://community.zapier.com/")]:
        try:
            s.nav(u, settle=6); it = json.loads(s.read(IJS) or "[]"); take(site, it)
        except Exception as e: report.append(f"{site}:BLOCK {str(e)[:60]}")
    try:
        s.nav("https://community.webflow.com/ask-answer", settle=8)
        report.append("webflow-dump:" + str(s.read(r"""[...document.querySelectorAll('a[href]')].filter(a=>a.innerText.trim().length>20).slice(0,12).map(a=>a.innerText.trim().slice(0,60)+'|'+a.getAttribute('href').slice(0,70)).join(' ;; ')"""))[:900])
    except Exception as e: report.append(f"webflow:BLOCK {str(e)[:60]}")
# Reddit: plain JSON over a FRESH US VPN exit each run (business-2 11-11: the browser lane read 0 posts two runs running);
# www first, old.reddit.com fallback. The lease is released at the end.
import subprocess, urllib.request
# DROPPED 11-11: a fresh exit got 403 Blocked from both www and old.reddit JSON (business-2: then drop Reddit). Re-add subs to re-enable.
SUBS = []  # was ['n8n', 'woocommerce', 'shopify', 'smallbusiness', 'Flipping', 'BStock']
lp = subprocess.CompletedProcess([], 1, '', '') if not SUBS else subprocess.run(['vpn-proxy', 'lease', 'us', '10'], capture_output=True, text=True, env={**__import__('os').environ, 'VPN_FRESH': '1'})
LID = (re.search(r'lease ([0-9a-f]{8})', lp.stderr) or [None, None])[1]
op = urllib.request.build_opener(urllib.request.ProxyHandler({'http': lp.stdout.strip(), 'https': lp.stdout.strip()})) if lp.returncode == 0 else None
if SUBS and not op: report.append(f"reddit:NO-EXIT rc={lp.returncode}")
def rj(sub):
    err = ''
    for host in ('www.reddit.com', 'old.reddit.com'):
        try:
            r = op.open(urllib.request.Request(f'https://{host}/r/{sub}/new.json?limit=50', headers={'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36', 'Accept': 'application/json'}), timeout=25)
            return [[d['title'], 'https://www.reddit.com' + d['permalink'], datetime.datetime.fromtimestamp(d['created_utc'], datetime.UTC).strftime('%Y-%m-%dT%H:%M:%S'), d['num_comments'], (d.get('selftext') or '')[:400], d.get('link_flair_text') or ''] for d in (c['data'] for c in json.load(r)['data']['children'])]
        except Exception as e: err += f"{host}:{str(e)[:40]} "
    raise RuntimeError(err)
for sub in (SUBS if op else []):
        try:
            P = rj(sub)
            items = [[t, u, ts, cc, 0] for t, u, ts, cc, body, flair in P if not PROMO.search(flair or '')]
            if sub in ('Flipping', 'BStock'):
                B = {u: body for t, u, ts, cc, body, flair in P}
                items = [[t, u, ts, min(cc, 0) if cc <= 2 else cc, 0] for t, u, ts, cc, _ in items]
                take(f'reddit.com/r/{sub}', items, how=False, extra=lambda t: re.search(r'worth|pallet|lot', t, re.I) and True)
                rows[:] = [r for r in rows if not r[0].endswith(sub) or re.search('manifest', r[1] + ' ' + B.get(r[2], ''), re.I)]
            else:
                take(f'reddit.com/r/{sub}', [[t, u, ts, 0 if cc <= 2 else cc, 0] for t, u, ts, cc, _ in items])
        except Exception as e: report.append(f"r/{sub}:BLOCK {str(e)[:60]}")
if LID: subprocess.run(['vpn-proxy', 'release', LID], capture_output=True)
with open(OUT, 'a', newline='') as f: csv.writer(f).writerows(rows)
print("appended", len(rows)); print("\n".join(report))
