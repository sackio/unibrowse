#!/usr/bin/env python3
"""Free Proton Mail signup on a pinned drover profile (persona accounts, business.seo).

usage: proton_signup.py <profile> <vault.env> [--display "First Last"]

The vault file must exist first (account-secrets: save before you submit) and hold
LOGIN, PASSWORD and VERIFY_EMAIL_ALIAS (a fresh catch-all address that lands in the
ben@sack.io Gmail). Values travel by name and never print.

The human-verification code is the one step a script cannot read itself: the Gmail
MCP lives in the agent. The script writes <profile>-shots/proton-need-code, then waits
up to 10 min for the agent to write the 6 digits to <profile>-shots/proton-code
(gmail_workspace_search user_email=ben@sack.io query="to:<alias> newer_than:1h").

On success: the recovery kit PDF goes to /mnt/nas/data/.secrets/proton-<login>-recovery-kit.pdf,
RECOVERY_CODES (12 words) and RECOVERY_KIT are appended to the vault, and the landed Nord
server is printed so it can be pinned in profiles.json. Measured 2026-12-06 (persona-civic1).
"""
import os, re, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from live import Live  # noqa: E402

SECRETS = "/mnt/nas/data/.secrets"


def vault(path):
    return {k: v.strip() for k, v in (l.split("=", 1) for l in open(path).read().splitlines()
                                       if "=" in l and not l.startswith("#"))}


