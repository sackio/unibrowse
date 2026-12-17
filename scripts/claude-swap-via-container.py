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
# host "-" = SIGN-IN ONLY (12-16): re-sign a signed-out claudeai-<acct> profile through the container's
# magic-link flow, touching no host. `drover handoff finish` carries the session back to the profile.
SIGNIN_ONLY = host=='-'
if SIGNIN_ONLY:
    sess,url='-','https://claude.ai/login'
else:
    out=subprocess.run(['host-login-swap','begin',host],capture_output=True,text=True,timeout=400).stdout
    sess=(re.search(r'THROWAWAY_SESSION=(\S+)',out) or [None,None])[1]; url=(re.search(r'OAUTH_URL=(\S+)',out) or [None,None])[1]
    print("begin sess=",sess,"url?",bool(url))
    if not (sess and url): print(out[-800:]); sys.exit(2)
def abort(msg):
    print("ABORT",msg)
    if not SIGNIN_ONLY: subprocess.run(['host-login-swap','abort',host,sess])
    sys.exit(3)
r=subprocess.run([D,'handoff','start',prof,'--seat','unibrowse','--url','https://claude.ai/new','--no-notify'],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True)
if r.returncode: print(r.stderr[-400:]); abort("handoff start failed (profile locked?)")
cid=handoff._read_state('/mnt/nas/data/.secrets/drover-profiles/'+prof)['container']
def ev(js):
    try: return sm.mcp("browser_evaluate",{"extensionId":cid,"tabTarget":1,"expression":js})
    except SystemExit as e: return "ERR "+str(e)[:150]
