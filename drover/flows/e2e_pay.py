#!/usr/bin/env python3
"""Weekly $0 Stripe TEST-mode payment on the OurTownStore and Inkling STAGING sites.

Ben approved, #business-sites 2026-11-17 13:09 (ask business/a0rw), relayed by
business.sites: Stripe's sandbox card form does not render for headless Playwright,
so the 4242 payment step runs here, in Drover's real Chrome (Xvfb + XTEST).

  e2e_pay.py [--only ots|ink] [--keep]      office crontab, weekly

⛔ STAGING ONLY. inklingbook.com and ourtownstore.com are live Stripe; both URLs
below are staging and every checkout page is checked for "Sandbox" + cs_test_
before a card digit is typed.

Stripe Checkout puts the whole form in one cross-origin iframe, so fields are
reached by CLIENT points relative to that iframe's rect (measured 2026-11-17 at
1920x936) and typed with XTEST. Reports: one line per site to business.sites;
a failure also goes to the site owner (maker / storybook) with a screenshot path.
"""
import argparse, datetime, json, os, re, subprocess, sys, tempfile, time, urllib.request

QUIET, STOP = False, None
LAUNCHES = []                                                           # launch times, for the 3-per-15-min cap
IMAGE = "192.168.1.168:32000/drover/worker:2026-11-14nc"
PORT, DISPLAY = 8797, ":182"
WORKER = "/mnt/nas/data/code/drover/drover/worker/drover_worker.py"   # live worker over the pinned image: frame_eval (11-30)
HM = "/mnt/nas/data/code/drover/scripts/humanmotion.py"
OTS = "http://192.168.1.26:8098"
INK = "https://staging.inklingbook.com"
SHOTS = "/mnt/nas/data/code/drover/drover/e2e-shots"
ATC = "http://192.168.1.168:3030/messages"


SHOT = lambda: OUT + "/shot.png"
OUT = ""


def op(**c):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}", json.dumps(c).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:                                 # say which drover op failed and why
        raise RuntimeError(f"drover {c.get('op')}/{c.get('do') or c.get('sel') or ''} HTTP {e.code}: "
                           + e.read().decode(errors="replace")[:160]) from None


def ev(expr):
    return op(op="eval", expr=expr).get("value")


def at(x, y, wait=0.6):
    op(op="click_at", x=x, y=y); time.sleep(wait)


def typ(text, chunk=0):
    # Stripe's card field drops a digit when 16 arrive at full typing speed (2026-11-17).
    for i in range(0, len(text), chunk or len(text)):
        op(op="type", text=text[i:i + (chunk or len(text))]); time.sleep(0.6 if chunk else 0.2)


def stripe_frame():
    for _ in range(30):
        r = ev("(()=>{const f=[...document.querySelectorAll('iframe')].find(f=>f.title=='Secure embedded form frame');"
               "if(!f)return null;const r=f.getBoundingClientRect();return [r.x,r.y,r.height]})()")
        if r and r[2] > 300:
            return r
        time.sleep(1)
    raise RuntimeError("Stripe form frame never rendered")


def guard_sandbox():
    for _ in range(30):                                                 # 11-30: Inkling's checkout was still a skeleton at +8s
        u, t = ev("location.href"), ev("document.body.innerText")
        if "cs_test_" in u and "Sandbox" in (t or ""):
            break
        time.sleep(1)
    if "cs_test_" not in u or "Sandbox" not in (t or ""):
        raise RuntimeError("NOT a Stripe sandbox checkout, refusing to pay: " + u[:80])
    return re.search(r"cs_test_[A-Za-z0-9]+", u).group(0)


FRAME_JS = "[...document.querySelectorAll('iframe')].find(f=>f.title=='Secure embedded form frame')"
FKEY = None


def fev(expr):
    """Eval inside Stripe's form iframe (a cross-origin OOPIF; drover's frame_eval op, 11-30)."""
    r = op(op="frame_eval", url=FKEY, expr=expr)
    if "error" in r:
        raise RuntimeError("frame_eval: " + r["error"][:120])
    return r.get("value")