def main():
    a = sys.argv[1:]
    if len(a) < 2:
        sys.exit(__doc__)
    prof, envf = a[0], a[1]
    display = a[a.index("--display") + 1] if "--display" in a else None
    V = vault(envf)
    login = V["LOGIN"]
    shots = os.path.join(SECRETS, "drover-profiles", prof + "-shots")
    dl = os.path.join(shots, "downloads")
    need, codef = os.path.join(shots, "proton-need-code"), os.path.join(shots, "proton-code")
    for f in (need, codef):
        if os.path.exists(f):
            os.remove(f)

    with Live(prof, seat=os.environ.get("ATC_SUBSCRIBER_ID", "unibrowse"), egress="pinned", ttl_min=40) as s:
        def ev(js, t=120):
            return s.op("eval", expr=js, timeout=t).get("value")

        def wait_text(rx, secs=60):
            end = time.time() + secs
            while time.time() < end:
                t = ev("document.body.innerText") or ""
                if re.search(rx, t):
                    return t
                time.sleep(2)
            try:
                shot = s.shot("proton-timeout-%d.png" % int(time.time()))
            except Exception as e:
                shot = "shot failed: %s" % e
            raise SystemExit("timed out waiting for /%s/; shot %s; page: %s" % (rx, shot, (ev("document.body.innerText") or "")[:300]))

        def click_text(txt):
            r = s.act("click", {"sel": "button", "text": txt})
            if not r.get("ok"):
                raise SystemExit("could not click %r: %s" % (txt, str(r)[:200]))

        s.nav("https://account.proton.me/mail/signup?plan=free", settle=10)
        wait_text(r"Create your Proton account")
        # #username in the main document is an off-screen decoy; the real field is in this iframe.
        s.op("click_in", sel='iframe[title="Email address"]', fx=0.3, fy=0.5)
        s.op("type", text=login)
        for sel in ("#password", "#password-confirm"):
            s.act("click", sel)
            r = s.act("type", sel, value=V["PASSWORD"], clear=True, sensitive=True)
            if not r.get("ok"):
                raise SystemExit("password field %s did not take the value" % sel)
        s.act("click", "button[type=submit]")
        t = wait_text(r"No, thanks|Human Verification|already used|not available", 40)
        if re.search(r"already used|not available", t):
            raise SystemExit("username %s is taken" % login)
        if "No, thanks" in t:
            click_text("No, thanks")
        wait_text(r"Human Verification", 40)
        s.act("click", "#email")
        s.act("type", "#email", value=V["VERIFY_EMAIL_ALIAS"], clear=True)
        click_text("Get verification code")
        try:
            t = wait_text(r"Enter the verification code|Too many|try again later", 25)
        except SystemExit:
            # 12-07 energysaving x3: the click landed but the modal never advanced (button idle,
            # email filled). Submit from the field instead.
            s.act("click", "#email")
            s.op("key", key="Return")
            t = wait_text(r"Enter the verification code|Too many|try again later", 40)
        if not re.search(r"Enter the verification code", t):
            raise SystemExit("Proton refused to send a code (vary the alias domain): " + t[:200])
        open(need, "w").write(V["VERIFY_EMAIL_ALIAS"] + "\n")
        print("NEED CODE for", V["VERIFY_EMAIL_ALIAS"], "-> write 6 digits to", codef, flush=True)
        end = time.time() + 600
        while not os.path.exists(codef) and time.time() < end:
            time.sleep(3)
        if not os.path.exists(codef):
            raise SystemExit("no code within 10 min")
        code = open(codef).read().strip()
        os.remove(codef)
        os.remove(need)
        s.act("click", "#verification")
        s.act("type", "#verification", value=code, clear=True)
        click_text("Verify")
        wait_text(r"Save your recovery phrase|recovery phrase", 90)

        os.makedirs(dl, exist_ok=True)
        before = set(os.listdir(dl))
        # 12-06 civic2: one click right after the verify step downloaded nothing (the kit card
        # was still rendering). Wait for the button, then retry the click up to 3 times.
        pdf = None
        for _ in range(3):
            if pdf:
                break
            end = time.time() + 20
            while time.time() < end and not ev('!!document.querySelector(\'button[aria-label="Download recovery kit"]\')'):
                time.sleep(1)
            s.act("click", 'button[aria-label="Download recovery kit"]')
            end = time.time() + 20
            while not pdf and time.time() < end:
                new = [f for f in set(os.listdir(dl)) - before if f.endswith(".pdf") and not f.endswith(".crdownload")]
                pdf = os.path.join(dl, new[0]) if new else None
                time.sleep(1)
        if not pdf:
            raise SystemExit("recovery kit PDF did not download")
        time.sleep(2)
        kit = os.path.join(SECRETS, "proton-%s-recovery-kit.pdf" % login)
        subprocess.run(["install", "-m", "600", pdf, kit], check=True)
        os.remove(pdf)
        txt = subprocess.run(["pdftotext", "-layout", kit, "-"], capture_output=True, text=True).stdout
        words = []
        for l in (x.strip() for x in txt.splitlines()):
            if l and l == l.lower() and re.fullmatch(r"(?:\d+\.?\s*)?[a-z]+(?:\s+(?:\d+\.?\s*)?[a-z]+)*", l):
                words += re.findall(r"(?:\d+\.?\s*)?([a-z]+)", l)
            elif words and len(words) < 12:
                words = []
            if len(words) >= 12:
                break
        if len(words) != 12:
            raise SystemExit("could not read 12 recovery words from the kit (kit saved at %s)" % kit)
        with open(envf, "a") as fh:
            fh.write("RECOVERY_CODES=%s\nRECOVERY_KIT=%s\n" % (" ".join(words[:12]), kit))

        s.act("check", "#understood-recovery-necessity")
        click_text("Continue")
        wait_text(r"Set a display name|Display name", 40)
        s.act("click", "#displayName")
        s.act("type", "#displayName", value=display or login, clear=True)
        s.act("click", "button[type=submit]")
        end = time.time() + 60
        while time.time() < end and "mail.proton.me" not in (ev("location.host") or ""):
            time.sleep(2)
        host = ev("location.host") or ""
        exitc = "vpn-drv-" + prof
        logs = subprocess.run(["docker", "logs", exitc], capture_output=True, text=True)
        srv = re.findall(r"\[(\w+\.nordvpn\.com)\] Peer Connection Initiated", logs.stdout + logs.stderr)
        print("CREATED %s@proton.me inbox=%s exit=%s" % (login, "mail.proton.me" in host, srv[-1] if srv else "?"))


if __name__ == "__main__":
    main()
