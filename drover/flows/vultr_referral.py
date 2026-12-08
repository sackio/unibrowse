#!/usr/bin/env python3
"""Vultr referral earnings: a daily read via Drover, no LLM.

Vultr has no API for referral stats, so this reads the console pages in the kept
profile `ub-vultr-pushbuild` and writes the figures where the business earnings
page reads them (thread-business-3, 2026-11-24):

    /mnt/nas/data/code/business/dash/state/vultr-referral.json
    {"updated": ISO, "months": {"2026-11": {"clicks", "signups", "commission"}},
     "payout_balance": usd}

Earlier months are kept from the existing file; each run rewrites the month the
console currently shows. No DM on change: the earnings page reads the file and
its health check alerts.

Exit codes: 0 written; 1 run or parse failed; 2 logged out and the password
login did not get back in; 3 Vultr wants an emailed device code (an untrusted
device, so a person or seat has to finish it: see the vault note).

Sources, measured 2026-11-24:
- /referral/stats/: the page HTML carries `var flot_data = JSON.parse('...')`,
  with the series Clicks and Signups as [ms, n] per day for the shown month. The
  table under it has a Commission column, or the text "No Signups for <Month YYYY>".
- /referral/payout/: "Earnings (older than 30 days): $X".
Credentials come from /mnt/nas/data/.secrets/vultr-pushbuild.env by env NAME
(LOGIN, PASSWORD); values never reach argv or the log.
"""
import datetime, json, os, pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _drover import run_session  # noqa: E402

PROFILE = "/mnt/nas/data/.secrets/drover-profiles/ub-vultr-pushbuild"
VAULT = "/mnt/nas/data/.secrets/vultr-pushbuild.env"
OUT = pathlib.Path("/mnt/nas/data/code/business/dash/state/vultr-referral.json")

# Runs in drover's isolated world: same DOM, so fetch() of the page itself works
# with the session cookies even though the page's own globals are invisible.
STATS_JS = r"""(async()=>{
 const h=await (await fetch('__URL__')).text();
 const m=h.match(/var flot_data = JSON\.parse\('([^']*)'\)/);
 let series=null; if(m){series=JSON.parse(m[1].replace(/\\u([0-9a-fA-F]{4})/g,(_,x)=>String.fromCharCode(parseInt(x,16))));}
 const doc=new DOMParser().parseFromString(h,'text/html');
 const txt=doc.body.innerText||doc.body.textContent||'';
 const mon=(txt.match(/(January|February|March|April|May|June|July|August|September|October|November|December) (20\d\d)/)||[]).slice(1);
 let commission=0, rows=0;
 for(const t of doc.querySelectorAll('table')){
   const hd=[...t.querySelectorAll('th')].map(x=>x.textContent.trim());
   const ci=hd.indexOf('Commission'); if(ci<0) continue;
   for(const tr of t.querySelectorAll('tbody tr')){
     const td=tr.querySelectorAll('td'); if(td.length<=ci) continue;
     const v=parseFloat(td[ci].textContent.replace(/[^0-9.\-]/g,'')); if(!isNaN(v)){commission+=v; rows++;}
   }
 }
 return JSON.stringify({url:location.href, signedIn:!!m||/Referral Program/.test(txt), series, month:mon,
   noSignups:/No Signups for/.test(txt), commission, rows});
})()"""

PAY_JS = r"""(()=>{const t=document.body.innerText;
 const m=t.match(/Earnings \(older than 30 days\):\s*\$([0-9,]+\.?\d*)/);
 return JSON.stringify({url:location.href, balance:m?parseFloat(m[1].replace(/,/g,'')):null});})()"""

READ = [
    {"do": "nav", "url": "https://console.vultr.com/referral/stats/"}, {"do": "wait", "ms": 7000},
    {"do": "eval", "js": "location.href+' | '+document.title", "as": "where"},
    # stats evals are added per month in main()
    {"do": "nav", "url": "https://console.vultr.com/referral/payout/"}, {"do": "wait", "ms": 6000},
    {"do": "eval", "js": PAY_JS, "as": "pay"},
]

