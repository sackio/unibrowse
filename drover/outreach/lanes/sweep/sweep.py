# sweep.py: read-only forum sweep in the VPN browser; appends up to 5 new 0-reply how-to questions per site to the leads CSV
import sys,time,json,csv,re,datetime
exec(open('/mnt/nas/data/code/drover/drover/outreach/lanes/r90/probe.py').read().split('JS=')[0])
OUT='/mnt/nas/data/code/business/outreach/leads/community-questions-browser.csv'
seen={r['url'] for r in csv.DictReader(open(OUT))}
cut=(datetime.datetime.utcnow()-datetime.timedelta(hours=48)).strftime('%Y-%m-%dT%H')
T='629459580'
RJS=r"""(async()=>{const m=new Map();const f=()=>document.querySelectorAll('shreddit-post').forEach(x=>m.set(x.getAttribute('permalink'),[x.getAttribute('post-title'),'https://www.reddit.com'+x.getAttribute('permalink'),x.getAttribute('created-timestamp')||'',+x.getAttribute('comment-count'),((x.querySelector('[slot=text-body]')||{}).textContent||'').replace(/\s+/g,' ').trim().slice(0,400),((x.querySelector('shreddit-post-flair')||{}).textContent||'').trim()]));f();for(let i=0;i<8;i++){window.scrollBy(0,1400);await new Promise(r=>setTimeout(r,900));f()}return JSON.stringify([...m.values()])})()"""
HOW=re.compile(r'\?|how|help|can i|anyone|best way|issue|problem|error|not working|setup|set up|integrat|automat|form|webhook',re.I)
PROMO=re.compile(r'i built|i made|launch|check out|my (app|tool|saas)|hiring|for hire|\[for hire\]|giveaway|promo',re.I)
rows=[]
def ev(js): 
    t=call('browser_evaluate',{'expression':js,'tabTarget':T})
    try: return json.loads(t)
    except Exception: return t
for sub in ['n8n','woocommerce','shopify','smallbusiness','Flipping','BStock']:
    try:
        call('browser_navigate',{'url':f'https://www.reddit.com/r/{sub}/new/','tabTarget':T}); time.sleep(6)
        r=ev(RJS); P=json.loads(r) if isinstance(r,str) else r
    except Exception as e: print('BLOCK',sub,str(e)[:80]); continue
    if not P: print('EMPTY',sub, str(ev("document.title"))[:60]); continue
    n=0
    for title,url,ts,cc,body,flair in P:
        if url in seen or ts[:13]<cut or cc>2 or PROMO.search(title+' '+flair): continue
        if sub in ('Flipping','BStock'):
            if not (re.search(r'worth|pallet|lot',title,re.I) and re.search(r'manifest',title+' '+body,re.I)): continue
        elif not HOW.search(title): continue
        rows.append([f'reddit.com/r/{sub}',title.replace(',',' ')[:200],url,ts[:10],3]); seen.add(url); n+=1
        if n>=5: break
    print(sub,len(P),'->',n)
with open(OUT,'a',newline='') as f: csv.writer(f).writerows(rows)
print('appended',len(rows))
