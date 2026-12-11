#!/usr/bin/env python3
"""Swap a host's Claude Code login to <acct> using a background Slipway phone container
signed in from drover profile <prof> (claude.ai consent passes there; drover's own Chrome
stalls on it, p1cl). Usage: claude-swap-via-container.py <host> <acct> <prof>
Aborts the host-login-swap throwaway on EVERY failure path, including a lost profile lock at
handoff start (12-11: the first version crashed there and left swaplogin-* running), and
always runs `drover handoff finish`. browser_evaluate on the container does NOT await a
Promise (returns {}), so account checks use a synchronous XHR.
No code/credential value is printed."""
import sys,os,time,json,subprocess,re,urllib.parse
sys.path.insert(0,'/mnt/nas/data/code/drover/drover/flows')
import handoff; sm=handoff.sm
host,acct,prof=sys.argv[1],sys.argv[2],sys.argv[3]
D='/mnt/nas/data/code/drover/drover/flows/drover'
out=subprocess.run(['host-login-swap','begin',host],capture_output=True,text=True,timeout=400).stdout
sess=(re.search(r'THROWAWAY_SESSION=(\S+)',out) or [None,None])[1]; url=(re.search(r'OAUTH_URL=(\S+)',out) or [None,None])[1]
print("begin sess=",sess,"url?",bool(url))
if not (sess and url): print(out[-800:]); sys.exit(2)
def abort(msg): print("ABORT",msg); subprocess.run(['host-login-swap','abort',host,sess]); sys.exit(3)
r=subprocess.run([D,'handoff','start',prof,'--seat','unibrowse','--url','https://claude.ai/new','--no-notify'],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True)
if r.returncode: print(r.stderr[-400:]); abort("handoff start failed (profile locked?)")
cid=handoff._read_state('/mnt/nas/data/.secrets/drover-profiles/'+prof)['container']
def ev(js):
    try: return sm.mcp("browser_evaluate",{"extensionId":cid,"tabTarget":1,"expression":js})
    except SystemExit as e: return "ERR "+str(e)[:150]
try:
    time.sleep(4); who=ev("(()=>{try{const x=new XMLHttpRequest();x.open('GET','/api/account',false);x.send();return JSON.parse(x.responseText).email_address||'none'}catch(e){return 'err '+e}})()"); print("container account",who)
    want={'agents':'agents@sack.io','pushbuild':'bsack@pushbuild.com'}[acct]
    if who!=want: abort("container not "+want)
    ev("location.href=%s"%json.dumps(url)); time.sleep(10)
    print("page", ev("location.host+location.pathname+' | '+document.body.innerText.replace(/\\s+/g,' ').slice(0,160)"))
    okacct=ev("document.body.innerText.includes(%s)"%json.dumps(want)); print("consent shows account:",okacct)
    # A synthetic .click() on Authorize is ignored by claude.ai (12-11: page stayed on /oauth/authorize).
    # Use a trusted CDP click at the button's viewport centre.
    ev("(()=>{const b=[...document.querySelectorAll('button')].find(b=>/^\\s*authori[sz]e\\s*$/i.test(b.innerText));b&&b.scrollIntoView({block:'center'})})()"); time.sleep(1.5)
    r=ev("(()=>{const b=[...document.querySelectorAll('button')].find(b=>/^\\s*authori[sz]e\\s*$/i.test(b.innerText));if(!b)return 'nobtn';const q=b.getBoundingClientRect();return JSON.stringify({x:Math.round(q.x+q.width/2),y:Math.round(q.y+q.height/2),dis:b.disabled})})()")
    print("button", r)
    if not isinstance(r,str) or not r.startswith('{'): abort("no Authorize button: "+str(r))
    pt=json.loads(r)
    try: print("click", str(sm.mcp("browser_realistic_click",{"extensionId":cid,"tabTarget":1,"x":pt["x"],"y":pt["y"]}))[:150])
    except SystemExit as e: print("realistic_click err",str(e)[:200])
    code=st=None
    # 12-11: claude.ai raises an hCaptcha after Authorize inside the phone container; the page sits on
    # /oauth/authorize until a human solves it. Hand THAT to Ben (the container is on his phone) and wait.
    time.sleep(20)
    if '/oauth/authorize' in str(ev("location.pathname")) and 'hcaptcha' in str(ev("[...document.querySelectorAll('iframe')].map(f=>f.src).join(' ')")):
        try: sm.mcp("browser_request_user_action",{"extensionId":cid,"tabTarget":1,"timeout":600,
             "request":"Claude Code login for server1 (agents@sack.io): solve the hCaptcha, then tap Authorize if it is still showing. Then tap Done.  [[from:unibrowse]]"})
        except BaseException as e: print("request_user_action (notification fires anyway):",str(e)[:120])
        print("handed hCaptcha to Ben; waiting up to 10 min")
        polls=120
    else: polls=24
    for i in range(polls):
        time.sleep(5)
        h=ev("location.href")
        if isinstance(h,str) and '/callback' in urllib.parse.urlparse(h).path and 'code=' in h:  # authorize URL itself carries code=true + redirect_uri=...callback
            q=urllib.parse.parse_qs(urllib.parse.urlparse(h).query); code=q.get('code',[None])[0]; st=q.get('state',[None])[0]; break
        if isinstance(h,str) and i%4==0:
            t=ev("document.body.innerText.replace(/\\s+/g,' ').slice(0,200)")
            m=re.search(r'([A-Za-z0-9_-]{20,}#[A-Za-z0-9_-]{20,})',str(t))
            if m: code,st=m.group(1).split('#',1); break
    if not (code and st):
        print("DUMP text:", str(ev("document.body.innerText.replace(/\\s+/g,' ').slice(0,700)")))
        print("DUMP btns:", str(ev("[...document.querySelectorAll('button')].map(b=>b.innerText.trim()+(b.disabled?'[dis]':'')).join(' | ')")))
        print("DUMP iframes:", str(ev("[...document.querySelectorAll('iframe')].map(f=>f.src.slice(0,80)).join(' ; ')")))
        try: print("DUMP shot:", str(sm.mcp("browser_screenshot",{"extensionId":cid,"tabTarget":1}))[:200])
        except BaseException as e: print("shot err",str(e)[:150])
    if not (code and st): abort("no code after ~120s; last="+str(ev("location.host+location.pathname")))
    if len(code)<20: abort("implausible code len %d"%len(code))
    print("got code len",len(code))
    p=subprocess.run(['host-login-swap','paste',host,sess,code,st],capture_output=True,text=True,timeout=300); print("paste rc",p.returncode, p.stdout[-300:].replace(code,'<c>'))
    f=subprocess.run(['host-login-swap','finish',host,acct,sess],capture_output=True,text=True,timeout=200); print("finish rc",f.returncode,f.stdout[-300:])
finally:
    subprocess.run([D,'handoff','finish',prof,'--seat','unibrowse'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