def fpoint(find):
    """Scroll the element `find` (JS, evaluated in the form frame) to centre; return its page client point."""
    pos = f"(()=>{{const e=({find});if(!e)return null;const r=e.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}})()"
    if not fev(f"(()=>{{const e=({find});if(!e)return null;e.scrollIntoView({{block:'center'}});return 1}})()"):
        return None
    time.sleep(0.6)
    r, f = fev(pos), ev(f"(()=>{{const r={FRAME_JS}.getBoundingClientRect();return [r.x,r.y]}})()")
    if not r:
        return None
    # scrollIntoView inside the OOPIF does not scroll the parent page; at 390px the frame is
    # taller than the viewport, so the point sat below the fold and the click hit nothing (12-09).
    h = ev("window.innerHeight") or 0
    if h and not (40 < f[1] + r[1] < h - 40):
        ev(f"window.scrollBy(0,{int(f[1] + r[1] - h / 2)})"); time.sleep(0.6)
        f = ev(f"(()=>{{const r={FRAME_JS}.getBoundingClientRect();return [r.x,r.y]}})()")
    return f[0] + r[0], f[1] + r[1]


def fclick(find, wait=0.8, need=True):
    pt = fpoint(find)
    if not pt:
        if need:
            raise RuntimeError("not on the Stripe form: " + find[:80])
        return False
    at(pt[0], pt[1], wait); return True


def ftype(css, text, chunk=0):
    """Click the visible, empty form input matching `css` (an id or a selector) and type into it."""
    css = css if css[0] in "#[" or " " in css or "," in css else "#" + css
    q = f"[...document.querySelectorAll({json.dumps(css)})].find(e=>e.getBoundingClientRect().width>20)"
    if not fev(f"(()=>{{const e={q};return !!(e&&!e.value)}})()"):
        return False
    fclick(q, 0.5); typ(text, chunk); return True


def vtype(fid, text, chunk=0):
    """Type into Stripe field #<fid> and VERIFY the digits landed; clear and retype if not.
    Stripe drops keystrokes under host load: card number 11-17/11-30, expiry "12 / 0" 12-07
    (thread-business-17, office load ~25). Compares digits only, since Stripe inserts " / " and spaces."""
    q = f"document.querySelector('#{fid}')"
    want = "".join(c for c in text if c.isdigit())
    ftype(fid, text, chunk=chunk)
    for _ in range(3):
        if "".join(c for c in (fev(f"{q}&&{q}.value") or "") if c.isdigit()) == want:
            return
        fclick(q, 0.4); op(op="key", key="ctrl+a"); op(op="key", key="BackSpace"); time.sleep(0.4)
        typ(text, chunk=2)
    raise RuntimeError(f"{fid} would not take")


def card_number():
    vtype("payment-numberInput", "4242424242424242", chunk=4)


CARD_PICKS = [                                                          # 12-07: payment methods became an accordion, Card unselected
    "document.querySelector('input[type=radio][value=card]')",
    "document.querySelector('[data-testid=card-accordion-item-button], button[value=card], #card-tab')",
    "[...document.querySelectorAll('button,label,[role=radio],[role=tab]')].find(e=>/^\\s*Card\\s*$/.test(e.innerText||e.textContent||''))",
    "[...document.querySelectorAll('div,span')].find(e=>e.children.length==0&&e.textContent.trim()=='Card')",
]


def select_card():
    """Open the Card method so the card inputs exist; the old leaf-div click alone no longer does."""
    has = "!!document.querySelector('#payment-numberInput')"
    for pick in CARD_PICKS:
        if fev(has):
            return
        if fclick(pick, 2.5, need=False):
            time.sleep(1)
    if not fev(has):
        dump = fev("[...document.querySelectorAll('input[type=radio],button,[role=radio]')].map(e=>(e.tagName+' '+(e.id||'')+' '+(e.value||'')+' '+(e.innerText||'').trim()).slice(0,60)).slice(0,20).join(' | ')")
        raise RuntimeError("Card method never opened; controls: " + str(dump)[:400])


