#!/usr/bin/env python3
"""Sign up a Reddit account in a Slipway phone container, then hand the session to drover.

Usage:
  reddit-signup-via-container.py start  <prof> [--seat S]          # -> CODE-PAGE <cid>
  reddit-signup-via-container.py finish <prof> <code> [--seat S]   # -> SIGNED-IN <name>

<prof> is a drover profile name (e.g. reddit-whereweserved). Credentials come from
/mnt/nas/data/.secrets/<prof>.env (LOGIN, EMAIL, PASSWORD). The PASSWORD value is read
in-process and typed through browser_realistic_type; it is never printed or put on argv.

Phase 1 (start): drover handoff start --no-notify on /register, enter EMAIL, Continue,
and leave the container OPEN on the 6-digit code page. Reddit mails the code to EMAIL.
Phase 2 (finish): enter the code, set username LOGIN, type PASSWORD, submit. Seen 12-12:
the container can die on the final submit, after the account is already created. If that
happens, open a fresh container on /login and sign in. Then confirm /api/me.json,
`drover handoff finish`, and confirm /api/me.json inside drover.

Phone containers passed Reddit's reCAPTCHA (enterprise, invisible) with no grid on 12-12;
the drover lane got an image grid. This script does not solve grids: if a visible
challenge appears it stops and says so.
"""
import argparse, json, os, subprocess, sys, tempfile, time

FLOWS = "/mnt/nas/data/code/drover/drover/flows"
sys.path.insert(0, FLOWS)
import handoff  # noqa: E402

DROVER = os.path.join(FLOWS, "drover")
PROFILES = "/mnt/nas/data/.secrets/drover-profiles/"
SECRETS = "/mnt/nas/data/.secrets/"

# Walk every shadow root; list visible inputs/buttons with their rects (never a password value).
INSPECT_JS = r"""(()=>{const out=[];const walk=(root)=>{root.querySelectorAll('*').forEach(e=>{
if(e.shadowRoot)walk(e.shadowRoot);if(['INPUT','BUTTON','IFRAME'].includes(e.tagName)){const r=e.getBoundingClientRect();
if(r.width>0)out.push({tag:e.tagName,name:e.name||e.id||'',text:(e.innerText||e.placeholder||'').slice(0,30),
src:(e.src||'').slice(0,80),x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2),w:Math.round(r.width),h:Math.round(r.height)})}})};
walk(document);const helps=[];const w2=(root)=>{root.querySelectorAll('[slot=helper-text],[role=alert],faceplate-form-helper-text')
.forEach(e=>{const t=e.textContent.trim();if(t)helps.push(t.slice(0,100))});root.querySelectorAll('*').forEach(e=>{if(e.shadowRoot)w2(e.shadowRoot)})};
w2(document);return JSON.stringify({url:location.href,text:document.body.innerText.slice(0,600),els:out,helps})})()"""

SELECT_JS = r"""(()=>{let f=null;const w=(r)=>r.querySelectorAll('*').forEach(e=>{if(e.shadowRoot)w(e.shadowRoot);
if(e.tagName=='INPUT'&&e.name=='%s')f=e});w(document);if(!f)return 'none';f.focus();f.select();return 'ok'})()"""

FOCUSED_JS = r"""(()=>{let a=document.activeElement;while(a&&a.shadowRoot&&a.shadowRoot.activeElement)a=a.shadowRoot.activeElement;return a?a.name:''})()"""

ME_JS = r"""(()=>{const x=new XMLHttpRequest();x.open('GET','/api/me.json',false);x.send();
try{const d=JSON.parse(x.responseText).data;return d&&d.name?d.name:''}catch(e){return ''}})()"""


def env(prof):
    out = {}
    with open(os.path.join(SECRETS, prof + ".env")) as fh:
        for line in fh:
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


class Box:
    def __init__(self, cid):
        self.cid = cid

    def mcp(self, tool, **kw):
        a = {"extensionId": self.cid, "tabTarget": 1}
        a.update(kw)
        return handoff.sm.mcp(tool, a)

    def ev(self, js):
        return self.mcp("browser_evaluate", expression=js)

    def alive(self):
        try:
            self.ev("1")
            return True
        except SystemExit:
            return False

    def page(self):
        return json.loads(self.ev(INSPECT_JS))

    def find(self, pg, tag, name=None, text=None):
        for e in pg["els"]:
            if e["tag"] == tag and (name is None or e["name"] == name) and (text is None or text in e["text"]):
                return e
        return None

    def tap(self, e):
        self.mcp("browser_realistic_click", x=e["x"], y=e["y"])

    def type(self, text):
        r = self.mcp("browser_realistic_type", text=text)
        if "Typed" not in str(r):
            raise SystemExit("⛔ type failed")

    def fill(self, name, text, select=True):
        pg = self.page()
        e = self.find(pg, "INPUT", name)
        if not e:
            raise SystemExit("⛔ no input %r on %s" % (name, pg["url"]))
        self.tap(e)
        if select:
            self.ev(SELECT_JS % name)
        if name not in str(self.ev(FOCUSED_JS)):
            raise SystemExit("⛔ input %r did not take focus" % name)
        self.type(text)

    def submit(self, label):
        pg = self.page()
        btns = [e for e in pg["els"] if e["tag"] == "BUTTON" and label in e["text"] and e["y"] > 0]
        if not btns:
            raise SystemExit("⛔ no %r button on %s" % (label, pg["url"]))
        self.tap(btns[-1])

    def wait_for(self, pred, secs=20):
        end = time.time() + secs
        pg = None
        while time.time() < end:
            time.sleep(2)
            try:
                pg = self.page()
            except SystemExit:
                return None  # container gone
            if pred(pg):
                return pg
        return pg


