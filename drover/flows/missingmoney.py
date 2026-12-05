#!/usr/bin/env python3
"""Unclaimed-property name searches on missingmoney.com (and its state twins on the
same Kelmar "SWS" platform, e.g. findmassmoney.gov) through drover, house IP.

  missingmoney.py names.json out.json [--site https://missingmoney.com] [--seat finance]

names.json: [{"last":"Smith","first":"John","state":"ALL"}, ...]   (first/state optional)
out.json:   [{"query":{...}, "status":"ok|none|error", "text":"<results panel text>"}]

WHY IT IS BUILT THIS WAY (unibrowse, 2026-12-05, measured):
- The site's invisible Turnstile (execution:"execute", rendered in a hidden modal) never
  mints a token in drover, in a Slipway container, or on Ben's own phone via Slipway
  ("There was an issue verifying your browser"). Over a Nord VPN exit the app never renders.
- So the token is BOUGHT from the host solve broker (2Captcha TurnstileTaskProxyless,
  lane "finance-unclaimed", under the outreach daily cap; Ben OK'd 2Captcha for this
  project, #unibrowse ask a0bd 2026-12-05) and handed to the app's own success callback.
- The callback is captured by wrapping window.turnstile.render in the PAGE's world (a
  script tag injected from drover's isolated world) and then forcing an in-app route
  change so the component re-renders with the hook installed. The app then caches the
  token and sends it as X-SWS-Turnstile-Token on POST /SWS/properties itself, with its
  own anti-proxy headers, so nothing about the request is forged.
- One token per search; tokens expire in ~300s, so they are bought per batch, just
  before each drover launch, and a batch is capped at BATCH searches.
"""
import argparse, json, os, pathlib, subprocess, sys, tempfile, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

DROVER = "/mnt/nas/data/code/drover/drover/flows/drover"
BROKER = "http://192.168.1.168:18791/solve"
SITEKEY = "0x4AAAAAAALyJETSvknaIZxE"
PROFILE = "unclaimed-search"
BATCH = 6


def bearer():
    """The broker's bearer lives in the k8s secret drover-solver; read, never printed."""
    k = "/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml"
    out = subprocess.run(["kubectl", "--kubeconfig", k, "-n", "drover", "get", "secret", "drover-solver",
                          "-o", "jsonpath={.data.DROVER_SOLVER_TOKEN}"], capture_output=True, text=True, check=True).stdout
    import base64
    return base64.b64decode(out).decode().strip()


def buy_direct(site):
    """Straight to 2Captcha, bypassing the broker's daily cap. Only with Ben's OK to exceed
    the cap (#unibrowse 2026-12-05 13:39 "your authorized to run it now"). Still writes the
    one spend ledger, lane finance-unclaimed, so the broker's sum stays true."""
    key = next(l.split("=", 1)[1].strip() for l in open("/mnt/nas/data/code/scripts/2captcha/.env")
               if l.startswith("CAPTCHA_API_KEY="))
    url = site + "/app/claim-search"

    def api(path, payload):
        r = urllib.request.Request(f"https://api.2captcha.com/{path}", data=json.dumps(payload).encode(),
                                   headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(r, timeout=60).read())
    made = api("createTask", {"clientKey": key, "task": {"type": "TurnstileTaskProxyless",
                                                         "websiteURL": url, "websiteKey": SITEKEY}})
    if made.get("errorId"):
        raise RuntimeError(f"createTask: {made.get('errorCode')}")
    for _ in range(40):
        time.sleep(5)
        got = api("getTaskResult", {"clientKey": key, "taskId": made["taskId"]})
        if got.get("errorId"):
            raise RuntimeError(f"getTaskResult: {got.get('errorCode')}")
        if got.get("status") == "ready":
            with open(LEDGER, "a") as fh:
                fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime())}\t{float(got.get('cost') or 0):.5f}"
                         f"\tTurnstileTaskProxyless\t{url}\t{made['taskId']}\tfinance-unclaimed\n")
            return (got.get("solution") or {})["token"]
    raise RuntimeError("2captcha: not ready after 200s")


LEDGER = "/mnt/nas/data/code/business/outreach/captcha-spend.tsv"


def buy(site, bt):
    if bt is None:
        return buy_direct(site)
    req = urllib.request.Request(BROKER, data=json.dumps({"url": site + "/app/claim-search", "kind": "turnstile",
                                 "sitekey": SITEKEY, "lane": "finance-unclaimed"}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + bt})
    try:
        d = json.loads(urllib.request.urlopen(req, timeout=240).read())
    except urllib.error.HTTPError as e:
        d = json.loads(e.read() or b"{}")
    if not d.get("token"):
        raise RuntimeError("broker: " + str(d.get("error", d))[:200])
    return d["token"]


def inject(code):
    return {"do": "eval", "js": "(()=>{const s=document.createElement('script');s.textContent=" + json.dumps(code)
            + ";document.documentElement.appendChild(s);s.remove();return document.documentElement.dataset.r||''})()"}