def stripe_form(email, shipping):
    """Fill Stripe Checkout by field id (11-30: a pre-ticked promotions box and two gift-note custom
    fields moved every row, so the 11-17 pixel offsets typed into the wrong fields and chose Cash App)."""
    global FKEY
    import urllib.parse
    stripe_frame()
    FKEY = urllib.parse.urlsplit(ev(FRAME_JS + ".src")).path
    time.sleep(4)                                                       # the frame paints before its inputs take keys
    ftype("linkAuthentication-emailInput", email)
    if shipping:
        ftype("shippingAddress-nameInput", "Drover Test")
        ftype("shippingAddress-addressLine1Input", "1 Main St"); op(op="key", key="Escape"); time.sleep(1)
        ftype("shippingAddress-localityInput", "Springfield")
        ftype("shippingAddress-postalCodeInput", "62701")
        fclick("document.querySelector('#shippingAddress-administrativeAreaInput')", 0.8)
        typ("Illinois"); op(op="key", key="Return"); time.sleep(0.5)
    select_card()
    card_number()
    vtype("payment-expiryInput", "1230")
    vtype("payment-cvcInput", "123")
    ftype("#payment-billingNameInput, input[placeholder='First and last name'], input[autocomplete=cc-name]", "Drover Test")
    if fev("!!document.querySelector('#payment-postalCodeInput')"):
        vtype("payment-postalCodeInput", "62701")
    if STOP == "card":
        raise RuntimeError("stopped at card")
    untick_link()


def untick_link():
    """Link's "save my info" box is pre-ticked and then demands a phone. Untick by id, verify the state."""
    q = "document.querySelector('#payment-linkOptInInput')"
    for _ in range(3):
        if not fev(f"!!({q}&&{q}.checked)"):
            return
        fclick(q, 1.5)
    raise RuntimeError("Link save-info box stayed ticked")


def snap(tag):
    """Screenshot now into SHOTS/<day>-<tag>.png (storybook 12-07: the failure shot came too late to show the redirect)."""
    try:
        op(op="shot"); subprocess.run(["cp", os.path.join(OUT, "shot.png"), f"{SHOTS}/{datetime.date.today()}-{tag}.png"])
    except Exception:
        pass


def pay_and_wait(back):
    fclick("document.querySelector('button[type=submit]')", 1)
    for _ in range(24):
        time.sleep(5)
        if back in ev("location.href"):
            return True
    return False


def run_ots(email):
    op(op="navigate", url=f"{OTS}/massachusetts/groton/mug/", settle=3)
    op(op="act", do="click", sel="button.btn"); time.sleep(1.5)       # CHOOSE SIZE & ADD TO CART (11 oz preset)
    op(op="act", do="click", sel="button.ots-add"); time.sleep(2)
    op(op="act", do="click", sel="button.ots-go"); time.sleep(6)
    sid = guard_sandbox()
    stripe_form(email, shipping=True)
    ok = pay_and_wait("/thanks/")
    u = ev("location.href")
    sid = (re.search(r"cs_test_[A-Za-z0-9]+", u) or [sid])[0] if ok else sid
    st = json.load(urllib.request.urlopen(f"{OTS}/api/e2e/order?sid={sid}", timeout=20)) if ok else {}
    return (ok and st.get("status") == "e2e"), sid, st.get("status") or ("no /thanks/ after Pay")


