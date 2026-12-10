"""drover handoff — move a drover session to Ben's phone for a human check, and back.

Ben, #unibrowse 2026-12-10 10:43: "drover can hand off to slipway and back". When a kept
drover profile hits something only a person clears (a captcha, "are you human", a login
step-up), the SAME session goes to a sealed Slipway container on his phone, he clears it
and taps ✓ Done, and drover carries on with what the phone ended up holding.

  drover handoff start  <profile> --url U --seat S [--request TEXT]
      drover's cookies + storage for U's site → a NEW isolated Slipway container (never
      his own Slipway profile), open on U, Ben notified. Prints the container id.
      Done arrives as a `[slipway-done]` ATC DM to --seat. ⛔ Do not poll; wait for it.
  drover handoff finish <profile> --seat S [--container CID]
      the container's cookies + storage → back into the drover profile, drover reloads U
      and reports whether the check is still showing, then the container is closed.

The plumbing is unibrowse's scripts/session-move (capture/apply both ends); this adds the
isolated container, the hand-off, the state between the two halves and the checks.

⛔ VALUES never reach argv, stdout or an agent: MCP → this process → MCP, or a 600 file in
the profile's .run/share dir that session-move deletes in a finally. The state file holds
ids, the URL and user agents only.

⚠️ WHAT SURVIVES THE TRIP BACK. A clearance cookie is only accepted from the browser it was
issued to as the site sees it — chiefly the USER AGENT and the PUBLIC IP:
  · UA: a Slipway container presents a desktop Linux Chrome UA whose major version is the
    phone's WebView engine; drover is real desktop Chrome. `start` prints both. Same
    platform + same major ⇒ the clearance normally carries; a different major is the
    likeliest reason a cleared cf_clearance is refused back in drover.
  · IP: the container egresses on the home IP, so run drover with --egress house for a
    hand-off. A clearance minted on the home IP is not valid from a VPN exit.
  · A login / step-up (session cookies, not a clearance token) is not UA-bound on most
    sites and carries regardless.
`finish` reports which it was: CHALLENGE STILL SHOWING vs cleared.

⛔ FOR LOGINS AND 2FA STEP-UPS ONLY — NOT CLOUDFLARE. Measured 2026-12-10 on
nopecha.com/demo/cloudflare: the Turnstile CYCLED on the phone however often Ben clicked
(the container claims desktop X11 Chrome on an Android WebView), and drover's Chrome major
differs anyway. A Cloudflare / bot challenge stays in drover human mode or Pushbuild
Connect (agreed with unibrowse 12-10). Never re-send a cycling check to Ben.
"""
import json, os, re, sys, time
from importlib.machinery import SourceFileLoader

SESSION_MOVE = "/mnt/nas/data/code/unibrowse/scripts/session-move"
sm = SourceFileLoader("session_move", SESSION_MOVE).load_module()

CHALLENGE_RE = re.compile(r"just a moment|verify you are human|are you a human|checking your browser|"
                          r"attention required|press (and|&) hold|captcha|unusual traffic|"
                          r"enter the characters you see", re.I)
STATE_JS = ("JSON.stringify({ua:navigator.userAgent,title:document.title,"
            "text:(document.body&&document.body.innerText||'').replace(/\\s+/g,' ').slice(0,300),"
            "cf:!!document.querySelector('#challenge-form,#challenge-stage,iframe[src*=\"challenges.cloudflare\"],"
            "iframe[src*=\"captcha\"],.g-recaptcha,.h-captcha,.cf-turnstile')})")


def _state_path(prof_path):
    return os.path.join(prof_path + ".run", "handoff.json")