try:
    time.sleep(4); who=ev("(()=>{try{const x=new XMLHttpRequest();x.open('GET','/api/account',false);x.send();return JSON.parse(x.responseText).email_address||'none'}catch(e){return 'err '+e}})()"); print("container account",who)
    want={'ben':'ben@sack.io','admin':'admin@laurasack.com','pushbuild':'bsack@pushbuild.com','agents':'agents@sack.io',
          'agents2':'agents2@sack.io','agents3':'agents3@sack.io','condor':'condor@sack.io'}.get(acct)  # = claude-login-auto EMAIL[]
    if not want: abort('unknown account '+acct)
    # 12-16: claudeai-agents3 was found signed OUT (keepwarm LOGGED OUT, /login?from=logout) and
    # server1/server3 -> agents3 aborted here. A signed-out profile is not a wrong account: the
    # authorize URL lands on the login page and reauth_signin() below signs in as `want` (it types
    # only `want`). Only a DIFFERENT signed-in account, or an unreadable one, aborts.
    if who!=want and who!='none': abort("container not "+want+" (is "+("err" if str(who).startswith(('err','ERR')) else "another account")+")")
    ev("location.href=%s"%json.dumps(url)); time.sleep(10)
    # 12-13: /oauth/authorize bounces to /login?reauth=1 however fresh the session is, and a
    # session made by "Sign in here instead" reaches the consent page but Authorize then says
    # "Sign in again to continue ... granting this access requires a recent sign-in" (server1 ->
    # condor 16:40Z). So the sign-in must COMPLETE IN THIS FLOW: submit the email on the reauth
    # page, open the magic link in a disposable drover browser that only READS the 6-digit code
    # (fetch_code), and type that code into this page's "enter it here" field.
    def xy(js):
        v=ev(js); return json.loads(v) if isinstance(v,str) and v.startswith('{') else None
    def tap(pt): sm.mcp("browser_realistic_click",{"extensionId":cid,"tabTarget":1,"x":pt["x"],"y":pt["y"]})
    def reauth_signin():
        print("reauth: signing in on", ev("location.pathname+'?'+[...new URLSearchParams(location.search).keys()].join(',')"))
        t0=time.time()-60
        f=xy("(()=>{const e=document.querySelector('input[type=email]');if(!e)return 'none';e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return JSON.stringify({x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)})})()")
        if not f: abort("reauth page has no email field")
        tap(f); time.sleep(1)
        sm.mcp("browser_realistic_type",{"extensionId":cid,"tabTarget":1,"text":want}); time.sleep(1)
        b=xy("(()=>{const e=[...document.querySelectorAll('button')].find(b=>/continue with email/i.test(b.innerText));if(!e)return 'none';const r=e.getBoundingClientRect();return JSON.stringify({x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)})})()")
        if not b: abort("reauth page has no Continue with email")
        tap(b); time.sleep(10)
        posted=str(ev("(document.body.innerText.match(/check your email|too many login attempts|try again later/i)||['?'])[0]"))
        print("reauth posted:",posted)
        if not re.search(r'check your email',posted,re.I): abort("reauth email not sent: "+posted)
        print("reauth code fields:", ev("JSON.stringify([...document.querySelectorAll('input')].filter(e=>e.offsetWidth>0).map(e=>[e.type,e.name,e.getAttribute('inputmode'),e.getAttribute('maxlength'),e.getAttribute('autocomplete')]))"))
        link=None
        for _ in range(40):
            time.sleep(8)
            g=subprocess.run([sys.executable,'/mnt/nas/data/code/unibrowse/scripts/console-credits/magiclink.py',want,'ai',str(t0)],capture_output=True,text=True)
            if g.returncode==0 and g.stdout.strip().startswith('https://claude.ai/magic-link'): link=g.stdout.strip(); break
        if not link: abort("no magic link for the reauth")
        import _drover, tempfile, shutil
        tmp=tempfile.mkdtemp(prefix="reauth-code-")
        for d in ("share","out"): os.makedirs(os.path.join(tmp,d),mode=0o777,exist_ok=True); os.chmod(os.path.join(tmp,d),0o777)
        try:
            code,_page=_drover.fetch_code(want, link, os.path.join(tmp,"share"), os.path.join(tmp,"out"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        link=None; _page=None
        if not code: abort("disposable browser showed no 6-digit code")
        print("reauth: code read (%d digits) in a disposable browser"%len(code))
        # 12-13 17:10Z: the old matcher dropped any button whose text had "email" in it, so a
        # "Verify Email Address" submit was never clicked and the page sat on "Check your email".
        # Now: focus the one-time-code field, type real keystrokes, READ BACK the value length,
        # give an auto-submit 6s, then Enter, then the form's own submit button. Every step logged.
        FIELD="[...document.querySelectorAll('input')].find(e=>e.offsetWidth>0&&(e.autocomplete==='one-time-code'||e.inputMode==='numeric'))"
        STATE=("JSON.stringify({path:location.pathname,valLen:((%s)||{value:''}).value.length,"
               "btns:[...document.querySelectorAll('button')].filter(b=>b.offsetWidth>0).map(b=>[b.type,b.innerText.trim().slice(0,30),b.disabled]),"
               "err:[...document.querySelectorAll('[role=alert],[aria-invalid=true],.text-danger,[class*=error]')].map(e=>e.innerText.trim()).filter(Boolean).join(' / ').slice(0,200),"
               "checkEmail:/check your email/i.test(document.body.innerText)})") % FIELD
        f=xy("(()=>{const e=%s;if(!e)return 'none';e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return JSON.stringify({x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)})})()" % FIELD)
        for _try in range(4):  # unibrowse 12-14: server4->condor aborted here twice; xy() hides an ev() ERR (extension drop) and a page change alike
            if f: break
            raw=ev("(()=>{const e=%s;return e?'field':'nofield'})()+' | '+location.pathname+' | '+JSON.stringify([...document.querySelectorAll('input')].filter(e=>e.offsetWidth>0).map(e=>[e.type,e.autocomplete,e.inputMode]))+' | '+document.body.innerText.replace(/\\s+/g,' ').slice(0,200)" % FIELD)
            print("code field missing, try %d raw:" % _try, re.sub(r'\b\d{6}\b','<6d>',str(raw)).replace(want,'<email>')[:400])
            time.sleep(5)
            f=xy("(()=>{const e=%s;if(!e)return 'none';e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return JSON.stringify({x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)})})()" % FIELD)
        if not f:
            pth=str(ev("location.pathname"))
            if pth.startswith('ERR') or '/login' in pth or 'magic' in pth: abort("reauth page has no one-time-code field (raw state logged above) path="+pth[:60])
            # the page left the code screen on its own (the magic-link open elsewhere can complete it): go straight to consent
            print("code screen gone, path", pth, "- skipping code entry, reloading the authorize URL")
            ev("location.href=%s"%json.dumps(url)); time.sleep(10); return
        tap(f); time.sleep(1)
        print("code field focused:", ev("(()=>{const e=%s;return !!e&&document.activeElement===e})()" % FIELD))
        r=sm.mcp("browser_realistic_type",{"extensionId":cid,"tabTarget":1,"text":code}); code=None
        print("typed:", "ok" if "Typed" in str(r) else str(r)[:40].replace(want,'<email>'), "| state:", ev(STATE))  # never echo the typed code; time.sleep(6)
        st1=ev(STATE); print("after 6s (auto-submit?):", st1)
        if '"checkEmail":true' in str(st1):
            try: sm.mcp("browser_press_key",{"extensionId":cid,"tabTarget":1,"key":"Enter"}); print("pressed Enter")
            except SystemExit as e: print("Enter err", str(e)[:120])
            time.sleep(8); st2=ev(STATE); print("after Enter:", st2)
            if '"checkEmail":true' in str(st2):
                b=xy("(()=>{const f=(%s);const form=f&&f.closest('form');const bs=[...(form||document).querySelectorAll('button')].filter(b=>b.offsetWidth>0&&!b.disabled&&!/google|apple|sso|try sending|change email|continue with email/i.test(b.innerText));const e=bs.find(b=>b.type==='submit')||bs.find(b=>/verify|continue|submit|sign in/i.test(b.innerText));if(!e)return 'none';e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return JSON.stringify({x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2),txt:e.innerText.trim().slice(0,30),type:e.type})})()" % FIELD)
                print("submit button matched:", b)
                if b: tap(b); time.sleep(12); print("after submit button:", ev(STATE))
        time.sleep(4)
        print("reauth after submit:", re.sub(r'\b\d{6}\b','<6d>',str(ev("location.pathname+' | '+document.body.innerText.replace(/\\s+/g,' ').slice(0,300)"))))
        if '/oauth/authorize' not in str(ev("location.pathname")):
            ev("location.href=%s"%json.dumps(url)); time.sleep(10)
    if 'reauth' in str(ev("location.search")) or (who=='none' and '/login' in str(ev("location.pathname"))):
        reauth_signin()
    if SIGNIN_ONLY:
        time.sleep(4); who2=ev("(()=>{try{const x=new XMLHttpRequest();x.open('GET','/api/account',false);x.send();return JSON.parse(x.responseText).email_address||'none'}catch(e){return 'err '+e}})()")
        print("signin-only: account now", "OK" if who2==want else "NOT "+("none" if who2=='none' else "the wanted account"))
        sys.exit(0 if who2==want else 4)
    print("page", ev("location.host+location.pathname+' | '+document.body.innerText.replace(/\\s+/g,' ').slice(0,160)"))
    okacct=ev("document.body.innerText.includes(%s)"%json.dumps(want)); print("consent shows account:",okacct)
    # A synthetic .click() on Authorize is ignored by claude.ai (12-11: page stayed on /oauth/authorize).
    # Use a trusted CDP click at the button's viewport centre.
    ev("(()=>{const b=[...document.querySelectorAll('button')].find(b=>/^\\s*authori[sz]e\\s*$/i.test(b.innerText));b&&b.scrollIntoView({block:'center'})})()"); time.sleep(1.5)
    r=ev("(()=>{const b=[...document.querySelectorAll('button')].find(b=>/^\\s*authori[sz]e\\s*$/i.test(b.innerText));if(!b)return 'nobtn';const q=b.getBoundingClientRect();return JSON.stringify({x:Math.round(q.x+q.width/2),y:Math.round(q.y+q.height/2),dis:b.disabled})})()")
    print("button", r)
    if not isinstance(r,str) or not r.startswith('{'): abort("no Authorize button: "+str(r))
    pt=json.loads(r)
    # 12-11: the hCaptcha iframes on /oauth/authorize are INVISIBLE hCaptcha, present before any click;
    # there is no challenge for a human (Ben: "it's not showing a captcha"). What fails is that the first
    # touch tap on Authorize sometimes does not register. Re-tap (up to 4x, 8s apart) until the page leaves
    # /oauth/authorize; the code page is /oauth/code/callback with the code#state in the body text.
    for k in range(4):
        try: print("tap",k, str(sm.mcp("browser_realistic_click",{"extensionId":cid,"tabTarget":1,"x":pt["x"],"y":pt["y"]}))[:80])
        except SystemExit as e: print("realistic_click err",str(e)[:200])
        time.sleep(8)
        if '/oauth/authorize' not in str(ev("location.pathname")): break
    if re.search(r'sign in again', str(ev("document.body.innerText")), re.I) and '/oauth/authorize' in str(ev("location.pathname")):
        # The grant refused: "granting this access requires a recent sign-in". Enter the reauth
        # flow through the consent page's own "Sign in again" button, so the sign-in is tied to
        # this grant, then Authorize again.
        print("consent says 'Sign in again' — reauth through its button")
        b=xy("(()=>{const e=[...document.querySelectorAll('button,a')].find(b=>/sign in again/i.test(b.innerText));if(!e)return 'none';e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return JSON.stringify({x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)})})()")
        if not b: abort("no 'Sign in again' button")
        tap(b); time.sleep(10)
        print("after 'Sign in again':", ev("location.pathname+'?'+[...new URLSearchParams(location.search).keys()].join(',')"))
        if 'reauth' in str(ev("location.search")) or ev("!!document.querySelector('input[type=email]')") is True:
            reauth_signin()
        ev("(()=>{const b=[...document.querySelectorAll('button')].find(b=>/^\\s*authori[sz]e\\s*$/i.test(b.innerText));b&&b.scrollIntoView({block:'center'})})()"); time.sleep(1.5)
        pt=xy("(()=>{const b=[...document.querySelectorAll('button')].find(b=>/^\\s*authori[sz]e\\s*$/i.test(b.innerText));if(!b)return 'nobtn';const q=b.getBoundingClientRect();return JSON.stringify({x:Math.round(q.x+q.width/2),y:Math.round(q.y+q.height/2)})})()")
        print("button after reauth", pt)
        if not pt: abort("no Authorize button after reauth")
        for k in range(4):
            try: print("tap",k, str(sm.mcp("browser_realistic_click",{"extensionId":cid,"tabTarget":1,"x":pt["x"],"y":pt["y"]}))[:80])
            except SystemExit as e: print("realistic_click err",str(e)[:200])
            time.sleep(8)
            if '/oauth/authorize' not in str(ev("location.pathname")): break
        if re.search(r'sign in again', str(ev("document.body.innerText")), re.I):
            print("STILL 'Sign in again':", str(ev("document.body.innerText.replace(/\\s+/g,' ').slice(0,300)")))
    code=st=None
    polls=24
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
    if not (code and st): abort("no code after re-taps + 120s; last="+str(ev("location.host+location.pathname")))
    if len(code)<20: abort("implausible code len %d"%len(code))
    print("got code len",len(code))
    p=subprocess.run(['host-login-swap','paste',host,sess,code,st],capture_output=True,text=True,timeout=300); print("paste rc",p.returncode, p.stdout[-300:].replace(code,'<c>'))
    f=subprocess.run(['host-login-swap','finish',host,acct,sess],capture_output=True,text=True,timeout=200); print("finish rc",f.returncode,f.stdout[-300:])
finally:
    subprocess.run([D,'handoff','finish',prof,'--seat','unibrowse'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