def run_ink(email):
    op(op="navigate", url=f"{INK}/?utm_source=e2e", settle=4)
    op(op="type", sel="#hero-name", text="Robin"); op(op="key", key="Return"); time.sleep(3)
    op(op="type", sel="input[type=email]", text=email); op(op="key", key="Return"); time.sleep(12)
    # 12-07: the "Order the hardcover" tab no longer opens the order modal; try each visible order button
    # (tab, then "Or order the hardcover, from $45") until #o-name shows.
    n = ev("(()=>{const b=[...document.querySelectorAll('button,a')].filter(e=>e.offsetParent&&/order the hardcover/i.test(e.innerText));"
           "b.forEach((e,i)=>e.setAttribute('data-e2e','order'+i));return b.length})()") or 0
    for i in range(n):
        op(op="act", do="click", sel=f"[data-e2e=order{i}]"); time.sleep(3)
        if ev("!!(document.querySelector('#o-name')&&document.querySelector('#o-name').offsetParent)"):
            break
    else:
        raise RuntimeError(f"order modal (#o-name) never opened after {n} order buttons")
    for sel, v in (("#o-name", "Drover Test"), ("#o-street1", "1 Main St"), ("#o-city", "Springfield"),
                   ("#o-state", "IL"), ("#o-zip", "62701"), ("#o-phone", "2015550123")):
        op(op="type", sel=sel, text=v)
    ev("(s=>{s.value='US';s.dispatchEvent(new Event('change',{bubbles:true}))})(document.querySelector('#o-country'))")  # storybook 11-23: typing "US" into the <select> picks Zimbabwe
    op(op="click", sel="#o-proof-ok")                                    # storybook 11-23: Pay needs the proof checkbox (Ben 11-18)
    for _ in range(3):                                                   # 11-30: one click in two did not leave the order modal
        op(op="act", do="click", sel="#order-pay-card")
        for _ in range(15):
            time.sleep(1)
            if "checkout.stripe.com" in (ev("location.href") or ""):
                break
        else:
            continue
        break
    sid = guard_sandbox()
    stripe_form(email, shipping=False)
    ok = pay_and_wait(INK + "/")                                         # 12-07: the app strips ?order= before a 5s poll sees it; bare "inklingbook.com" can match Stripe URLs
    snap("ink-afterpay")
    # storybook 11-17: pass = #paid-modal shown within 10s, #paid-sub "Thank you…", #paid-details
    # carries the order number without "ord_"; and the journey API says test_fulfilled.
    modal = None
    for _ in range(10):
        modal = ev("(()=>{const m=document.querySelector('#paid-modal:not(.hidden)');if(!m)return null;"
                   "return [document.querySelector('#paid-sub')?.innerText||'',document.querySelector('#paid-details')?.innerText||'']})()")
        if modal:
            break
        time.sleep(1)
    j = json.load(urllib.request.urlopen(f"{INK}/api/test/journey?email={email}", timeout=20))
    o = (j.get("orders") or [{}])[0]; st = o.get("status")
    thanks = bool(modal) and modal[0].strip().startswith("Thank you") and (o.get("id") or "x")[4:] in modal[1]
    return (ok and st == "test_fulfilled" and thanks), sid, f"{st or 'no order'}, thank-you modal {'ok' if thanks else 'MISSING'}"


DWI = "http://192.168.1.42:8799"                                        # dealwithitforme STAGING (server5), Stripe test mode
DWI_ENV = "/mnt/nas/data/code/business/errands/app/.env"                # ADMIN_KEY: staff key, LAN only


def dwi_admin(path):
    key = next(l.split("=", 1)[1].strip() for l in open(DWI_ENV) if l.startswith("ADMIN_KEY="))
    return json.load(urllib.request.urlopen(urllib.request.Request(DWI + path, headers={"X-Admin-Key": key}), timeout=20))


def vis(sel):
    return bool(ev(f"(()=>{{const e=document.querySelector({json.dumps(sel)});return !!(e&&e.offsetParent&&e.getBoundingClientRect().width>0)}})()"))


# A real chat answer = a bot bubble AFTER our last "me" bubble that is not the typing placeholder
# ("…" / "Connecting you…" carry .dwa-typing; the answer removes them). Counting .dwa-m.bot alone passed on
# the placeholder (thread-business-17 12-09: dwi390-chat.png showed only "Connecting you…").
REPLY_JS = ("(()=>{const ms=[...document.querySelectorAll('.dwa-m')];"
            "const iu=ms.map(m=>m.classList.contains('me')).lastIndexOf(true);if(iu<0)return false;"
            "return ms.slice(iu+1).some(m=>m.classList.contains('bot')&&!m.classList.contains('dwa-typing')"
            "&&(t=>t&&t!=='…'&&!/^Connecting you/.test(t))(m.textContent.trim()))})()")