def visible_challenge(pg):
    # An image grid opens a bframe iframe; the invisible anchor badge alone is normal.
    return any("recaptcha" in e["src"] and "bframe" in e["src"] and e["h"] > 100 for e in pg["els"])


def drover(*args, timeout=400):
    r = subprocess.run([DROVER, *args], capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def handoff_start(prof, seat, url):
    rc, out = drover("handoff", "start", prof, "--seat", seat, "--url", url, "--no-notify")
    cid = handoff._read_state(PROFILES + prof).get("container")
    if "HANDED OFF" not in out or not cid:
        raise SystemExit("⛔ handoff start failed:\n" + out[-600:])
    return Box(cid)


def handoff_finish(prof, seat):
    rc, out = drover("handoff", "finish", prof, "--seat", seat)
    return out.strip().splitlines()[-3:] if out.strip() else []


def drover_me(prof, seat):
    steps = [{"do": "nav", "url": "https://www.reddit.com/"}, {"do": "wait", "seconds": 4},
             {"do": "eval", "js": ME_JS, "as": "me"}]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(steps, fh)
        path = fh.name
    try:
        rc, out = drover("run", prof, "--seat", seat, "--steps", path)
    finally:
        os.remove(path)
    for line in out.splitlines():
        if line.startswith("READ[me]:"):
            return line.split(":", 1)[1].strip().strip('"')
    return ""


def cmd_start(prof, seat):
    e = env(prof)
    box = handoff_start(prof, seat, "https://www.reddit.com/register/")
    try:
        pg = box.page()
        if visible_challenge(pg):
            raise SystemExit("⛔ visible reCAPTCHA on /register in %s" % box.cid)
        box.fill("email", e["EMAIL"], select=False)
        box.submit("Continue")
        pg = box.wait_for(lambda p: box.find(p, "INPUT", "code") or visible_challenge(p))
        if pg is None:
            raise SystemExit("⛔ container %s died after email submit" % box.cid)
        if visible_challenge(pg):
            raise SystemExit("⛔ visible reCAPTCHA after email submit in %s" % box.cid)
        if not box.find(pg, "INPUT", "code"):
            raise SystemExit("⛔ no code page: %s" % pg["text"][:200])
    except SystemExit as err:
        print(err)
        print("\n".join(handoff_finish(prof, seat)))
        sys.exit(1)
    print("CODE-PAGE", box.cid)


def login_recover(prof, seat, e):
    box = handoff_start(prof, seat, "https://www.reddit.com/login/")
    box.fill("username", e["LOGIN"], select=False)
    box.fill("password", e["PASSWORD"], select=False)
    box.submit("Log In")
    box.wait_for(lambda p: "/login" not in p["url"], 25)
    return box


def cmd_finish(prof, code, seat):
    e = env(prof)
    cid = handoff._read_state(PROFILES + prof).get("container")
    if not cid:
        raise SystemExit("⛔ no open container recorded for %s; run start first" % prof)
    box = Box(cid)
    name = ""
    try:
        box.fill("code", code, select=False)
        box.submit("Continue")
        pg = box.wait_for(lambda p: box.find(p, "INPUT", "username"))
        if pg is None or not box.find(pg, "INPUT", "username"):
            raise SystemExit("⛔ no username page after code: %s" % ((pg or {}).get("text", "container gone")[:200]))
        box.fill("username", e["LOGIN"], select=True)
        time.sleep(3)
        helps = " | ".join(box.page()["helps"])
        if "taken" in helps.lower() or "not available" in helps.lower():
            raise SystemExit("⛔ username %s unavailable: %s" % (e["LOGIN"], helps[:150]))
        box.fill("password", e["PASSWORD"], select=False)
        time.sleep(1)
        box.submit("Continue")
        time.sleep(8)
        if box.alive():
            pg = box.wait_for(lambda p: "/register" not in p["url"], 20)
            # interest/onboarding pickers: Skip if offered
            for _ in range(3):
                if pg is None:
                    break
                skip = box.find(pg, "BUTTON", text="Skip")
                if not skip:
                    break
                box.tap(skip)
                pg = box.wait_for(lambda p: True, 4)
            if box.alive():
                name = box.ev(ME_JS).strip('"')
        if not name:
            print("container gone or not signed in after submit; recovering via /login")
            box = login_recover(prof, seat, e)
            name = box.ev(ME_JS).strip('"')
    except SystemExit as err:
        print(err)
        print("\n".join(handoff_finish(prof, seat)))
        sys.exit(1)
    print("phone /api/me name:", name or "(none)")
    print("\n".join(handoff_finish(prof, seat)))
    dname = drover_me(prof, seat)
    print("drover /api/me name:", dname or "(none)")
    if dname:
        print("SIGNED-IN", dname)
    else:
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=["start", "finish"])
    ap.add_argument("prof")
    ap.add_argument("code", nargs="?")
    ap.add_argument("--seat", default=os.environ.get("ATC_SUBSCRIBER_ID") or "unibrowse")
    a = ap.parse_args()
    os.environ["ATC_SUBSCRIBER_ID"] = a.seat
    handoff.sm.SEAT = a.seat
    if a.phase == "start":
        cmd_start(a.prof, a.seat)
    else:
        if not a.code:
            raise SystemExit("finish needs <code>")
        cmd_finish(a.prof, a.code, a.seat)


if __name__ == "__main__":
    main()
