#!/usr/bin/env python3
"""BidNet Direct plan holders, read via Drover with no LLM (thread-freelance-4, 2026-12-04).

    bidnet_planholders.py --id <bidnet solicitation id>   # one bid's plan holders
    bidnet_planholders.py --mine                          # solicitations our account downloaded

Ben, #freelance-bids 2026-12-04 10:49: log the plan holders of every bid we download,
for bid-prep outreach. Profile `bidnet-pushbuild` (account bids@pushbuild.com), house IP.

stdout is one JSON object:
  --id   {id, number, title, short_title, org, closing (ISO), closing_raw, count, rows:[{org, contact, email, phone, fax, city, state,
          address, website, downloaded}]}   or   {id, number, title, short_title, org, closing, closing_raw, planholders: false}
  --mine {pages, count, rows:[{id, number, title, type, status}]}   (Reports > Requested
          Documents: every solicitation this account downloaded, newest first)
Exit codes: 0 ok; 1 run or parse failed; 2 logged out and the password login did not
get back in.

Sources, measured 2026-12-04 on B26-10 (id 10232419152, 133 holders, 6 pages):
- The solicitation page /private/solicitations/<id>/abstract has a "Plan Holders List (N)"
  tab only when the buyer enabled it (City of Warren ITB-W-2049 has none).
- The tab and its pager load GET .../abstract/docs-request?pageNumber=N, which answers
  text/javascript: $("#innerTabContent").html('<escaped HTML>'). 25 rows a page; each
  tr.mets-table-row-expander is followed by a row holding Address / Main Contact /
  Phone / Fax / Email / Website. A missing tab answers 404.
The flow clicks the tab like a person, then reads each page through that same URL with
3-6 s pauses (one Chrome, no clicks per page).

Session: BidNet's login cookies are session-only, so a restarted Chrome is signed out.
Each run ends with `dumpsession`; the cookies go to a 600 file in the profile's shots
dir and are put back with `setcookies` (persisted 12 h) at the start of the next run,
so the password is typed only when that has expired. drover caps real password
attempts at 2 per 24 h per profile. Credentials come from
/mnt/nas/data/.secrets/bidnet-pushbuild.env by env NAME; values never reach argv or logs.
"""
import argparse, json, os, pathlib, random, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _drover import run_session  # noqa: E402

PROFILE = "/mnt/nas/data/.secrets/drover-profiles/bidnet-pushbuild"
SHOTS = pathlib.Path(PROFILE + "-shots")
VAULT = "/mnt/nas/data/.secrets/bidnet-pushbuild.env"
SESSION = SHOTS / ".bn-session.json"     # dumpsession output (600)
COOKIES = SHOTS / ".bn-cookies.json"     # the cookie list setcookies reads (600)
BASE = "https://www.bidnetdirect.com"

STATE_JS = r"""(()=>{const t=document.body?document.body.innerText:'';
const lab=k=>{const L=t.split('\n').map(s=>s.trim());const i=L.indexOf(k);if(i<0)return null;for(let j=i+1;j<L.length;j++)if(L[j])return L[j];return null};
const h=[...document.querySelectorAll('h1,h2,.solicitation-title,.mets-title')].map(e=>e.innerText.trim()).find(s=>/ - /.test(s))||lab('Title');
const tab=document.querySelector('a[href*="innerTabId=docs-request"]');
return JSON.stringify({login:/^idp\./.test(location.host)||!!document.querySelector('#j_username'),url:location.href,
 title:h||null,org:lab('Owner Organization')||lab('Issuing Organization'),number:lab('Solicitation Number')||lab('Sol. Number'),closing:lab('Closing Date')||lab('Closing Date & Time')||lab('Bid Due Date'),tab:!!tab,tabText:tab?tab.innerText.replace(/\s+/g,' ').trim():null})})()"""