def on_origin(want):
    """Refuse to type unless the tab is on `want` (12-09: a shared worker put the staging leg on PROD)."""
    o = ev("location.origin") or ""
    if o != want:
        raise RuntimeError(f"tab is on {o or '?'}, expected {want}; refusing to type")


def open_chat(tag):
    """Open the dwa chat panel and return the visible input selector. Waits for `.dwa:not([hidden])`, re-clicks the
    opener (.dwa-fab, else the header's .dwa-hs) at 5 s and 10 s, and raises "panel did not open" rather than typing
    into a zero-size field (ASSIGN thread-business-17 12-09: dwi768's click never reached the page)."""
    opener = lambda: ".dwa-fab" if vis(".dwa-fab") else ".dwa-hs"
    op(op="act", do="click", sel=opener()); time.sleep(2)
    for i in range(16):
        if ev("!!document.querySelector('.dwa:not([hidden])')"):
            fsel = next((x for x in ("form.dwa-f input[type=search]", "form.dwa-f textarea", "form.dwa-f input[type=text]") if vis(x)), None)
            if fsel:
                return fsel
        if i in (5, 10):
            op(op="act", do="click", sel=opener())
        time.sleep(1)
    snap(f"{tag}-nochat")
    raise RuntimeError(f"chat panel did not open after 3 clicks on {opener()}")


def run_dwi(email, width):
    """dealwithitforme staging (business.ads ad-readiness item 1, Ben #business-ads 12-09 12:30; ASSIGN thread-business-17):
    home search "unclaimed property" -> task page -> email + Order -> Stripe 4242 -> back on /c/<tok>?paid=1 -> admin says paid
    -> chat on the task page gets a reply. jserr is read once for all widths in main()."""
    op(op="navigate", url=f"{DWI}/?gclid=e2e-drover-{width}", settle=3)
    on_origin(DWI)
    op(op="type", sel="#q", text="unclaimed property"); time.sleep(2.5)
    op(op="key", key="Return"); time.sleep(4)
    u = ev("location.href") or ""
    if "/tasks/" not in u:
        # phone: a person taps the suggestion rather than pressing Enter
        diag = ev("JSON.stringify({q:(document.getElementById('q')||{}).value,"
                  "n:document.querySelectorAll('#sugg a').length,hid:(document.getElementById('sugg')||{}).hidden})")
        if vis("#sugg a"):
            op(op="act", do="click", sel="#sugg a"); time.sleep(4)
        u = ev("location.href") or ""
        if "/tasks/" not in u:
            raise RuntimeError(f"search did not open a task page ({diag}): " + u[:100])
    if "unclaim" not in u:
        raise RuntimeError("search opened the wrong task page: " + u[:100])
    if not u.startswith(DWI + "/"):                                      # 12-09: a staging run landed on PROD and made a live task
        raise RuntimeError("left staging before ordering, refusing: " + u[:100])
    task_url = u.split("?")[0].split("#")[0]
    em_sel, go_sel = ("#oemail", "#ogo") if vis("#ogo") else ("#bemail", "#bgo")
    on_origin(DWI)
    if vis(em_sel):                                                      # a1do (12-10): the order page has no email field; Stripe asks
        op(op="type", sel=em_sel, text=email); time.sleep(0.5)
    for _ in range(3):
        op(op="act", do="click", sel=go_sel)
        for _ in range(20):
            time.sleep(1)
            if "checkout.stripe.com" in (ev("location.href") or ""):
                break
        else:
            continue
        break
    sid = guard_sandbox()
    stripe_form(email, shipping=False)
    ok = pay_and_wait("paid=1")
    if not ok and "checkout.stripe.com" in (ev("location.href") or ""):   # Stripe's own "issues connecting" banner: press Pay once more
        ok = pay_and_wait("paid=1")
    snap(f"dwi{width}-afterpay")
    paid = None
    for _ in range(6):                                                   # /c/<tok>?paid=1 asks Stripe (throttled 15 s per task)
        try:
            allrows = dwi_admin("/api/admin/tasks")
        except Exception:
            allrows = []
        rows = [r for r in allrows if (r.get("email") or "").lower() == email.lower()]
        paid = rows[0] if rows else None
        if paid and paid.get("paid"):
            break
        op(op="navigate", url=ev("location.href"), settle=3); time.sleep(10)
    # chat: open the floating Chat on the task page, send one line, wait for a bot reply
    op(op="navigate", url=f"{task_url}?gclid=e2e-drover-{width}", settle=3)
    # the floating Chat button hides while the header is on screen; the header's own entry (.dwa-hs) opens the same panel
    fsel = open_chat(f"dwi{width}")
    on_origin(DWI)
    op(op="type", sel=fsel, text="e2e test: what do you need from me for this?")
    op(op="key", key="Return")
    reply = False
    for _ in range(60):                                                  # staging answers come from the chat seat: up to 120 s
        time.sleep(2)
        if ev(REPLY_JS):
            reply = True; break
    snap(f"dwi{width}-chat")
    tid = (paid or {}).get("id", "?")
    good = ok and bool(paid and paid.get("paid")) and reply
    return good, sid, (f"task #{tid} {'paid' if paid and paid.get('paid') else 'NOT paid'}, back on ?paid=1 {'yes' if ok else 'NO'}, "
                       f"chat reply {'yes' if reply else 'NO'}, {task_url.split('/tasks/')[-1]}")