def _write_state(prof_path, st):
    p = _state_path(prof_path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(st, fh)


def _read_state(prof_path):
    try:
        with open(_state_path(prof_path)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _challenged(state):
    s = state if isinstance(state, dict) else {}
    return bool(s.get("cf")) or bool(CHALLENGE_RE.search("%s %s" % (s.get("title", ""), s.get("text", ""))))


def _parse(v):
    if isinstance(v, str):
        try:
            return json.loads(v, strict=False)
        except ValueError:
            return {}
    return v or {}


def _major(ua):
    m = re.search(r"Chrome/(\d+)", ua or "")
    return m.group(1) if m else "?"


def start(name, prof_path, url, seat, request=None, notify=True):
    os.environ["ATC_SUBSCRIBER_ID"] = seat
    sm.SEAT = seat
    site = sm.site_of(sm.host_of(url))
    # 1. drover: load the page, read what it shows, dump the session.
    steps = [{"do": "nav", "url": url}, {"do": "wait", "seconds": 5},
             {"do": "eval", "js": STATE_JS, "as": "state"},
             {"do": "dumpsession", "domain": site, "write": "/share/session.out.json"}]
    r, back, _ = sm.run_drover(name, steps)
    cap = back.get("session.out.json")
    if not cap:
        raise SystemExit("⛔ drover:%s produced no session dump: %s" % (name, json.dumps(r.get("steps", []))[:400]))
    dstate = _parse((r.get("reads") or {}).get("state"))
    print("drover: %d cookies, challenge showing=%s, title=%r" % (
        len(cap.get("cookies", [])), _challenged(dstate), dstate.get("title", "")[:80]))

    # 2. a sealed container on the phone — never his own Slipway profile.
    made = sm.mcp("browser_create_tab", {"extensionId": sm.PHONE, "url": "about:blank", "agent": seat})
    cid = made.get("extensionId") if isinstance(made, dict) else None
    if not cid:
        raise SystemExit("⛔ Slipway did not open a container: %s" % str(made)[:200])
    for _ in range(20):
        if any(e.get("extensionId") == cid for e in _extensions()):
            break
        time.sleep(1)

    # 3. drover's session into it, then the page.
    sm.apply_ext(cid, 1, cap, url)
    pstate = _parse(sm.mcp("browser_evaluate", {"extensionId": cid, "tabTarget": 1, "expression": STATE_JS}))
    du, pu = dstate.get("ua", ""), pstate.get("ua", "")
    print("UA drover : %s\nUA phone  : %s" % (du, pu))
    if _major(du) != _major(pu) or ("X11" in du) != ("X11" in pu):
        print("⚠️ UA MISMATCH (Chrome %s vs %s): a clearance token Ben earns may be refused back in "
              "drover. A login/step-up usually still carries." % (_major(du), _major(pu)))
    try:
        sm.mcp("browser_set_tab_label", {"extensionId": cid, "tabTarget": 1, "label": "drover: " + site})
    except SystemExit:
        pass
    text = (request or "Sign in / clear the step-up on %s, then tap ✓ Done." % site) + "  [[from:%s]]" % seat
    if notify:
        try:
            sm.mcp("browser_request_user_action", {"extensionId": cid, "tabTarget": 1, "request": text})
        except SystemExit as e:
            # The tool's known "Invalid time value" on this peer — the notification fires anyway.
            if "Invalid time value" not in str(e):
                raise
    _write_state(prof_path, {"container": cid, "url": url, "seat": seat, "site": site,
                             "drover_ua": du, "phone_ua": pu, "started": time.time()})
    print("HANDED OFF: container %s, Ben %s." % (cid, "notified" if notify else "NOT notified (--no-notify)"))
    print("Next:  wait for [slipway-done] to %s, then:\n"
          "  drover handoff finish %s --seat %s" % (seat, name, seat))


def _extensions():
    import urllib.request
    try:
        d = json.load(urllib.request.urlopen("http://127.0.0.1:9010/extensions", timeout=10))
    except Exception:
        return []
    return d if isinstance(d, list) else d.get("extensions", []) if isinstance(d, dict) else []


def finish(name, prof_path, seat, container=None, close=True):
    os.environ["ATC_SUBSCRIBER_ID"] = seat
    sm.SEAT = seat
    st = _read_state(prof_path)
    cid = container or st.get("container")
    url = st.get("url")
    if not cid or not url:
        raise SystemExit("⛔ no hand-off recorded for %s — pass --container, or run `handoff start` first." % name)
    # 1. what the phone holds now.
    cap = sm.capture_ext(cid, 1, url)
    # Slipway's cookie read carries no expiry; give them 30 days so they outlive this run.
    keep = time.time() + 30 * 86400
    for c in cap["cookies"]:
        if not c.get("expirationDate") and not ((c.get("expires") or -1) > 0):
            c["expirationDate"] = keep
            c["expires"] = keep
            c["session"] = False
    names = sorted({c.get("name", "") for c in cap["cookies"]})
    print("phone: %d cookies (%s)" % (len(names), ", ".join(names)[:300]))
    # 2. back into drover, reload, and look.
    storage = cap.get("storage") or {}
    origin = storage.get("origin") or "https://" + sm.host_of(url)
    steps = [{"do": "setcookies", "from": "/share/cookies.json"},
             {"do": "nav", "url": origin},
             {"do": "setstorage", "from": "/share/storage.json"},
             {"do": "nav", "url": url}, {"do": "wait", "seconds": 6},
             {"do": "eval", "js": STATE_JS, "as": "state"},
             {"do": "shot", "path": "/out/handoff_verify.png"}]
    r, _, out = sm.run_drover(name, steps, {"cookies.json": cap["cookies"], "storage.json": storage})
    dstate = _parse((r.get("reads") or {}).get("state"))
    cleared = not _challenged(dstate)
    print("drover after: %s — title=%r" % ("CLEARED" if cleared else "CHALLENGE STILL SHOWING",
                                         dstate.get("title", "")[:80]))
    print("SHOT:", os.path.join(out, "handoff_verify.png"))
    if close:
        try:
            sm.mcp("browser_finish_phone_solve", {"containerExtensionId": cid, "apply": False})
            print("container %s closed" % cid)
        except SystemExit as e:
            print("⚠️ could not close container %s: %s" % (cid, str(e)[:160]))
        try:
            os.remove(_state_path(prof_path))
        except OSError:
            pass
    return cleared
