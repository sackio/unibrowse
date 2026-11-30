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
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read() or b"{}")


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
    u, t = ev("location.href"), ev("document.body.innerText")
    if "cs_test_" not in u or "Sandbox" not in (t or ""):
        raise RuntimeError("NOT a Stripe sandbox checkout, refusing to pay: " + u[:80])
    return re.search(r"cs_test_[A-Za-z0-9]+", u).group(0)


def card(fx, y_number, y_after_cvc_name=None, zip_y=None):
    """Card number / expiry / CVC at y_number and y_number+38; optional name + ZIP rows."""
    at(fx + 122, y_number); typ("4242424242424242", chunk=4)
    at(fx + 102, y_number + 38); typ("1230")
    at(fx + 262, y_number + 38); typ("123")
    if y_after_cvc_name:
        at(fx + 192, y_after_cvc_name); typ("Drover Test")
    if zip_y:
        at(fx + 192, zip_y); typ("62701")


def frame_bottom():
    op(op="click_at", x=700, y=700); op(op="key", key="End"); time.sleep(1.2)
    return ev("(()=>{const f=[...document.querySelectorAll('iframe')].find(f=>f.title=='Secure embedded form frame');"
              "const r=f.getBoundingClientRect();return [r.x, r.bottom]})()")


def untick_link(above):
    """Link's "save my info" box is pre-ticked and then demands a phone. Scrolled to the end, it sits
    `above` px over the frame's bottom (measured 2026-11-17). A ticked box renders dark; check the
    pixel, since a click on it did not always take."""
    from PIL import Image
    for _ in range(3):
        x, bot = frame_bottom(); y = bot - above
        op(op="shot"); dark = sum(Image.open(SHOT()).convert("L").getpixel((int(x) + 27, int(y)))  for _ in [0]) < 128
        if not dark:
            return
        at(x + 27, y, 1.5)
    raise RuntimeError("Link save-info box stayed ticked")


def pay_and_wait(back):
    x, bot = frame_bottom()
    at(x + 194, bot - 30, 1)                                            # Pay: 30px over the frame's bottom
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
    fx, fy, _ = stripe_frame(); fx, fy = fx - 1028, fy - 44              # offsets from the 2026-11-17 layout
    X = lambda x: x + fx
    time.sleep(4)                                                       # the frame paints before its inputs take keys
    at(X(1220), 216 + fy, 1.5); typ(email)
    at(X(1220), 345 + fy); typ("Drover Test")
    at(X(1220), 421 + fy); typ("1 Main St"); op(op="key", key="Escape")
    at(X(1220), 497 + fy); typ("Springfield")
    at(X(1220), 573 + fy); typ("62701")
    at(X(1220), 535 + fy); typ("Illinois"); op(op="key", key="Return")
    at(X(1054), 792 + fy, 2)                                            # Card radio
    card(X(1028), 857 + fy)
    if STOP == "card":
        raise RuntimeError("stopped at card")
    untick_link(426)
    ok = pay_and_wait("/thanks/")
    u = ev("location.href")
    sid = (re.search(r"cs_test_[A-Za-z0-9]+", u) or [sid])[0] if ok else sid
    st = json.load(urllib.request.urlopen(f"{OTS}/api/e2e/order?sid={sid}", timeout=20)) if ok else {}
    return (ok and st.get("status") == "e2e"), sid, st.get("status") or ("no /thanks/ after Pay")


def run_ink(email):
    op(op="navigate", url=f"{INK}/?utm_source=e2e", settle=4)
    op(op="type", sel="#hero-name", text="Robin"); op(op="key", key="Return"); time.sleep(3)
    op(op="type", sel="input[type=email]", text=email); op(op="key", key="Return"); time.sleep(12)
    ev("[...document.querySelectorAll('button')].find(e=>e.offsetParent&&/Order the hardcover/.test(e.innerText))"
       ".setAttribute('data-e2e','order')")
    op(op="act", do="click", sel="[data-e2e=order]"); time.sleep(3)
    for sel, v in (("#o-name", "Drover Test"), ("#o-street1", "1 Main St"), ("#o-city", "Springfield"),
                   ("#o-state", "IL"), ("#o-zip", "62701"), ("#o-phone", "2015550123")):
        op(op="type", sel=sel, text=v)
    ev("(s=>{s.value='US';s.dispatchEvent(new Event('change',{bubbles:true}))})(document.querySelector('#o-country'))")  # storybook 11-23: typing "US" into the <select> picks Zimbabwe
    op(op="click", sel="#o-proof-ok")                                    # storybook 11-23: Pay needs the proof checkbox (Ben 11-18)
    op(op="act", do="click", sel="#order-pay-card"); time.sleep(8)
    sid = guard_sandbox()
    fx, fy, _ = stripe_frame(); fx -= 1028; fy -= 44
    time.sleep(4)
    at(1062 + fx, 318 + fy, 2)                                          # Card radio
    card(1028 + fx, 383 + fy, y_after_cvc_name=488 + fy, zip_y=595 + fy)
    untick_link(471)
    ok = pay_and_wait("inklingbook.com")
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
    a = ap.parse_args()
    global QUIET, STOP
    QUIET, STOP = a.quiet, a.stop
    day = datetime.date.today().isoformat()
    global OUT
    prof = tempfile.mkdtemp(prefix="e2e-pay-"); out = OUT = os.path.join(prof, "out"); os.makedirs(out)
    os.makedirs(SHOTS, exist_ok=True)
    for d in (prof, out):
        os.chmod(d, 0o777)
    name = "e2e-pay-" + str(os.getpid())
    subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "--network", "host", "--memory", "2g",
                    "--shm-size=512m", "--security-opt", "seccomp=unconfined", "-e", "DROVER_PROFILE=/prof",
                    "-e", f"DROVER_DISPLAY={DISPLAY}", "-v", f"{prof}:/prof", "-v", f"{out}:/out",
                    "-v", f"{WORKER}:/opt/drover/worker/drover_worker.py:ro", "-v", f"{HM}:/opt/drover/scripts/humanmotion.py:ro", IMAGE,
                    "serve", "--port", str(PORT), "--out", "/out"], check=True, capture_output=True)
    lines = []
    try:
        time.sleep(12)
        sites = [("ots", "OurTownStore", run_ots, "maker"), ("ink", "Inkling", run_ink, "storybook")]
        for key, label, fn, owner in sites:
            if a.only and a.only != key:
                continue
            email = f"e2e-drover-{day}{a.tag}{'' if key == 'ots' else '-ink'}@pushbuild.com"
            try:
                ok, sid, why = fn(email)
            except Exception as e:                                       # noqa: BLE001
                ok, sid, why = False, "-", f"{type(e).__name__}: {e}"[:200]
            line = f"{label} {'PASS' if ok else 'FAIL'} sid={sid} ({why})"
            lines.append(line); print(line, flush=True)
            if not ok:
                op(op="shot")
                shot = f"{SHOTS}/{day}-{key}.png"
                subprocess.run(["cp", os.path.join(out, "shot.png"), shot])
                post(owner, f"Weekly $0 Stripe test checkout FAILED on {label} staging: {why}. sid={sid}. Screenshot {shot}")
    finally:
        if not a.keep:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
            subprocess.run(["rm", "-rf", prof])
    if lines:
        post("business.sites", "Weekly $0 Stripe test checkout (Drover):\n" + "\n".join(lines))


if __name__ == "__main__":
    main()