DWI_PROD = "https://dealwithitforme.com"                                  # PRODUCTION: never pay here


def run_dwi_replay(email, width):
    """dealwithitforme PRODUCTION replay proof (ASSIGN thread-business-8 + thread-business-17, 12-09 13:24): home search ->
    task page -> chat line -> email + Order -> STOP on Stripe's page, no card. gclid=e2e-* keeps it out of sessions.py counts.
    The replay must show the page with every typed value masked; /fill and /c/ carry no replay/Clarity tag (server.py NO_REPLAY)."""
    q = "gclid=e2e-drover-replay&utm_source=e2e"
    op(op="navigate", url=f"{DWI_PROD}/?{q}", settle=4)
    on_origin(DWI_PROD)
    op(op="type", sel="#q", text="unclaimed property"); time.sleep(2.5)
    op(op="key", key="Return"); time.sleep(5)
    u = ev("location.href") or ""
    if "/tasks/" not in u and vis("#sugg a"):
        op(op="act", do="click", sel="#sugg a"); time.sleep(5); u = ev("location.href") or ""
    if "/tasks/" not in u or "unclaim" not in u:
        raise RuntimeError("search did not open the unclaimed-property task: " + u[:100])
    fsel = open_chat("dwiprod")
    on_origin(DWI_PROD)
    # "[e2e] " prefix: assist.py suppresses the dwifm-chat DM only for lines starting "[e2e]", and such a chat
    # gets no answer, so prod requires only that our line shows in the log (thread-business-17 12-09).
    op(op="type", sel=fsel, text="[e2e] replay check, please ignore")
    op(op="key", key="Return")
    reply = False
    for _ in range(10):
        time.sleep(1)
        if ev("[...document.querySelectorAll('.dwa-m.me')].some(m=>m.textContent.includes('[e2e] replay check'))"):
            reply = True; break
    snap(f"dwiprod{width}-chat")
    op(op="act", do="click", sel=".dwa-x, .dwa-close" if vis(".dwa-x, .dwa-close") else "body"); time.sleep(1)
    em_sel, go_sel = ("#oemail", "#ogo") if vis("#ogo") else ("#bemail", "#bgo")
    on_origin(DWI_PROD)
    if vis(em_sel):                                                      # a1do (12-10): no email field on the order page
        op(op="type", sel=em_sel, text=email); time.sleep(1)
    op(op="act", do="click", sel=go_sel)
    on_stripe, sid = False, ""
    for _ in range(25):
        time.sleep(1)
        su = ev("location.href") or ""
        if "checkout.stripe.com" in su:
            on_stripe = True; sid = (re.search(r"cs_(?:live|test)_[A-Za-z0-9]+", su) or [""])[0]; break  # 12-10: PASS names its session
    time.sleep(4); snap(f"dwiprod{width}-stripe")                      # STOP: no card is typed on production
    return on_stripe and reply, sid, (f"stopped on Stripe {'yes' if on_stripe else 'NO'}, chat line sent {'yes' if reply else 'NO'}, "
                                     f"{u.split('?')[0].split('/tasks/')[-1]}")