# Async: drover's eval awaits a promise. Reads only (GET of the pager's own URL).
PAGES_JS = r"""(async()=>{
const ID=%s, sleep=ms=>new Promise(r=>setTimeout(r,ms));
const get=async n=>{const r=await fetch('/private/solicitations/'+ID+'/abstract/docs-request?pageNumber='+n,{headers:{'X-Requested-With':'XMLHttpRequest'}});
 if(r.status==404)return {status:404};let h=await r.text();const m=h.match(/\.html\('([\s\S]*?)'\);/);
 if(m)h=JSON.parse('"'+m[1].replace(/\\'/g,"'")+'"');return {status:r.status,doc:new DOMParser().parseFromString(h,'text/html')}};
const K=['Organization Attributes','Address','Main Contact','Phone','Fax','Email','Website'];
const parse=d=>{const tb=[...d.querySelectorAll('table')].find(t=>/Main Contact/.test(t.textContent));if(!tb)return null;const out=[];
 for(const r of tb.querySelectorAll('tr.mets-table-row-expander')){const c=[...r.querySelectorAll('td')].map(x=>x.textContent.trim().replace(/\s+/g,' '));
  const L=(r.nextElementSibling?r.nextElementSibling.textContent:'').split('\n').map(x=>x.trim()).filter(Boolean);const g={};let cur=null;
  for(const x of L){if(K.includes(x)){cur=x;g[x]=[]}else if(cur)g[cur].push(x)}const f=k=>g[k]&&g[k].length?g[k].join(', '):null;
  out.push({holder_id:r.id,org:(c[0]||'').replace(/^Next /,''),contact:c[1]||null,downloaded:c[2]||null,city:c[3]||null,state:c[4]||null,
   address:f('Address'),phone:f('Phone'),fax:f('Fax'),email:f('Email'),website:f('Website')})}return out};
const first=await get(1);if(first.status==404)return JSON.stringify({planholders:false});
const rows=parse(first.doc);if(rows===null)return JSON.stringify({planholders:false,status:first.status});
const last=[...first.doc.querySelectorAll('a[href*=pageNumber]')].map(a=>+(a.getAttribute('href').match(/pageNumber=(\d+)/)||[0,1])[1]).reduce((a,b)=>Math.max(a,b),1);
const seen=new Set(rows.map(r=>r.holder_id));
for(let n=2;n<=Math.min(last,%d);n++){await sleep(3000+Math.random()*3000);const p=await get(n);const rs=p.doc?parse(p.doc):null;
 if(!rs)break;for(const r of rs)if(!seen.has(r.holder_id)){seen.add(r.holder_id);rows.push(r)}}
return JSON.stringify({planholders:true,pages:last,rows})})()"""

# --mine: Reports > Requested Documents (/private/supplier/reports/docs-requested), the
# solicitations this account downloaded, newest first, 25 a page. Same paced GET as the pager.
MINE_JS = r"""(async()=>{
const MAX=%d, sleep=ms=>new Promise(r=>setTimeout(r,ms));
const get=async n=>{const r=await fetch('/private/supplier/reports/docs-requested?pageNumber='+n);  // target=clear resets to page 1
 return new DOMParser().parseFromString(await r.text(),'text/html')};
const parse=d=>{const t=d.querySelector('table.solicitationsList');if(!t)return null;const out=[];t.querySelectorAll('script').forEach(x=>x.remove());
 for(const r of t.querySelectorAll('tr.mets-table-row-expander')){const a=r.querySelector('a[href*="/private/solicitations/"]');if(!a)continue;
  const m=a.getAttribute('href').match(/solicitations\/(\d+)/);const c=[...r.querySelectorAll('td')].map(x=>x.textContent.trim().replace(/\s+/g,' '));
  const ta=r.querySelectorAll('td')[1];const tl=ta&&(ta.querySelector('[title]')||ta);
  out.push({id:m&&m[1],number:(c[0]||'').replace(/^Next /,''),title:(tl.getAttribute&&tl.getAttribute('title'))||c[1]||null,type:c[2]||null,status:c[3]||null})}return out};
if(/^idp\./.test(location.host))return JSON.stringify({login:true});
const d1=await get(1);const rows=parse(d1);if(rows===null)return JSON.stringify({error:'no table',url:location.href});
const last=[...d1.querySelectorAll('a[href*=pageNumber]')].map(a=>+(a.getAttribute('href').match(/pageNumber=(\d+)/)||[0,1])[1]).reduce((a,b)=>Math.max(a,b),1);
const seen=new Set(rows.map(r=>r.id));
for(let n=2;n<=Math.min(last,MAX);n++){await sleep(3000+Math.random()*3000);const rs=parse(await get(n));if(!rs)break;
 for(const r of rs)if(!seen.has(r.id)){seen.add(r.id);rows.push(r)}}
return JSON.stringify({pages:last,rows})})()"""

LOGIN = [
    {"do": "nav", "url": BASE + "/private/supplier/solicitations/search"},
    {"do": "wait", "seconds": 5},
    {"do": "type", "sel": "#j_username", "env": "LOGIN"},
    {"do": "type", "sel": "#j_password", "env": "PASSWORD"},
    {"do": "click", "sel": "#loginButton"},
    {"do": "wait", "seconds": 12},
    {"do": "eval", "js": "location.host+location.pathname", "as": "after_login"},
]


def jitter(a, b):
    return {"do": "wait", "seconds": round(random.uniform(a, b), 1)}


def restore():
    if COOKIES.exists():
        return [{"do": "setcookies", "from": "/out/" + COOKIES.name}]
    return []


def save():
    return [{"do": "nav", "url": BASE + "/private/supplier/solicitations/search"}, jitter(2, 4),
            {"do": "dumpsession", "domain": "bidnetdirect.com", "write": "/out/" + SESSION.name, "optional": True}]


def keep_cookies():
    """dumpsession writes {cookies, storage}; setcookies wants the bare list."""
    try:
        cks = json.loads(SESSION.read_text()).get("cookies") or []
    except (OSError, ValueError):
        return
    finally:
        SESSION.unlink(missing_ok=True)
    if not cks:
        return
    old = os.umask(0o177)
    try:
        tmp = COOKIES.with_suffix(".tmp")
        tmp.write_text(json.dumps(cks))
        os.chmod(tmp, 0o600)
        tmp.replace(COOKIES)
    finally:
        os.umask(old)