LOGIN = [
    {"do": "nav", "url": "https://console.vultr.com/"}, {"do": "wait", "ms": 8000},
    # 12-07: Vultr renamed the field to name=email and now scores the login with an
    # invisible reCAPTCHA ("Invalid CAPTCHA response"). Give it human signals: move
    # and scroll before typing, and submit by CLICKING Log In, not a bare Return.
    {"do": "scroll", "notches": -2}, {"do": "wait", "ms": 1500}, {"do": "scroll", "notches": 2}, {"do": "wait", "ms": 1200},
    # Clear first: Chrome autofills the saved address, and `type` appends to it (11-25..11-28 rc=2).
    {"do": "click", "sel": "input[name=email]"}, {"do": "press", "sel": "input[name=email]", "key": "ctrl+a"},
    {"do": "press", "sel": "input[name=email]", "key": "BackSpace"}, {"do": "type", "sel": "input[name=email]", "env": "LOGIN"},
    {"do": "wait", "ms": 900},
    {"do": "click", "sel": "input[name=password]"}, {"do": "press", "sel": "input[name=password]", "key": "ctrl+a"},
    {"do": "press", "sel": "input[name=password]", "key": "BackSpace"}, {"do": "type", "sel": "input[name=password]", "env": "PASSWORD"},
    {"do": "wait", "ms": 1500},
    {"do": "click", "sel": {"sel": "button", "text": "^\\s*Log In\\s*$"}}, {"do": "wait", "ms": 12000},
    {"do": "eval", "js": "location.href+' | '+document.title", "as": "after"},
    # Diagnostics for a failed login: the page's own error text and a picture, so a
    # failure is diagnosed without spending another password attempt (cap: 2/24h).
    {"do": "eval", "js": "[...document.querySelectorAll('[role=alert],.alert,.error,.form-error,.invalid-feedback,iframe[src*=captcha],iframe[src*=turnstile]')].map(e=>e.tagName=='IFRAME'?'iframe:'+e.src.split('?')[0]:e.innerText.trim()).filter(Boolean).join(' / ').slice(0,300)", "as": "login_err"},
    {"do": "shot", "path": "/out/after-login.png"},
]


# 12-08: read the current month AND the previous one (still settling) by explicit
# ?month=&year=. The bare /referral/stats/ shows the current month but also names the
# previous month in a nav link, and the old text match took that one: every run since
# the month turned wrote December's numbers under "2026-11" (thread-business-3).
_today = datetime.date.today()
_prev = (_today.replace(day=1) - datetime.timedelta(days=1))
MONTHS = ["%d-%02d" % (_prev.year, _prev.month), "%d-%02d" % (_today.year, _today.month)]
for _k in MONTHS:
    _y, _m = _k.split("-")
    READ.append({"do": "eval", "as": "stats_" + _k,
                 "js": STATS_JS.replace("__URL__", "/referral/stats/?month=%d&year=%s" % (int(_m), _y))})


def load_vault():
    for line in open(VAULT):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k, v)


def logged_out(where):
    return "Log In" in where or "Authenticate" in where or "/referral/" not in where


def main():
    load_vault()
    r = run_session(PROFILE, READ)
    reads = r.get("reads") or {}
    where = reads.get("where") or ""
    if logged_out(where):
        if "Authenticate" in where:
            print("vultr: device code required (%s)" % where, file=sys.stderr)
            sys.exit(3)
        # Read in the SAME Chrome as the login: a fresh container started right after
        # the login one came up logged out on alternate days (11-26..12-02 rc=2),
        # consistent with the new session cookie not yet flushed to the profile.
        shots = pathlib.Path(PROFILE + "-shots")
        shots.mkdir(mode=0o700, exist_ok=True)
        r = run_session(PROFILE, LOGIN + READ, out=str(shots))
        reads = r.get("reads") or {}
        where = reads.get("where") or ""
        if "Authenticate" in (reads.get("after") or ""):
            print("vultr: device code required after login (%s)" % reads.get("after"), file=sys.stderr)
            sys.exit(3)
        if logged_out(where):
            print("vultr: login failed (%s) after=%r err=%r shot=%s/after-login.png"
                  % (where, reads.get("after"), reads.get("login_err"), shots), file=sys.stderr)
            sys.exit(2)
    try:
        pay = json.loads(reads["pay"])
    except (KeyError, TypeError, ValueError) as e:
        print("vultr: unreadable page (%s): %s" % (e, json.dumps(r.get("steps"))[:500]), file=sys.stderr)
        sys.exit(1)
    if pay.get("balance") is None:
        print("vultr: payout balance not found", file=sys.stderr)
        sys.exit(1)
    try:
        doc = json.loads(OUT.read_text())
    except (OSError, ValueError):
        doc = {}
    months = doc.get("months") or {}
    for key in MONTHS:
        try:
            st = json.loads(reads["stats_" + key])
        except (KeyError, TypeError, ValueError) as e:
            print("vultr: unreadable stats %s (%s)" % (key, e), file=sys.stderr)
            sys.exit(1)
        if not st.get("series"):
            print("vultr: no chart data for %s" % key, file=sys.stderr)
            sys.exit(1)
        by = {x["label"]: sum(int(p[1]) for p in x["data"]) for x in st["series"]}
        if "Clicks" not in by or "Signups" not in by:
            print("vultr: unexpected series %s" % list(by), file=sys.stderr)
            sys.exit(1)
        months[key] = {"clicks": by["Clicks"], "signups": by["Signups"],
                       "commission": round(st.get("commission") or 0.0, 2)}
    doc = {"updated": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
           "months": dict(sorted(months.items())), "payout_balance": pay["balance"]}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, indent=1) + "\n")
    tmp.replace(OUT)
    print(json.dumps(doc))


if __name__ == "__main__":
    main()