HOOK = ("if(window.turnstile&&!window.__h){window.__h=1;const o=turnstile.render.bind(turnstile);"
        "turnstile.render=function(el,p){window.__tsp=p;return o(el,p)}};document.documentElement.dataset.r='hooked'")
REROUTE = ("history.pushState({},'','/app/');dispatchEvent(new PopStateEvent('popstate'));"
           "setTimeout(()=>{history.pushState({},'','/app/claim-search');dispatchEvent(new PopStateEvent('popstate'))},2500);")
READ = ("JSON.stringify({u:location.href,t:(document.querySelector('sws-property-search-results')||"
        "document.querySelector('.search-results-panel')||document.body).innerText.slice(0,6000)})")


def setvals(q):
    """Set the name fields through the native setter + input/blur, the way Angular's forms read them.
    Clicking + typing is avoided: a validation popover from the previous search covers #lastName."""
    v = json.dumps({"lastName": q.get("last", ""), "firstName": q.get("first", ""), "city": q.get("city", "")})
    return {"do": "eval", "js": "(()=>{const v=" + v + ";for(const[id,x]of Object.entries(v)){const e=document.getElementById(id);"
            "if(!e)continue;Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,x);"
            "e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('blur',{bubbles:true}))}"
            "document.querySelectorAll('ngb-popover-window').forEach(p=>p.remove());return document.getElementById('lastName').value})()"}


def clear(sel):
    return {"do": "eval", "js": f"(()=>{{const e=document.querySelector('{sel}');if(!e)return 'none';"
            "Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,'');"
            "e.dispatchEvent(new Event('input',{bubbles:true}));return 'ok'})()"}


def steps_for(site, batch, tokens):
    s = [{"do": "nav", "url": site + "/app/claim-search"}, {"do": "waitfor", "sel": "#lastName", "timeout": 40},
         inject(HOOK), inject(REROUTE), {"do": "wait", "ms": 6000}, {"do": "waitfor", "sel": "#lastName", "timeout": 30}]
    for q, tok in zip(batch, tokens):
        s.append(setvals(q))
        st = q.get("state") or "ALL"
        s.append({"do": "eval", "js": "(()=>{const e=document.getElementById('state');if(!e)return 'nostate';e.value="
                  + json.dumps(st) + ";e.dispatchEvent(new Event('change',{bubbles:true}));return e.value})()"})
        s += [{"do": "click", "sel": "#btn-turnstile"}, {"do": "wait", "ms": 2500},
              inject("window.__tsp&&window.__tsp.callback(" + json.dumps(tok) + ");document.documentElement.dataset.r=window.__tsp?'fed':'nohook'"),
              {"do": "wait", "ms": 9000}, {"do": "eval", "js": READ}]
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names"); ap.add_argument("out")
    ap.add_argument("--site", default="https://missingmoney.com")
    ap.add_argument("--seat", default="finance")
    ap.add_argument("--profile", default=PROFILE)
    ap.add_argument("--direct", action="store_true", help="bypass the broker cap (needs Ben's OK for that run)")
    a = ap.parse_args()
    names = json.load(open(a.names))
    bt = None if a.direct else bearer()
    results = []
    for i in range(0, len(names), BATCH):
        batch = names[i:i + BATCH]
        for _ in range(120):                         # drover refuses Chrome above load 24; a token
            if os.getloadavg()[0] < 20:              # bought before a refused launch is wasted (~5 min life)
                break
            time.sleep(15)
        try:
            with ThreadPoolExecutor(len(batch)) as ex:
                tokens = list(ex.map(lambda _: buy(a.site, bt), batch))
        except Exception as e:
            results += [{"query": q, "status": "error", "text": str(e)} for q in batch]
            break
        with tempfile.TemporaryDirectory() as d:
            sf, rf = pathlib.Path(d, "s.json"), pathlib.Path(d, "r.json")
            os.umask(0o077)
            sf.write_text(json.dumps(steps_for(a.site, batch, tokens)))
            p = subprocess.run([DROVER, "run", a.profile, "--seat", a.seat, "--steps", str(sf), "--egress", "house",
                                "--reads-json", str(rf)], capture_output=True, text=True, timeout=900,
                               env={**os.environ, "DROVER_RELAUNCH_OK": "1"})
            reads = json.loads(rf.read_text()) if rf.exists() else {}
        vals = [v for v in (reads.values() if isinstance(reads, dict) else reads)
                if isinstance(v, str) and v.startswith('{"u"')]
        for j, q in enumerate(batch):
            if j >= len(vals):
                results.append({"query": q, "status": "error", "text": (p.stdout + p.stderr)[-400:]}); continue
            t = json.loads(vals[j])["t"]
            st = "none" if "no records found" in t else ("ok" if "Your search returned" in t else "error")
            results.append({"query": q, "status": st, "text": t})
        print(f"batch {i // BATCH + 1}: " + ", ".join(r["status"] for r in results[-len(batch):]), flush=True)
    json.dump(results, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