def load_vault():
    for line in open(VAULT):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ[k.strip()] = v.split(" #")[0].strip()


def session(body, login=False):
    """Run body in one Chrome (restored cookies first; password login first if asked),
    then save the session. Returns reads."""
    steps = restore()
    if login:
        load_vault()
        steps += LOGIN
    steps += body + save()
    SHOTS.mkdir(exist_ok=True)
    r = run_session(PROFILE, steps, timeout=600, out=str(SHOTS))
    keep_cookies()
    return r.get("reads") or {}


TZ = {"EST": "-05:00", "EDT": "-04:00", "CST": "-06:00", "CDT": "-05:00", "MST": "-07:00", "MDT": "-06:00",
      "PST": "-08:00", "PDT": "-07:00", "AKST": "-09:00", "AKDT": "-08:00", "HST": "-10:00", "UTC": "+00:00", "GMT": "+00:00"}


def iso_closing(raw):
    """'12/18/2026 02:00 PM MST' -> '2026-12-18T14:00:00-07:00'; None if it does not parse."""
    import datetime, re
    m = re.match(r"\s*(\d{1,2}/\d{1,2}/\d{4})(?:\s+(\d{1,2}:\d{2})\s*([AP]M))?\s*([A-Z]{2,4})?", raw or "")
    if not m:
        return None
    d, t, ap, tz = m.groups()
    dt = datetime.datetime.strptime(d + " " + (t or "12:00") + " " + (ap or "PM"), "%m/%d/%Y %I:%M %p")
    if not t:
        return dt.date().isoformat()
    return dt.isoformat() + TZ.get(tz or "", "")


def read_bid(sid, max_pages):
    body = [{"do": "nav", "url": "%s/private/solicitations/%s/abstract" % (BASE, sid)}, jitter(4, 7),
            {"do": "eval", "js": STATE_JS, "as": "state"},
            {"do": "click", "sel": 'a[href*="innerTabId=docs-request"]', "optional": True}, jitter(3, 5),
            {"do": "eval", "js": PAGES_JS % (json.dumps(str(sid)), max_pages), "as": "pages",
             "timeout": 30 + 9 * max_pages}]
    reads = session(body)
    st = json.loads(reads.get("state") or "{}")
    if st.get("login"):
        reads = session(body, login=True)
        st = json.loads(reads.get("state") or "{}")
        if st.get("login") or not st:
            print("bidnet: still logged out after password login (after=%r)" % reads.get("after_login"), file=sys.stderr)
            sys.exit(2)
    if not reads.get("pages"):
        print("bidnet: no page read for %s (state=%r)" % (sid, st), file=sys.stderr)
        sys.exit(1)
    pg = json.loads(reads["pages"])
    title = st.get("title") or ""
    number = (st.get("number") or "").strip() or (title.split(" - ", 1)[0] if " - " in title else None)
    short = title[len(number) + 3:] if number and title.startswith(number + " - ") else title or None
    out = {"id": str(sid), "number": number, "title": title or None, "short_title": short,
           "org": st.get("org"), "closing": iso_closing(st.get("closing")), "closing_raw": st.get("closing")}
    if not pg.get("planholders"):
        out["planholders"] = False
        return out
    rows = [{k: r.get(k) for k in ("org", "contact", "email", "phone", "fax", "city", "state",
                                   "address", "website", "downloaded")} for r in pg["rows"]]
    out.update({"count": len(rows), "pages": pg.get("pages"), "rows": rows})
    return out


def read_mine(max_pages):
    body = [{"do": "nav", "url": BASE + "/private/supplier/reports/docs-requested?target=clear"}, jitter(4, 7),
            {"do": "eval", "js": STATE_JS, "as": "state"},
            {"do": "eval", "js": MINE_JS % max_pages, "as": "mine", "timeout": 30 + 9 * max_pages}]
    reads = session(body)
    if json.loads(reads.get("state") or "{}").get("login"):
        reads = session(body, login=True)
        if json.loads(reads.get("state") or "{}").get("login"):
            print("bidnet: still logged out after password login", file=sys.stderr)
            sys.exit(2)
    m = json.loads(reads.get("mine") or "{}")
    if not m.get("rows"):
        print("bidnet: no requested-documents list read (%s)" % (reads.get("mine") or "")[:200], file=sys.stderr)
        sys.exit(1)
    return {"pages": m.get("pages"), "count": len(m["rows"]), "rows": m["rows"]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--id", help="BidNet solicitation id, e.g. 10232419152")
    g.add_argument("--mine", action="store_true", help="list solicitations this account downloaded")
    ap.add_argument("--max-pages", type=int, default=40, help="pages to read, 25 rows each (plan holders, or --mine)")
    a = ap.parse_args()
    out = read_mine(a.max_pages) if a.mine else read_bid(a.id, a.max_pages)
    json.dump(out, sys.stdout, indent=1)
    print()


if __name__ == "__main__":
    main()