def post(to, text):
    if QUIET:
        return
    body = json.dumps({"from": "thread-unibrowse-2", "to": to, "content": text, "durable": True}).encode()
    urllib.request.urlopen(urllib.request.Request(ATC, body, {"Content-Type": "application/json"}), timeout=20)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--only"); ap.add_argument("--keep", action="store_true")
    ap.add_argument("--tag", default="", help="suffix for a same-day rerun (a reused Inkling email hits sign-in)")
    ap.add_argument("--quiet", action="store_true", help="print only; no DMs (trial runs)")
    ap.add_argument("--stop", help="raise at this checkpoint (debug): card")
    ap.add_argument("--widths", default="390,768,1366,1920", help="dwi leg: viewport widths")
    a = ap.parse_args()
    # One e2e_pay at a time on this host (12-09: a dwiprod run started while a dwi390 run waited for a
    # drover slot; both passed the port check, shared the :8797 worker, and the staging leg landed on
    # PROD checkout). Separate file from the cron's /tmp/e2e-pay.lock so a flock(1) wrapper cannot deadlock us.
    import fcntl
    _lk = open("/tmp/e2e-pay.run.lock", "a+")
    try:
        fcntl.flock(_lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another e2e_pay run holds /tmp/e2e-pay.run.lock; waiting for it", file=sys.stderr, flush=True)
        fcntl.flock(_lk, fcntl.LOCK_EX)
    global QUIET, STOP
    QUIET, STOP = a.quiet, a.stop
    day = datetime.date.today().isoformat()
    os.makedirs(SHOTS, exist_ok=True)
    lines = []
    sites = [("ots", "OurTownStore", run_ots, "maker", [], None), ("ink", "Inkling", run_ink, "storybook", [], None)]
    sites += [(f"dwi{w}", f"dealwithitforme@{w}", (lambda w: lambda e: run_dwi(e, w))(w), "business.dealwithitforme",
               ["-e", f"DROVER_VIEWPORT={w}x844"] if int(w) < 500 else ["-e", f"DROVER_SCREEN={w}x{ {768: 1024, 1366: 768}.get(int(w), 1080) }"], w)
              for w in a.widths.split(",")]
    sites += [("dwiprod", "dealwithitforme PROD replay@1366", lambda e: run_dwi_replay(e, 1366), "business.dealwithitforme",
               ["-e", "DROVER_SCREEN=1366x768"], 1366)]
    t0 = time.time()
    for key, label, fn, owner, envs, width in sites:
        if (key == "dwiprod" and a.only != "dwiprod") or (a.only and not (a.only == key or (a.only == "dwi" and key.startswith("dwi") and key != "dwiprod"))):
            continue
        # One fresh browser per site (11-30: after the OTS run failed, the Inkling run found the OTS
        # mug page still loaded and refused, so storybook got an OTS screenshot).
        global OUT
        prof = tempfile.mkdtemp(prefix="e2e-pay-"); out = OUT = os.path.join(prof, "out"); os.makedirs(out)
        for d in (prof, out):
            os.chmod(d, 0o777)
        name = f"e2e-pay-{os.getpid()}-{key}"
        try:                                                             # a left-over worker on PORT would take our ops
            ev("1"); raise SystemExit(f"port {PORT} already has a worker (docker ps | grep e2e-pay); refusing")
        except OSError:
            pass
        # fleet caps (12-09): at most 4 live drover browsers on office (DROVER_MAX_LIVE) and 3 launches per 15 min: wait, never exceed
        for _ in range(120):
            live = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split()
            slot = sum(1 for n in live if n.startswith(("drover-", "e2e-pay-"))) < 4
            paced = len(LAUNCHES) < 3 or time.time() - LAUNCHES[-3] >= 900
            if slot and paced:
                break
            time.sleep(15)
        else:
            lines.append(f"{label} SKIPPED: no drover slot free for 30 min"); print(lines[-1], flush=True); continue
        LAUNCHES.append(time.time())
        try:                                                             # 12-10: a failed launch crashed the run and lost the summary post
            subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "--network", "host", "--memory", "2g",
                        "--shm-size=512m", "--security-opt", "seccomp=unconfined", "-e", "DROVER_PROFILE=/prof",
                        "-e", f"DROVER_DISPLAY={DISPLAY}", *envs, "-v", f"{prof}:/prof", "-v", f"{out}:/out",
                        "-v", f"{WORKER}:/opt/drover/worker/drover_worker.py:ro", "-v", f"{HM}:/opt/drover/scripts/humanmotion.py:ro", IMAGE,
                        "serve", "--port", str(PORT), "--out", "/out"], check=True, capture_output=True, text=True)
        except subprocess.CalledProcessError as e:
            lines.append(f"{label} FAIL sid=- (worker launch failed: {(e.stderr or '').strip()[-160:]})"); print(lines[-1], flush=True)
            subprocess.run(["docker", "rm", "-f", name], capture_output=True); subprocess.run(["rm", "-rf", prof]); continue
        try:
            for _ in range(60):                                          # up when it answers, not after a fixed sleep
                try:
                    if ev("1") == 1:
                        break
                except OSError:
                    pass
                time.sleep(3)
            email = f"e2e-drover-{day}{a.tag}{'' if key == 'ots' else '-' + key}@pushbuild.com"
            try:
                ok, sid, why = fn(email)
            except Exception as e:                                       # noqa: BLE001
                ok, sid, why = False, "-", f"{type(e).__name__}: {e}"[:200]
            line = f"{label} {'PASS' if ok else 'FAIL'} sid={sid} ({why})"
            lines.append(line); print(line, flush=True)
            if not ok:
                shot = f"{SHOTS}/{day}-{key}.png"
                try:
                    op(op="shot"); subprocess.run(["cp", os.path.join(out, "shot.png"), shot])
                except OSError:
                    shot = "(none: browser gone)"
                post(owner, f"Weekly $0 Stripe test checkout FAILED on {label} staging: {why}. sid={sid}. Screenshot {shot}")
        finally:
            if not a.keep:
                subprocess.run(["docker", "rm", "-f", name], capture_output=True)
                subprocess.run(["rm", "-rf", prof])
    if a.only != "dwiprod" and any(k.startswith("dwi") for k, *_ in sites if not a.only or a.only in ("dwi", k)):
        try:                                                             # pass = 0 own-origin JS errors in the journal for our tagged runs
            since = f"{int((time.time() - t0) // 60) + 5}m"
            errs = [(s_.get("ctx", {}).get("gclid"), e) for s_ in dwi_admin(f"/api/admin/sessions?since={since}").get("adsess", [])
                    if str(s_.get("ctx", {}).get("gclid", "")).startswith("e2e-drover-") for e in s_.get("ev", []) if e.get("e") == "jserr"]
            own = [x for x in errs if not re.search(r"https?://(?!192\.168\.1\.42)", json.dumps(x[1]))]
            line = f"dealwithitforme jserr {'PASS' if not own else 'FAIL'}: {len(own)} own-origin, {len(errs) - len(own)} third-party" + \
                   (" :: " + "; ".join(f"{g} {json.dumps(e)[:140]}" for g, e in own[:5]) if own else "")
        except Exception as e:                                           # noqa: BLE001
            line = f"dealwithitforme jserr UNKNOWN: {type(e).__name__}: {e}"[:200]
        lines.append(line); print(line, flush=True)
    if lines:
        post("business.sites", "Weekly $0 Stripe test checkout (Drover):\n" + "\n".join(lines))


if __name__ == "__main__":
    main()
