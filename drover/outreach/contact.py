"""The outreach lane's contact-form job, run by the Drover worker:

  drover_worker.py contact --row JSON --config contact-config.json [--dry]

Owned by the outreach lane; the worker (drover/worker/*) is unibrowse's. This
file is loaded by path from the worker, which passes itself in as `w` for the
hand (w.Hands), the X input (w.xdo) and the motion model (w.CFG, w.hm).
"""
import json, os, random, re, sys, time, urllib.request

# Base-domain gate (Ben #business 2026-12-03 21:20: no outreach form note may name a brand's main
# site; business-2 ASSIGN 12-03). business owns the rule and its BASE list, so sendgate.py is loaded
# live from business/outreach/bin, never copied into the image: /gate is that dir mounted read-only
# (k8s/outreach-job.yaml, lanes/kl.sh). ⛔ FAILS CLOSED: if it cannot load, every contact row is
# skipped (skip-basedomain), never sent unscreened.
def _load_gate():
    import importlib.util
    for f in (os.environ.get("SENDGATE") or "", "/gate/sendgate.py",
              "/mnt/nas/data/code/business/outreach/bin/sendgate.py"):
        if f and os.path.exists(f):
            try:
                spec = importlib.util.spec_from_file_location("sendgate", f)
                m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
                if callable(getattr(m, "screen", None)):
                    return m
            except Exception as e:
                print(f"sendgate load failed {f}: {type(e).__name__}: {e}", file=sys.stderr)
    return None
GATE = _load_gate()

# Captcha widgets a hand can press, by the frame they render in, with where
# the checkbox sits inside it (fractions of the frame's box), and the field a
# solved widget writes its token into.
# A visible hCaptcha image challenge (Shopify's invisible widget escalated after a press).
SHOP_CHALLENGE = ("[...document.querySelectorAll(\"iframe[src*='hcaptcha.com'][src*='challenge']\")]"
                  ".some(f => { const r = f.getBoundingClientRect(); return r.top > -1000 && r.height > 100 && r.width > 100; })")
WIDGETS = [
    ("recaptcha", "iframe[src*='recaptcha/api2/anchor'],iframe[src*='recaptcha/enterprise/anchor']", 0.10, 0.5, "g-recaptcha-response"),
    ("hcaptcha", "iframe[src*='hcaptcha.com'][src*='frame=checkbox']", 0.10, 0.5, "h-captcha-response"),
    ("turnstile", "iframe[src*='challenges.cloudflare.com']", 0.10, 0.5, "cf-turnstile-response"),
]
TOKEN = ("(n => [...document.querySelectorAll(`textarea[name=\"${n}\"],input[name=\"${n}\"]`)]"
         ".some(e => e.value.length > 20))")
CAPTCHA_PRESENT = ("!!document.querySelector(\"[data-sitekey],.g-recaptcha,.h-captcha,.cf-turnstile,.lp-turnstile,input[name=cf-turnstile-response],"
                   "script[src*='recaptcha/api.js'],script[src*='recaptcha/enterprise.js'],script[src*='hcaptcha.com/1/api.js']\")")


def fit(v, n):
    """Cut v to at most n chars, at the last sentence end that fits, else the last space."""
    if len(v) <= n:
        return v
    head = v[:n]
    cut = max(head.rfind(". "), head.rfind("? "), head.rfind("! "))
    if cut >= n // 2:
        return head[:cut + 1]
    return head[:head.rfind(" ")] if " " in head else head

# Third-party traffic that is never the form's own submission: captcha
# verification, analytics, tag managers, chat widgets, error reporters.
NET_IGNORE = re.compile(
    r"google\.com/recaptcha|recaptcha\.net|gstatic\.com|hcaptcha\.com|challenges\.cloudflare\.com"
    r"|google-analytics|googletagmanager|doubleclick|googleadservices|facebook\.com/tr|connect\.facebook"
    r"|/collect\b|/g/collect|hotjar|clarity\.ms|sentry|segment\.(io|com)|mixpanel|newrelic|nr-data"
    r"|intercom|drift\.com|tawk\.to|crisp\.chat|bat\.bing|tiktok|pinterest|linkedin|cloudflareinsights"
    r"|matomo|piwik|plausible|fullstory|amplitude|heap(analytics)?\.|bugsnag|datadoghq|/wp-json/wp-statistics"
    r"|frontend_log|/rum\b|/beacon|/ping\b|/track\b|/events?\b", re.I)
NET_REFUSAL = re.compile(r'"(success|ok)"\s*:\s*false|"status"\s*:\s*"(error|fail|mail_failed|validation_failed|spam)"'
                         r'|"result"\s*:\s*"error"|"errors?"\s*:\s*(\{\s*"|\[\s*["{]|"[^"])|invalid|captcha|spam|required', re.I)


def net_grade(b):
    """Grade a submit by its own network traffic (Ben, #unibrowse-v2 2026-11-05:
    a submit we cannot confirm is a bug; sniff the network). Returns
    (status, note) or None when the log cannot settle it (watch never started,
    or the POST is still in flight). A 2xx/3xx answer whose body is not a
    refusal is a send; a 4xx/5xx, a failed request or a refusal body is a
    rejection; NO candidate POST at all means the page never sent anything."""
    log = getattr(b, "net", None)
    if log is None:
        return None
    posts = [(rid, q) for rid, q in list(log.items())
             if q.get("type") not in ("Ping", "Preflight", "CSPViolationReport") and not NET_IGNORE.search(q.get("url", ""))]
    if not posts:
        return ("blocked", "net:no-request — nothing was sent")
    host = lambda q: re.sub(r"^https?://([^/]+).*", r"\1", q.get("url", ""))
    for rid, q in posts:
        st = q.get("status")
        if st and st < 400:
            body = b.net_body(rid) if q.get("type") in ("XHR", "Fetch", "Script") else ""
            if body and NET_REFUSAL.search(body):
                return ("blocked", f"net:{q['method']} {st} {host(q)} refused: {body[:120]!r}")
            return ("submitted", f"net:{q['method']} {st} {host(q)}")
    if any(not q.get("status") and not q.get("failed") for _, q in posts):
        return None                                   # still in flight: cannot say
    rid, q = posts[-1]
    return ("blocked", f"net:{q['method']} {q.get('status') or q.get('failed')} {host(q)}")


PAID = [None]   # (broker solve id, url) of the token bought for the current row


def report_outcome(status):
    """Tell the broker what the bought token led to. It pauses solving when
    under half of the last 100 end "submitted" (Ben via business 2026-11-23)."""
    sid, url = PAID[0] or (None, None)
    PAID[0] = None
    if not sid or not os.environ.get("DROVER_SOLVER_URL"):
        return
    try:
        urllib.request.urlopen(urllib.request.Request(os.environ["DROVER_SOLVER_URL"], data=json.dumps(
            {"outcome": sid, "status": status, "url": url}).encode(), headers={"Content-Type": "application/json",
            "Authorization": "Bearer " + os.environ.get("DROVER_SOLVER_TOKEN", "")}), timeout=15).read()
    except Exception:
        pass


def paid_solve(b, url, kind, cfg):
    """Ask the host's solve broker (outreach/solve_broker.py) for a token and
    write it in with the lane's own INJECT. The broker holds the 2Captcha key,
    the ONE spend ledger and the cap; a pod never buys anything itself.
    Returns (token_landed, why)."""
    import urllib.request
    k = json.loads(b.eval(cfg["SITEKEY"]) or "{}")
    if not k.get("key"):
        return False, "no sitekey on the page"
    if kind == "turnstile":
        task = "turnstile"
    elif kind == "hcaptcha":
        task = "hcaptcha"
    elif b.eval("!!document.querySelector(\"iframe[src*='recaptcha/api2/anchor'][src*='size=invisible'],[data-size=invisible]\")"):
        task = "recaptcha-invisible"
    elif b.eval("!!document.querySelector(\"iframe[src*='recaptcha'][src*='anchor']\")"):
        task = "recaptcha-v2"
    else:
        return False, "no reCAPTCHA widget to solve (v3/score) — not bought"
    field = {"turnstile": "cf-turnstile-response", "hcaptcha": "h-captcha-response"}.get(task, "g-recaptcha-response")
    # ⛔ Check the field exists BEFORE buying (the lane paid for turnstile tokens
    # with nowhere to write them, 2026-10-23).
    if not json.loads(b.eval(cfg["FIELD_PRESENT"].replace("__FIELD__", field)) or "{}").get("n"):
        return False, f"no {field} field in the page — not bought"
    req = urllib.request.Request(os.environ["DROVER_SOLVER_URL"], data=json.dumps(
        {"url": url, "kind": task, "sitekey": k["key"], "action": k.get("action"), "enterprise": k.get("enterprise"),
         "lane": os.environ.get("SOLVE_LANE", ""), "proxy": os.environ.get("DROVER_PROXY") if os.environ.get("DROVER_PROXY", "").startswith("socks5") else None}).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + os.environ.get("DROVER_SOLVER_TOKEN", "")})
    # Solver-side capacity errors are retried in the same row (thread-business-2 11-30:
    # 4/6 lcf blocked rows were ERROR_NO_SLOT_AVAILABLE, 1 a 180 s timeout).
    for attempt in range(3):
        try:
            r = json.loads(urllib.request.urlopen(req, timeout=240).read())
        except Exception as e:
            r = {"error": f"unreachable: {e}"}
            if attempt == 2:
                return False, f"solve broker unreachable: {e}"
        if not r.get("error") or not re.search(r"NO_SLOT|not ready after|unreachable", r["error"]):
            break
        time.sleep(15 * (attempt + 1))
    if r.get("error"):
        return False, "paid solve refused: " + r["error"][:120]
    PAID[0] = (r.get("id"), url)                       # done() reports what this token led to
    inj = cfg["INJECT"].replace("__TOKEN__", json.dumps(r["token"])).replace("__FIELD__", json.dumps(r["field"]))
    # An open alert() freezes every evaluate in the page (live 2026-10-25: two
    # tokens bought, both writes "gave no answer in 30s"). Close one if it is up.
    try:
        b.send("Page.handleJavaScriptDialog", {"accept": True}, timeout=5)
    except Exception:
        pass
    fired, seen = 0, []                                # seen: what each write attempt reported, for the note
    for _ in range(2):                                 # the token is paid for: try the write twice
        try:
            # A landing write answers in <1s; the 30s default was pure wait on
            # the hung path, where a navigating/alerting callback destroys the
            # context so the eval never returns (see the token-None handler
            # below, which polls for that late submit). 8s keeps the token fresh.
            res = json.loads(b.eval_main(inj, timeout=8) or "{}")
            fired += res.get("callbacks") or 0
            seen.append(f"w{res.get('fields')}/{res.get('after')}")
        except Exception as e:
            seen.append("x:" + str(e)[:60])
            if "no answer" in str(e):                  # eval never returned ⇒ callback navigated/alerted and killed the context; a retry can't land, and the caller polls for the late submit
                break
            time.sleep(1)
            continue
        time.sleep(1)
        try:
            if b.eval(TOKEN + f"({json.dumps(r['field'])})"):
                return True, f"paid ${r.get('cost')}"
        except Exception:
            pass
        if fired:
            break
    # ⛔ On INVISIBLE reCAPTCHA the widget's callback IS the site's submit, so a
    # fired callback followed by an empty field can mean the form already went
    # (live chunk 2026-10-24: two such rows were first recorded `blocked`).
    if fired:
        return None, f"token bought (${r.get('cost')}), widget callback fired ({fired}), field empty after — may have submitted"
    if any("no answer" in x for x in seen):
        # The write hung, so it may have run: a callback that submits and then
        # alerts or navigates never answers (retry 2026-10-25: 15 of 32 rows).
        # Unsure, never blocked, so nothing re-runs it into a second message.
        return None, f"token bought (${r.get('cost')}), write hung [{' '.join(seen)}] — may have submitted"
    return False, f"token bought (${r.get('cost')}) but it did not land in the page [{' '.join(seen)}]"


# The open reCAPTCHA challenge popup, as [left, top, w, h, innerWidth,
# innerHeight, dpr], or null once it is closed (its container goes hidden).
CHALLENGE_RECT = r"""(() => {
  const f = [...document.querySelectorAll("iframe[src*='recaptcha'][src*='bframe']")].find(f => {
    const r = f.getBoundingClientRect();
    return r.height > 100 && r.bottom > 0 && r.top < innerHeight && getComputedStyle(f).visibility !== "hidden"
      && (!f.offsetParent || getComputedStyle(f.offsetParent).visibility !== "hidden");
  });
  if (!f) return null;
  const r = f.getBoundingClientRect();
  return [r.left, r.top, r.width, r.height, innerWidth, innerHeight, devicePixelRatio];
})()"""

# Newsletter popups (Klaviyo, Privy, Omnisend, Justuno, Shopify forms) fire seconds after load and
# land over the contact form; DISMISS_OVERLAY reacts only after a miss and Klaviyo re-renders what it
# hid (lcf 11-30: outdoorplay, y2kla "covered by ...needsclick.kl-private"). Hide every such popup root
# up front with display:none !important, and keep doing it for 120s as new ones mount. Never hides
# an ancestor of a marked field. Returns the count hidden now.
HIDE_POPUPS = r"""(() => {
  const SEL = "[class*='kl-private-reset-css'],.klaviyo-form,[aria-label*='POPUP' i],[data-testid*='POPUP' i]," +
    "#privy-container,[id^='privy'],.omnisend-form,[class*='omnisend-form'],[id^='justuno'],.ju_Con," +
    "shopify-forms-embed,[id^='shopify-forms'],[class*='popup' i][class*='newsletter' i],[id*='newsletter-popup' i]," +
    "[id^='automizely' i],[class*='automizely' i]";   // lcf 12-01: artmolds iframe#automizely_marketing_popup_bars
  const keep = document.querySelector("[data-ub-f]");
  const run = () => {
    let n = 0;
    for (const e of document.querySelectorAll(SEL)) {
      let root = null;
      for (let a = e; a && a !== document.body; a = a.parentElement)
        if (['fixed', 'sticky'].includes(getComputedStyle(a).position)) root = a;
      // lcf 12-01 (stedford): a Klaviyo flyout with no fixed ancestor (img.kl-private-reset-css
      // pos=static over the field). Fall back to the outermost popup-vendor ancestor.
      if (!root) for (let a = e; a && a !== document.body; a = a.parentElement) if (a.matches(SEL)) root = a;
      if (!root || (keep && root.contains(keep)) || root.dataset.ubHid) continue;
      root.style.setProperty('display', 'none', 'important'); root.dataset.ubHid = '1'; n++;
    }
    for (const r of [document.documentElement, document.body])
      if (r && getComputedStyle(r).overflow === 'hidden') r.style.setProperty('overflow', 'auto', 'important');
    return n };
  const n = run();
  if (!window.__ubPopObs) {
    window.__ubPopObs = new MutationObserver(run);
    window.__ubPopObs.observe(document.documentElement, {childList: true, subtree: true});
    setTimeout(() => window.__ubPopObs.disconnect(), 120000);
  }
  return n;
})()"""

# Marks the button that dismisses a visible cookie/consent layer (data-ub-cc)
# and returns true, or false when no such layer is up. A layer is a fixed or
# sticky box whose text talks about cookies or consent. Refusing beats accepting.
DISMISS_CONSENT = r"""(() => {
  document.querySelectorAll('[data-ub-cc]').forEach(e => e.removeAttribute('data-ub-cc'));
  const shown = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity !== 0; };
  const layer = e => { for (let p = e; p && p !== document.body; p = p.parentElement) {
      const pos = getComputedStyle(p).position;
      if ((pos === 'fixed' || pos === 'sticky') && /cookie|consent|gdpr|privacy/i.test(p.innerText || '')) return true; }
    return false; };
  const btns = [...document.querySelectorAll('button, a[role=button], [role=button], input[type=button], input[type=submit]')]
    .filter(e => shown(e) && layer(e));
  const label = e => (e.innerText || e.value || e.getAttribute('aria-label') || '').trim();
  for (const re of [/^(reject|decline|deny)( all)?\b|necessary only|only (necessary|essential)|essential only/i,
                    /^(accept|allow|agree|ok|okay|got it|i understand|understood|i agree)\b/i, /^(close|dismiss|×|x)$/i]) {
    const b = btns.find(e => re.test(label(e)));
    if (b) { b.setAttribute('data-ub-cc', '1'); return true; }
  }
  return false;
})()"""


# Hide whatever newsletter-signup popup is covering an already-found field, so
# the fill can reach it. A popup (Klaviyo, Shopify forms-embed, Poptin, LTK,
# Justuno ...) fires a few seconds AFTER DISCOVER_SIGNUP, so the field is found
# uncovered and then covered when reach() goes to fill it -- ~14% of signup
# blocks, measured 2026-10-26 (memo eaf5c323). Given the target selector, this
# peels off up to 6 stacked overlays: each pass asks elementFromPoint what sits
# on the field's centre, climbs to that coverer's outermost positioned ancestor
# that does NOT contain the target (the popup/backdrop root), and hides it. A
# shadow-DOM popup (Shopify forms-embed, Klaviyo) surfaces here as its own host
# element, so hiding that host removes the whole popup without piercing the
# shadow root -- which a light-DOM close-button search could never do. Finally
# it releases any scroll lock the popup set on the page. Returns a comma list of
# what it hid (for the log), or "" if the field's centre was already clear.
# A modal that locks the page's scroll while the target sits off screen below it: a
# Wix lightbox opened by the scroll itself, a cookie wall, an age gate. DISMISS_OVERLAY
# asks elementFromPoint at the target's centre, which is off screen here, so it finds
# nothing (signup lane 11-20: ~1,900 "could not scroll [email|submit] into view", most
# on Wix footers). Hide every fixed layer covering >25% of the viewport that does not
# hold the target, and lift an overflow:hidden scroll lock on html/body.
DISMISS_MODAL = r"""((sel) => {
  const t = document.querySelector(sel); if (!t) return '';
  const hid = [], va = innerWidth * innerHeight;
  for (const e of document.querySelectorAll('body *')) {
    const c = getComputedStyle(e);
    if (c.position !== 'fixed' || c.display === 'none' || e.contains(t)) continue;
    const r = e.getBoundingClientRect();
    const a = Math.max(0, Math.min(r.right, innerWidth) - Math.max(r.left, 0)) * Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0));
    if (a < va * 0.25 && !e.matches('[role=dialog],[aria-modal=true]')) continue;
    e.style.setProperty('display', 'none', 'important');
    hid.push((e.tagName.toLowerCase() + (e.id ? '#' + e.id : '')).slice(0, 40));
    if (hid.length >= 6) break;
  }
  for (const e of [document.documentElement, document.body])
    if (/hidden|clip/.test(getComputedStyle(e).overflowY)) { e.style.setProperty('overflow', 'auto', 'important'); hid.push(e.tagName.toLowerCase() + ':unlock'); }
  return hid.join(',');
})"""


DISMISS_OVERLAY = r"""((sel) => {
  const t = document.querySelector(sel);
  if (!t) return "";
  const positioned = x => { const p = getComputedStyle(x).position;
    return p === 'fixed' || p === 'absolute' || p === 'sticky'; };
  const desc = el => { const c = (typeof el.className === 'string' && el.className.trim())
      ? '.' + el.className.trim().split(/\s+/).slice(0, 3).join('.') : '';
    return (el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + c).slice(0, 80); };
  const hidden = [];
  for (let i = 0; i < 6; i++) {
    const r = t.getBoundingClientRect();
    const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!e || e === t || t.contains(e) || e.contains(t) || e.control === t) break;
    let root = e;
    for (let p = e; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
      if (p.contains(t)) break;                 // never hide an ancestor of the target
      if (positioned(p)) root = p;
    }
    if (root === document.body || root === document.documentElement || root.contains(t)) break;
    root.style.setProperty('display', 'none', 'important');
    hidden.push(desc(root));
  }
  for (const el of [document.documentElement, document.body]) {
    el.style.overflow = ''; el.style.position = '';
    el.classList.remove('no-scroll', 'modal-open', 'overflow-hidden', 'ReactModal__Body--open'); }
  return hidden.join(', ');
})"""


NEAR_TARGET = r"""((sel, x, y) => {
  const t = document.querySelector(sel), e = document.elementFromPoint(x, y);
  if (!t || !e) return false;
  return e === t || t.contains(e) || e.contains(t) || e.control === t
      || (e.parentElement && e.parentElement === t.parentElement);
})"""


# Signup mode (cfg MODE=signup): a site's own newsletter form, never a contact,
# login, account, search or checkout form (Ben, #business-outreach 2026-10-25
# 19:08; business-3's brief: no contact forms, no accounts, nothing but an
# email typed). Picks the email input whose form looks like a list signup, marks
# it, any name fields and consent boxes beside it, and the submit control INSIDE
# that form: a page-wide "Sign up" button is usually an account signup.
DISCOVER_SIGNUP = r"""(() => {
  const vis = e => { const r = e.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden' && !e.disabled; };
  const mark = (e, k) => { e.setAttribute('data-ub-f', k); return e; };
  document.querySelectorAll('[data-ub-f]').forEach(e => e.removeAttribute('data-ub-f'));
  const NEWS = /subscribe|newsletter|list-manage|klaviyo|ctct|convertkit|mailerlite|sendinblue|brevo|mailchimp|omnisend|sign ?up|join|updates|email list|mailing list|stay in (touch|the loop)|inbox/i;
  // "message" alone matched SMS consent copy ("message and data rates may apply") and dropped
  // obama.org's list form (ots-signups 11-22); a contact form says it as a field or a verb.
  // CINC IDX "Free Access" modal (js-signupform, "Continue to Photos >"): a buyer-lead account whose phone is the
  // password, with telemarketing consent -- not a list. re 12-03/04: 314 sites, every one net:no-request.
  const BAD = /js-signupform|continue to photos|log ?in|sign ?in|password|register|create (an )?account|checkout|search|comment|contact us|get a quote|request a quote|your message|leave (us )?a message|send (us )?a message/i;
  const SUB = "button[type=submit],input[type=submit],input[type=image],button:not([type]),button[type=button],[role=button],a[class*=button i],a[class*=btn i]";
  const scopeOf = em => em.closest('form') || em.closest('*:has(button),*:has(input[type=submit]),*:has([role=button])') || null;
  const cands = [];
  // GoDaddy Website Builder: <input type=text id=inputNN> named only by <label for>"Email Address"
  // (pb GoDaddy rows 11-30: SUBSCRIBE_INNER_FORM_REND read as no-signup-form).
  const byLabel = [...document.querySelectorAll('label[for]')].filter(l => /e-?mail/i.test(l.innerText || ''))
    .map(l => document.getElementById(l.htmlFor)).filter(e => e && e.tagName === 'INPUT');
  for (const em of new Set([...document.querySelectorAll("input[type=email],input[name*=mail i],input[id*=mail i],input[placeholder*=mail i],input[aria-label*=mail i]"), ...byLabel])) {
    if (!vis(em) || /search/i.test(em.type + em.name + em.id)
        || /^(radio|checkbox|hidden|button|submit)$/i.test(em.type)) continue;  // "contact by: Email" radio (lindenhurstlibrary.org 11-04)
    const sc = scopeOf(em);
    if (!sc || sc === document.body || sc === document.documentElement) continue;
    // VISIBLE ones only: reCAPTCHA's hidden g-recaptcha-response textarea and a select2 search box
    // disqualified real newsletter forms (ots-signups 11-22: townofdelmar.us, cookcountyassessoril.gov).
    if ([...sc.querySelectorAll('textarea, input[type=password], input[type=search], select[name*=country i][required]')]
        .some(e => vis(e) && !/recaptcha|captcha-response|select2|searchbox/i.test(e.name + ' ' + e.className + ' ' + (e.getAttribute('role') || '')))) continue;
    const others = [...sc.querySelectorAll("input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=submit]):not([type=button]):not([type=image])")]
      .filter(e => vis(e) && e !== em && !/first|last|name/i.test(e.name + e.id + (e.placeholder || '')));
    // A required extra (phone, zip, company...) no longer disqualifies: FILL_REQUIRED fills it with the
    // approved brand values, as on contact forms (business-2 11-09: such forms were most jf signup noforms).
    const blob = (sc.getAttribute('action') || '') + ' ' + (sc.className || '') + ' ' + (sc.id || '') + ' ' + (sc.innerText || '').slice(0, 600);
    // CINC is rejected outright: its modal copy also matches NEWS ("sign up", "updates"), which let it
    // through BAD (re 12-04 19:34 on image 12-04ci: 11 more net:no-request).
    if (/js-signupform|continue to photos/i.test(blob)) continue;
    if (BAD.test(blob) && !NEWS.test(blob)) continue;
    const btn = [...sc.querySelectorAll(SUB)].filter(vis)
      .sort((a, b) => /subscribe|sign ?up|join|submit|go|send|→|›|»/i.test(b.innerText || b.value || b.getAttribute('aria-label') || '') -
                      /subscribe|sign ?up|join|submit|go|send|→|›|»/i.test(a.innerText || a.value || a.getAttribute('aria-label') || ''))[0];
    if (!btn) continue;
    // A newsletter popup is the best target there is, and while it is up it
    // locks the page's scroll and covers the footer form (live chunk 1,
    // 2026-10-25: 32 rows "could not scroll", 14 "pointer would not land").
    const r = em.getBoundingClientRect();
    let pop = false;
    for (let p = em; p && p !== document.body; p = p.parentElement)
      if (getComputedStyle(p).position === 'fixed') { pop = r.top >= 0 && r.bottom <= innerHeight; break; }
    // The list wording often sits in the heading ABOVE the form, not inside it (obama.org, a Salesforce
    // form under "Get updates from the Obama Foundation"; ots-signups 11-22). Read the enclosing block too.
    const wrap = sc.parentElement && (sc.parentElement.closest('section,footer,aside,[class*=newsletter i],[class*=signup i],[class*=subscribe i]') || sc.parentElement.parentElement);
    const near = wrap && wrap !== document.body ? (wrap.innerText || '').slice(0, 400) : '';
    cands.push({em, sc, btn, news: NEWS.test(blob) || NEWS.test(near), extra: others.filter(e => e.required || e.getAttribute('aria-required') === 'true').length, pop});
  }
  const pick = cands.find(c => c.pop && (c.news || c.extra === 0)) || cands.find(c => c.news) || cands.find(c => c.extra === 0);
  if (!pick) return JSON.stringify({ok: false, why: cands.length ? 'only non-newsletter email forms' : 'no-signup-form'});
  const {em, sc, btn} = pick;
  mark(em, 'email'); mark(btn, 'submit');
  const used = new Set([em]);
  const put = (sel, k) => { for (const e of sc.querySelectorAll(sel))
      if (vis(e) && !used.has(e)) { used.add(e); return mark(e, k) } return null };
  const fst = put("input[name*=first i],input[id*=first i],input[name=FNAME],input[placeholder*=first i]", 'first');
  const lst = put("input[name*=last i],input[id*=last i],input[name=LNAME],input[placeholder*=last i]", 'last');
  const nm = (!fst && !lst) ? put("input[type=text][name*=name i]:not([name*=user i]):not([name*=company i]),input[type=text][placeholder*=name i]", 'full') : null;
  const boxes = [];
  for (const b of sc.querySelectorAll("input[type=checkbox]"))
    if (vis(b) && !b.checked && !/sms|text|phone/i.test((b.name || '') + (b.id || ''))) { mark(b, 'box' + boxes.length); boxes.push(1); }
  return JSON.stringify({ok: true, fields: {email: true, first: !!fst, last: !!lst, full: !!nm}, boxes,
    label: (btn.innerText || btn.value || btn.getAttribute('aria-label') || '').trim().slice(0, 30)});
})()"""


def click_field(b, hands, w, sel):
    """Hands.click, plus one guarded second chance. The click's own hit test can
    refuse a hand that is on the field: live 2026-10-25 the page saw the pointer
    exactly at the aim and the test still failed (a floating label or wrapper on
    top). So when it refuses, press only if what lies under the aim is the field,
    its label, a wrapper or a sibling, and keep the row only if the field then
    has focus: the page's own word that the press reached it."""
    try:
        hands.click(sel)
        return
    except RuntimeError as e:
        m = re.search(r"aim (\d+),(\d+)", str(e))
        if "pointer would not land" not in str(e) or not m:
            raise
        x, y = int(m.group(1)), int(m.group(2))
        px, py = hands.where()                          # the press lands where the hand IS
        if abs(px - (hands.dx + x)) > 3 or abs(py - (hands.dy + y)) > 3:
            raise
        if not b.eval(NEAR_TARGET + f"({json.dumps(sel)}, {x}, {y})"):
            raise
        pre, dwell = w.hm.press_timing(w.CFG)
        w.xdo("sleep", f"{pre:.3f}", "mousedown", "1", "sleep", f"{dwell:.3f}", "mouseup", "1")
        time.sleep(0.3)
        if not b.eval(f"(t => !!t && (document.activeElement === t || t.contains(document.activeElement)))"
                      f"(document.querySelector({json.dumps(sel)}))"):
            raise


# The site's own Contact page, from a link on the landing page: a same-site
# href whose path or text says contact, preferring the shortest path.
CONTACT_LINK = r"""(() => {
  const here = location.hostname.replace(/^www\./, '');
  const c = [...document.querySelectorAll('a[href]')].filter(a => {
    try { const u = new URL(a.href); return u.hostname.replace(/^www\./, '') === here &&
      /contact(?!s)|get-in-touch/i.test(u.pathname + ' ' + a.textContent) && !/career|job|\/products\/|\/collections\//i.test(u.pathname); }
    catch (e) { return false; } }).map(a => a.href.split('#')[0])
    .filter(h => h !== location.href.split('#')[0]);   // a 404's own nav self-links hid /pages/contact-us (lcf 11-30)
  c.sort((x, y) => x.length - y.length);
  return c[0] || null;
})()"""


# A contact form hosted by a form provider, embedded as an iframe.
FORM_IFRAME = r"""(() => { const f = [...document.querySelectorAll('iframe[src]')].find(f =>
  /jotform\.com|typeform\.com|hsforms\.(net|com)|share\.hsforms|forms\.zohopublic|cognitoforms\.com|wufoo\.com|formstack\.com|docs\.google\.com\/forms|forms\.office\.com|tally\.so|paperform\.co/i.test(f.src));
  return f ? f.src : null; })()"""


# A contact form that exists but is hidden -- in a modal, popup, collapsed panel or
# tab -- fails DISCOVER_CONTACT's visibility test (crawler 11-08: the common false
# noform, e.g. jmbconcreteconstruction.com <form id="contactModal">). Find a hidden
# email input whose form/container also holds a textarea; press the page's own opener
# for it (href="#id", data-(bs-)target, aria-controls), and if that does not show it,
# un-hide the ancestors directly. The form's action is not checked, so a form posting
# to a third-party URL is kept.
REVEAL_FORM = r"""(() => {
  const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 &&
    getComputedStyle(e).visibility !== 'hidden'; };
  const em = [...document.querySelectorAll("input[type=email],input[name*=mail i],input[id*=mail i]")]
    .filter(e => !/^(radio|checkbox|hidden|button|submit)$/i.test(e.type) && !shown(e))
    .find(e => { const c = e.closest('form') || e.parentElement.closest('div,section');
                 return c && c.querySelector('textarea'); });
  if (!em) return null;
  const ids = []; for (let a = em; a; a = a.parentElement) if (a.id) ids.push(a.id);
  for (const id of ids) {
    const q = CSS.escape(id);
    const op = [...document.querySelectorAll(`a[href="#${q}"],[data-target="#${q}"],[data-bs-target="#${q}"],` +
      `[aria-controls="${q}"],[data-open="${q}"],[data-modal="${q}"],[data-micromodal-trigger="${q}"]`)].find(shown);
    if (op && !window.__ubOpened) { window.__ubOpened = 1; op.click(); return 'opener'; }  // next call forces
  }
  for (let a = em; a && a !== document.body; a = a.parentElement) {
    const cs = getComputedStyle(a);
    if (cs.display === 'none') a.style.setProperty('display', 'block', 'important');
    if (cs.visibility === 'hidden') a.style.setProperty('visibility', 'visible', 'important');
    if (cs.opacity === '0') a.style.setProperty('opacity', '1', 'important');
    if (a.tagName === 'DETAILS') a.open = true;
    a.removeAttribute('hidden'); a.removeAttribute('aria-hidden'); a.removeAttribute('inert');
  }
  return 'forced';
})()"""

# The newsletter twin: a signup popup that has not opened yet (business-2 11-09: jf signups 51% noform).
REVEAL_SIGNUP = r"""(() => {
  const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 &&
    getComputedStyle(e).visibility !== 'hidden'; };
  const em = [...document.querySelectorAll("input[type=email],input[name*=mail i],input[id*=mail i]")]
    .filter(e => !/^(radio|checkbox|hidden|button|submit)$/i.test(e.type) && !shown(e))
    .find(e => { const c = e.closest('form') || e.parentElement.closest('div,section');
                 return c && !c.querySelector('textarea, input[type=password]') &&
                   /subscribe|newsletter|klaviyo|mailchimp|list-manage|omnisend|sign ?up|join|updates|mailing list|email list|stay in/i.test(
                     (c.getAttribute('action') || '') + ' ' + (c.className || '') + ' ' + (c.id || '') + ' ' + (c.textContent || '').slice(0, 600)); });
  if (!em) return null;
  // WordPress.com action bar (signups 11-23: 36 rows "could not scroll [data-ub-f='submit']"):
  // the email form lives in #follow-bubble, opened by the bar's own Subscribe button; the
  // bar itself is display:none until the page scrolls. Forcing ancestors open showed the
  // field but left the button clipped. Show the bar and press its opener instead.
  const bar = em.closest('#actionbar');
  if (bar) {
    if (window.__ubOpened) return null;
    window.__ubOpened = 1;
    if (getComputedStyle(bar).display === 'none') bar.style.setProperty('display', 'block', 'important');
    const op = bar.querySelector('a.actnbr-actn-follow');
    if (!op) return null;
    op.click(); return 'opener';
  }
  const ids = []; for (let a = em; a; a = a.parentElement) if (a.id) ids.push(a.id);
  for (const id of ids) {
    const q = CSS.escape(id);
    const op = [...document.querySelectorAll(`a[href="#${q}"],[data-target="#${q}"],[data-bs-target="#${q}"],` +
      `[aria-controls="${q}"],[data-open="${q}"],[data-modal="${q}"],[data-micromodal-trigger="${q}"]`)].find(shown);
    if (op && !window.__ubOpened) { window.__ubOpened = 1; op.click(); return 'opener'; }  // next call forces
  }
  for (let a = em; a && a !== document.body; a = a.parentElement) {
    const cs = getComputedStyle(a);
    if (cs.display === 'none') a.style.setProperty('display', 'block', 'important');
    if (cs.visibility === 'hidden') a.style.setProperty('visibility', 'visible', 'important');
    if (cs.opacity === '0') a.style.setProperty('opacity', '1', 'important');
    if (a.tagName === 'DETAILS') a.open = true;
    a.removeAttribute('hidden'); a.removeAttribute('aria-hidden'); a.removeAttribute('inert');
  }
  return 'forced';
})()"""

CHALLENGE = re.compile(r"just a moment|verifying your connection|attention required|access denied|verify(ing)? you are (a )?human|security check|ddos-guard|are you a robot", re.I)

# Waiting on a bot interstitial before discovery (contact.py clear_challenge). null when the page is
# not one; else {box: [l,t,w,h] of the Turnstile widget or null, dpr}. The widget's iframe sits in a
# closed shadow root, so its box is read off the host that holds the hidden response input (a full-width
# container, 896x68 on ucfsd 12-09; the 300px widget is left-aligned in it, checkbox ~28px in).
CF_WAIT_S = int(os.environ.get("CF_WAIT_S", "35"))
# An in-form Turnstile whose iframe is in a CLOSED shadow root (Luxury Presence realtor sites, 12-10:
# 7 realf rows "SUBMIT | net:no-request", the widget's checkbox under the submit button). WIDGETS'
# iframe selector cannot see it; the hidden response input's host gives the box. Scrolls it into view.
TS_BOX = r"""(() => {
  const i = document.querySelector("input[name='cf-turnstile-response']"); if (i && i.value.length > 20) return null;
  const vis = r => r.width >= 150 && r.width <= 1000 && r.height >= 40 && r.height <= 120;
  // Explicit-render widgets (LP: div.lp-turnstile, one per form on the page) -- the one by the filled form
  const f = (document.querySelector("[data-ub-f='message']") || document.querySelector("[data-ub-f='email']") || document.body);
  const form = f.closest('form') || document.body;
  let hosts = [...form.querySelectorAll('.lp-turnstile,.cf-turnstile')];
  if (i) for (let e = i.parentElement; e && e !== document.body; e = e.parentElement) hosts.push(e);
  for (const e of hosts) {
    let r = e.getBoundingClientRect(); if (!vis(r)) continue;
    if (r.top < 60 || r.bottom > innerHeight - 60) { e.scrollIntoView({block: 'center'}); r = e.getBoundingClientRect(); }
    return JSON.stringify({box: [r.left, r.top, r.width, r.height], dpr: devicePixelRatio, input: !!i});
  }
  return null;
})()"""
CF_STATE = r"""(() => {
  const t = document.title || '', bt = (document.body && document.body.innerText || '').slice(0, 2500);
  const rx = /just a moment|verifying your connection|verify(ing)? you are (a )?human|checking your browser|ddos-guard|performing security verification/i;
  if (!rx.test(t) && !(bt.length < 2000 && rx.test(bt))) return null;
  let box = null;
  for (const i of document.querySelectorAll("input[name='cf-turnstile-response'],input[name^='cf-chl'],input[id^='cf-chl-widget']")) {
    for (let e = i.parentElement; e && e !== document.body; e = e.parentElement) {
      const r = e.getBoundingClientRect();
      if (r.width >= 150 && r.width <= 1000 && r.height >= 40 && r.height <= 120 && r.bottom > 0 && r.top < innerHeight) {
        box = [r.left, r.top, r.width, r.height]; break; }
    }
    if (box) break;
  }
  return JSON.stringify({box, dpr: devicePixelRatio});
})()"""

# The discovered form is a sign-up, not a contact form (business-2 11-14: r40 posted into a
# PAID membership form and triggered a WordPress registration). Returns the reason, or "".
# Contact lane only: the signup lane wants exactly these forms.
NOT_CONTACT = r"""(() => {
  const e = document.querySelector("[data-ub-f='email']") || document.querySelector("[data-ub-f='message']");
  const f = (e && (e.closest('form') || e.parentElement.closest('div,section'))) || document.body;
  if (f.querySelector('input[type=password]')) return 'password field';
  const pay = /card.?(number|num|no)|cc-?(number|num|exp|csc)|cvv|cvc|expir|billing|payment|stripe|paypal|braintree|square/i;
  for (const i of f.querySelectorAll('input,select,iframe'))
    if (pay.test([i.name, i.id, i.autocomplete, i.placeholder, i.title, i.src].join(' '))) return 'payment field';
  const head = /\b(membership|become a member|join (us|now|today)|register|registration|sign.?up|donat|checkout|renew|subscri)/i;
  let n = f;
  for (let k = 0; n && k < 2; k++, n = n.parentElement) {  // the form and its wrapper only: page nav says "Register to vote"
    const h = [...n.querySelectorAll('h1,h2,h3,legend')].map(x => x.innerText).join(' | ');
    if (head.test(h)) return 'heading: ' + h.match(head)[0];
  }
  const sub = [...f.querySelectorAll('button,input[type=submit]')].map(x => (x.innerText || x.value || '').trim()).join(' | ');
  const m = sub.match(/\b(join|register|donate|pay|subscribe|checkout|renew|enroll)\b/i);
  return m ? 'submit: ' + m[0] : '';
})()"""

# The discovered form is a quote/booking intake (business-2 11-21: an r75 pitch to
# splashpaintingwi.com became a customer job in their DripJobs CRM, which asked "Sam"
# to book a site visit). Checked on the page, every lane: only 111 of 29,641 pb rows
# had such a URL. Same scope as NOT_CONTACT. Returns the reason, or "".
QUOTE_FORM = r"""(() => {
  const e = document.querySelector("[data-ub-f='email']") || document.querySelector("[data-ub-f='message']");
  const f = (e && (e.closest('form') || e.parentElement.closest('div,section'))) || document.body;
  const q = /\b(quotes?|estimates?|appointments?|bookings?|schedul\w*|service needed|project address|budget)\b/i;
  let n = f;
  for (let k = 0; n && k < 2; k++, n = n.parentElement) {
    const h = [...n.querySelectorAll('h1,h2,h3,h4,legend')].map(x => x.innerText).join(' | ');
    if (q.test(h)) return 'heading: ' + h.match(q)[0];
  }
  const sub = [...f.querySelectorAll('button,input[type=submit]')].map(x => (x.innerText || x.value || '').trim()).join(' | ');
  if (q.test(sub)) return 'submit: ' + sub.match(q)[0];
  for (const i of f.querySelectorAll('input,select,textarea')) {
    const l = [i.labels ? [...i.labels].map(x => x.innerText).join(' ') : '', i.placeholder, i.getAttribute('aria-label'), i.name, i.id].join(' ');
    if (q.test(l)) return 'field: ' + l.match(q)[0];
  }
  return '';
})()"""


# ⛔ A blog COMMENT form is not a contact form: submitting it posts the message
# publicly on someone's site (gedwage.com 2026-11-23: "Post Comment" was pressed,
# thread-business-2). WordPress marks it unambiguously (#commentform, .comment-form,
# wp-comments-post.php, comment_post_ID/comment_parent); other engines show it in
# the submit label. Every lane. Returns the reason, or "".
COMMENT_FORM = r"""(() => {
  const e = document.querySelector("[data-ub-f='email']") || document.querySelector("[data-ub-f='message']");
  const f = e && e.closest('form');
  if (!f) return '';
  if (f.id === 'commentform' || f.classList.contains('comment-form') || /wp-comments-post/i.test(f.getAttribute('action') || ''))
    return 'comment form: ' + (f.id || f.getAttribute('action') || 'comment-form').slice(0, 60);
  if (f.querySelector('[name=comment_post_ID],[name=comment_parent],[name=replytocom]')) return 'comment form: wp comment fields';
  const sub = [...f.querySelectorAll('button,input[type=submit]')].map(x => (x.innerText || x.value || '').trim()).join(' | ');
  const m = sub.match(/\b(post|add|submit|leave|publish) (a |your )?(comment|reply)\b|^\s*(comment|reply)\s*$/im);
  return m ? 'comment submit: ' + m[0] : '';
})()"""


# A split name (First + Last boxes) that discovery marked as one 'full' field types
# "Riley Hart" into First and "Hart" into Last ("Riley Hart Hart", messiah48111.com
# 2026-11-23, thread-business-2). If a Last box sits in the same form as the 'full'
# one, the 'full' box is really First: re-mark both. Returns "split" or "".
SPLIT_NAME = r"""(() => {
  const f = document.querySelector("[data-ub-f='full']");
  if (!f) return '';
  const form = f.closest('form') || f.parentElement.closest('fieldset,div,section') || document;
  const hint = e => ((e.name || '') + ' ' + (e.id || '') + ' ' + (e.placeholder || '') + ' ' + (e.className || '') + ' '
    + (e.getAttribute('aria-label') || '') + ' ' + ((e.labels && e.labels[0] && e.labels[0].textContent) || '')).toLowerCase();
  let last = document.querySelector("[data-ub-f='last']");
  if (!last) last = [...form.querySelectorAll("input[type=text],input:not([type])")]
    .find(e => e !== f && !e.getAttribute('data-ub-f') && /last|surname|family|lname/.test(hint(e))
      && e.getBoundingClientRect().width > 0);
  if (!last) return '';
  if (/last|surname|family|lname/.test(hint(f))) return '';   // the 'full' box is itself the Last one: leave it
  last.setAttribute('data-ub-f', 'last');
  f.setAttribute('data-ub-f', 'first');
  return 'split';
})()"""


# ⛔ The v1 source's SUBMIT_RECT (cfg["SUBMIT_RECT"]) searches the WHOLE document
# for a send/submit/contact button, with a bare `cands[0]` fallback. On a town
# page that grabs a header "Contact" nav button or a "Submit Search" box -- a
# wrong-button click that reads as a FALSE "submitted" (delta.utah.gov clicked
# Submit Search) or an off-form "unreachable" (camden.delaware.gov aimed at a
# top-right header button). Measured 2026-10-26. Scope to the FORM that holds the
# marked email field; fall back to a text-matched document search (never a bare
# first button) only when the fields are not wrapped in a <form>. Drover-local
# override; the v1 engine has the same bug -- told `business` to adopt it.
# SHOPIFY_PAID=1 (lcf): put the h-captcha-response (or g-recaptcha-response) token inside the contact form and submit it
# natively. {ok, n}: n = token length written; ok false when there is no form or no token.
SHOPIFY_NATIVE_SUBMIT = r"""(() => {
  const b = document.querySelector("[data-ub-f='submit']");
  const f = (b && b.closest('form')) || document.querySelector("form input[name=form_type][value=contact]")?.form;
  if (!f) return JSON.stringify({ok: false, why: 'no form'});
  let nm = 'h-captcha-response', t = null;
  for (const k of ['h-captcha-response', 'g-recaptcha-response']) {
    t = [...document.querySelectorAll(`textarea[name='${k}'],input[name='${k}']`)].map(e => e.value).find(v => v && v.length > 20);
    if (t) { nm = k; break; } }
  if (!t) return JSON.stringify({ok: false, why: 'no token'});
  let h = f.querySelector(`input[name='${nm}'],textarea[name='${nm}']`);
  if (!h) { h = document.createElement('input'); h.type = 'hidden'; h.name = nm; f.appendChild(h); }
  h.value = t;
  setTimeout(() => HTMLFormElement.prototype.submit.call(f), 0);
  return JSON.stringify({ok: true, n: t.length});
})()"""

# ⛔ TWO FORMS, MESSAGE IN THE WRONG ONE. DISCOVER_CONTACT marks the FIRST visible
# email input and, when that form has no textarea, falls back to ANY textarea in the
# document. On a page with a header quick-form (name/email/phone/"Service Needed")
# plus a full contact form, it filled the header email, typed the message into the
# OTHER form's textarea, and SUBMIT_CONTACT pressed the header form's button: the
# recipient got the select and no message (balanac.com r75f, thread-business-2
# 2026-12-05). When the marked message is not inside the marked email's form, pick
# the form that holds both a visible textarea and an email-like input, clear the
# marks, and re-run discovery with its email search scoped to that form.
# Returns {rescope: bool, why}.
MSG_FORM_SCOPE = r"""(() => {
  const em = document.querySelector("[data-ub-f='email']"), ta = document.querySelector("[data-ub-f='message']");
  const ef = em && em.closest('form');
  if (!em || !ta || !ef || ef.contains(ta)) return JSON.stringify({rescope: false});
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 &&
    getComputedStyle(e).visibility !== 'hidden' && !e.disabled; };
  const best = [...document.querySelectorAll('form')].find(f =>
    [...f.querySelectorAll('textarea')].some(vis) &&
    [...f.querySelectorAll("input[type=email],input[name*=mail i],input[id*=mail i],input[placeholder*=mail i]")].some(vis));
  if (!best) return JSON.stringify({rescope: false, why: 'no form holds both email and textarea'});
  document.querySelectorAll('[data-ub-f]').forEach(e => e.removeAttribute('data-ub-f'));
  window.__ubScope = best;
  return JSON.stringify({rescope: true});
})()"""

# Pre-press gate: the message must be non-empty AND inside the form whose button is
# about to be pressed. Without it the lane logged "submitted" for a blank message.
MSG_LANDED = r"""(() => {
  const ta = document.querySelector("[data-ub-f='message']"), sb = document.querySelector("[data-ub-f='submit']");
  if (!ta) return JSON.stringify({ok: false, why: 'message field not marked'});
  const n = (ta.value || '').trim().length;
  if (!n) return JSON.stringify({ok: false, why: 'message field empty'});
  const sf = sb && sb.closest('form');
  if (sf && !sf.contains(ta)) return JSON.stringify({ok: false, why: 'message is outside the submitted form'});
  return JSON.stringify({ok: true, n});
})()"""

SUBMIT_CONTACT = r"""(() => {
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const SUB = "button[type=submit],input[type=submit],input[type=image],button:not([type]),button[type=button],[role=button],a[class*=button i],a[class*=btn i]";
  const re = /send|submit|sign ?up|subscribe|join|contact/i;
  const em = document.querySelector("[data-ub-f='email']");
  const form = em && em.closest('form');
  let pick = null;
  if (form) {
    const inForm = [...form.querySelectorAll(SUB)].filter(vis)
      .filter(e => !/\b(comment|reply)\b/i.test(e.innerText || e.value || ''));   // never a public comment button (COMMENT_FORM)
    pick = inForm.find(e => re.test((e.innerText || e.value || '') + ' ' + (e.name || '') + ' ' + (e.id || ''))) || inForm[0];
  }
  if (!pick) {   // no <form> wrapper (or an empty one): text-matched doc search, never a bare first button
    pick = [...document.querySelectorAll(SUB)].filter(vis)
      .find(e => re.test((e.innerText || e.value || '') + ' ' + (e.name || '') + ' ' + (e.id || '')));
  }
  if (!pick) return JSON.stringify({ok: false});
  pick.setAttribute('data-ub-f', 'submit');
  const r = pick.getBoundingClientRect();
  return JSON.stringify({ok: true, x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2),
    w: Math.round(r.width), label: (pick.innerText || pick.value || '').trim().slice(0, 30)});
})()"""


# A consent checkbox is often a visually-hidden real <input> -- 1x1px, or
# pointer-events:none, or display:none -- with a real clickable LABEL beside it
# (Wix, live ashdownheritage.com 2026-10-26: a 1x1 pointer-events:none box with
# an 898x24 label). reach() cannot land a pointer on the raw input, which read
# as "could not scroll [data-ub-f='box{i}'] into view" and blocked the row (32
# rows). When the input itself is unclickable, mark its label and click that --
# a label click toggles the checkbox (verified on that page). The input stays
# the target when it is itself clickable, so normal checkboxes are untouched.
CHECKBOX_TARGET = r"""(sel => {
  const cb = document.querySelector(sel);
  if (!cb) return sel;
  const r = cb.getBoundingClientRect(), cs = getComputedStyle(cb);
  const ok = cs.pointerEvents !== 'none' && cs.display !== 'none' &&
    cs.visibility !== 'hidden' && r.width >= 6 && r.height >= 6 &&
    // Off-canvas (left:-9999px) styled checkbox: BHGRE r62f 11-30 aimed at x=-9325, no pointer lands.
    r.right + scrollX > 0 && r.left + scrollX < document.documentElement.scrollWidth;
  if (ok) return sel;
  const nx = cb.nextElementSibling;
  const lbl = cb.closest('label') ||
    (cb.id && document.querySelector('label[for="' + CSS.escape(cb.id) + '"]')) ||
    (nx && nx.tagName === 'LABEL' ? nx : null);
  if (!lbl) return sel;
  const i = (sel.match(/box(\d+)/) || [, ''])[1];
  lbl.setAttribute('data-ub-f', 'box' + i + 'l');
  return "[data-ub-f='box" + i + "l']";
})"""


# WPForms "math captcha": a REQUIRED text field whose arithmetic question
# ("6 + 14 =") is rendered client-side into sibling spans (.n1/.cal/.n2) -- a sum
# in the DOM, not a real captcha. Drover left it empty and the form answered "This
# field is required" (live fix4 2026-10-26: villageofphilo.com and others). Read
# the operands, mark the input, and return the computed answer so the normal
# converge-readback fill path types it. Covers +, - and x; null when absent.
MATHCAPTCHA = r"""(() => {
  const inp = document.querySelector("input[data-rule-wpf-captcha='math']");
  if (!inp) return null;
  const q = document.getElementById(inp.id + "-question")
         || (inp.closest(".wpforms-field") || document).querySelector(".wpforms-captcha-equation");
  if (!q) return null;
  const num = c => { const e = q.querySelector("." + c); return e ? parseInt(e.textContent.trim(), 10) : NaN; };
  const n1 = num("n1"), n2 = num("n2");
  if (!Number.isFinite(n1) || !Number.isFinite(n2)) return null;
  const op = (q.querySelector(".cal") ? q.querySelector(".cal").textContent : "+").trim();
  let ans;
  if (/[x×*]/i.test(op)) ans = n1 * n2;
  else if (/[-−]/.test(op)) ans = n1 - n2;
  else ans = n1 + n2;
  inp.setAttribute("data-ub-f", "mathcaptcha");
  return String(ans);
})()"""


# ⛔ DISCOVER_CONTACT's candidate filter rejects a form whose extra inputs are
# native-`required` or type=tel, but it does NOT look at aria-required, and a
# field can be made required dynamically after discovery. Such a field slips
# through, is never marked (so the typed path never fills it), stays empty, and
# the town answers "This field is required" -- AFTER a captcha token was bought
# (258 such rows, business 2026-11-03). So before any solve, fill every
# required/aria-required VISIBLE empty control in the chosen form from the
# persona; the caller then skips the solve and ends the row `noform-required` if
# one is still empty, rather than paying to fail. A field with no persona value
# stays empty and triggers that skip. Phone uses the forms number (values['phone']).
# Generic and persona-driven, no per-site config. JS-fill (native setter + input
# /change) because these are fields the hand-typed path never marked; a required
# checkbox is consent/terms, so it is ticked. Scope is the marked email field's
# form, falling back to the document when the fields are not wrapped in a <form>.
BRAND_NAME = {"pushbuild.com": "Pushbuild", "tripathand.app": "Trip at Hand", "ourtownstore.com": "Our Town Store",
              "inklingbook.com": "Inkling", "returnedequity.com": "Returned Equity", "journeyfolio.app": "JourneyFolio",
              "katamacreek.com": "Katama Creek",
              "getthingsofyou.com": "Things of You", "thingsofyouhq.com": "Things of You"}
VSELECT_OPEN = r"""(() => {
  const i = [...document.querySelectorAll("input.vs__search")].find(i =>
    (i.required || i.getAttribute('aria-required') === 'true') && i.getBoundingClientRect().width > 0
    && !(i.closest('.v-select') && i.closest('.v-select').querySelector('.vs__selected'))
    && !i.dataset.ubVsTried);
  if (!i) return false;
  i.dataset.ubVsTried = '1'; i.focus(); i.dispatchEvent(new MouseEvent('mousedown', {bubbles: true}));
  return true;
})()"""
VSELECT_PICK = r"""((prefer) => {
  const os = [...document.querySelectorAll('.vs__dropdown-option')].filter(o => !o.classList.contains('vs__dropdown-option--disabled'));
  if (!os.length) return '';
  let o = null;   // prefer is '|'-separated, tried IN ORDER (first alternative wins, not first option)
  for (const p of (prefer || '').split('|').filter(Boolean)) { const rx = new RegExp(p, 'i'); o = os.find(x => rx.test(x.textContent)); if (o) break; }
  o = o || os[0];
  o.click(); return o.textContent.trim();
})"""

FILL_REQUIRED = r"""((vals) => {
  const seen = (e) => { const s = getComputedStyle(e), r = e.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  // Builders that mark required only in markup (Duda dmform "dmRequiredField" wrapper, a trailing "*"):
  // toyf 11-30, 4 Duda rows paid a solve then got "This field is required".
  const req = (e) => e.required || e.getAttribute('aria-required') === 'true'
    || (e.type !== 'checkbox' && e.type !== 'radio' && (
         /\brequired\b|RequiredField/i.test([e.parentElement, e.parentElement && e.parentElement.parentElement]
           .map(w => (w && typeof w.className === 'string') ? w.className : '').join(' '))
      || /\*\s*$/.test(((e.labels && e.labels[0] && e.labels[0].textContent) || e.placeholder || '').trim())));
  const em = document.querySelector("[data-ub-f='email']")
          || document.querySelector("[data-ub-f='message']")
          || document.querySelector("[data-ub-f='submit']");
  const form = (em && em.closest('form')) || document;
  const setVal = (e, v) => {
    const proto = e.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype
                : e.tagName === 'SELECT' ? HTMLSelectElement.prototype
                : HTMLInputElement.prototype;
    const d = Object.getOwnPropertyDescriptor(proto, 'value');
    if (d && d.set) d.set.call(e, v); else e.value = v;
    e.dispatchEvent(new Event('input', {bubbles: true}));
    e.dispatchEvent(new Event('change', {bubbles: true}));
  };
  const keyOf = (e) => {
    const h = ((e.name || '') + ' ' + (e.id || '') + ' ' + (e.placeholder || '') + ' '
      + (e.getAttribute('aria-label') || '') + ' '
      + ((e.labels && e.labels[0] && e.labels[0].textContent) || '')).toLowerCase();
    if (/company|organi[sz]ation|business.?name|\bfirm\b/.test(h)) return 'company';
    if (/zip|postal/.test(h)) return 'zip';
    if (/\bcity\b|\btown\b/.test(h)) return 'city';
    if (/\bstate\b|province|region/.test(h)) return 'state';
    if (/address|street/.test(h) && !/e-?mail|web|site|url|\bip\b/.test(h)) return 'address';
    // WPForms name subfields: name wpforms[fields][0][first], id ...-field_0, sublabel "First" (christophersjewelryandgifts.com 12-08)
    if (/first.?name|fname|given|\[first\]/.test(h)) return 'first';
    if (/last.?name|lname|surname|family|\[last\]/.test(h)) return 'last';
    if (e.type === 'email' || /e-?mail/.test(h)) return 'email';
    if (e.type === 'tel' || /phone|\btel\b|mobile|\bcell\b/.test(h)) return 'phone';
    // Names that mean a phone without saying so (thread-business-2 12-09). Never a bare *number*:
    // order/account/permit/"number of" fields stay unfilled and skip.
    if (/^(your|contact)[-_]?number$/i.test(e.name || '')) return 'phone';
    if (/subject|regarding|topic/.test(h)) return 'subject';
    if (e.tagName === 'TEXTAREA'
      || /message|comment|enquir|inquir|question|detail|your note|how can|tell us|body/.test(h)) return 'message';
    if (/full.?name|your name|\bname\b/.test(h)) return 'full';
    return null;
  };
  const filled = [], remaining = [];
  const ctrls = [...form.querySelectorAll(
    "input:not([type=hidden]):not([type=submit]):not([type=button]):not([type=image]):not([type=reset]),textarea,select")];
  for (const e of ctrls) {
    if (!req(e) || e.disabled || e.readOnly || !seen(e)) continue;
    // vue-select (NextRequest "Department", rerq 12-07): the search input stays '' after a pick; the
    // choice lives in .vs__selected. VSELECT_PICK below makes the pick; here only judge it.
    if (e.classList.contains('vs__search')) {
      const vs = e.closest('.v-select');
      if (!(vs && vs.querySelector('.vs__selected'))) remaining.push({t: 'vselect', label: (e.id || '').slice(0, 40)});
      continue;
    }
    const t = (e.type || e.tagName).toLowerCase();
    if (t === 'radio') {
      const grp = [...form.querySelectorAll('input[type=radio][name="' + CSS.escape(e.name || '') + '"]')];
      if (grp.some(r => r.checked)) continue;
      // Pick only an option whose meaning is unambiguous for a cold email: "Email" as the contact
      // method, else a general/other bucket. Anything else stays a skip (r40f 12-02..08: 20 rows
      // with required radios such as "How should we contact you" / "Who is this comment for").
      const lab = r => ((r.labels && r.labels[0] && r.labels[0].textContent) || r.value || '').trim();
      const pick = grp.find(r => !r.disabled && /^e-?mail\b/i.test(lab(r)))
        || grp.find(r => !r.disabled && /^(general|other|general (question|inquiry|information))\b/i.test(lab(r)));
      if (pick) {
        pick.checked = true;
        pick.dispatchEvent(new Event('click', {bubbles: true}));
        pick.dispatchEvent(new Event('change', {bubbles: true}));
        if (pick.checked) { filled.push('radio:' + lab(pick).slice(0, 20)); continue; }
      }
      remaining.push({t: 'radio', label: (e.name || e.id || '').slice(0, 40)});
      continue;
    }
    if (t === 'checkbox') {
      if (e.checked) continue;
      // Wix renders its reCAPTCHA as a hidden required "Captcha…__checkbox"; it is the
      // captcha path's to clear, not consent (Cinco Books 2026-11-04).
      if (/captcha/i.test((e.className || '') + ' ' + (e.name || '') + ' ' + (e.id || ''))) continue;
      e.checked = true;                         // a required checkbox is consent/terms
      e.dispatchEvent(new Event('click', {bubbles: true}));
      e.dispatchEvent(new Event('change', {bubbles: true}));
      if (e.checked) filled.push('consent'); else remaining.push({t, label: (e.name || e.id || '').slice(0, 40)});
      continue;
    }
    if (e.tagName === 'SELECT') {
      const ph = e.selectedOptions[0] && /^\s*(select|choose|please|--|none)/i.test(e.selectedOptions[0].textContent || '');
      if (e.value && !ph) continue;             // already a real choice
      const want = keyOf(e) === 'state' && vals.state
        && [...e.options].find(o => o.value && new RegExp('^\\s*(' + vals.state + '|' + (vals.state_name || '-') + ')\\s*$', 'i').test(o.textContent || o.value));
      const opt = want || [...e.options].find(o => o.value && !o.disabled
        && !/^\s*(select|choose|please|--|none)/i.test(o.textContent || ''));
      if (opt) { setVal(e, opt.value); if (e.value === opt.value) { filled.push('select'); continue; } }
      remaining.push({t: 'select', label: (e.name || e.id || '').slice(0, 40)});
      continue;
    }
    if ((e.value || '').trim()) continue;       // already filled (typed path or a default)
    // A hand-rolled arithmetic check ("Quick check: what is 3 + 4?", MerryHill Books
    // 2026-11-04): read the sum off the field's own label and answer it.
    const lt = ((e.labels && e.labels[0] && e.labels[0].textContent) || e.placeholder || '');
    const mm = lt.match(/(\d+)\s*([-+x×*])\s*(\d+)\s*(=|\?|$)/i);
    if (mm && /what|check|human|answer|solve|sum|=/i.test(lt)) {
      const x = +mm[1], y = +mm[3], ans = mm[2] === '+' ? x + y : mm[2] === '-' ? x - y : x * y;
      setVal(e, String(ans)); if ((e.value || '').trim()) { filled.push('math'); continue; }
    }
    const k = keyOf(e), v = k && vals[k];
    if (v) { setVal(e, v); if ((e.value || '').trim()) { filled.push(k); continue; } }
    remaining.push({t, k: k || '?', label: (e.name || e.id || e.placeholder || '').slice(0, 40)});
  }
  return JSON.stringify({filled, remaining});
})"""


def job_contact(b, row, cfg, w, dry=False, shot=None):
    shop_native = False
    """One outreach row: open a town's contact form, fill it by hand, press any
    captcha checkbox, submit, and read the verdict. Field choice, message and
    the success/refusal patterns are the v1 lane's own (outreach/
    extract_config.py lifts them), so both lanes post the same text and score
    the same way. Statuses match the lane's results file.

    ⛔ No captcha is ever bought in the pod. With DROVER_SOLVER_URL set, a
    widget the hand could not clear goes to the host's solve broker (one
    ledger, one cap); without it, or when the broker refuses, the row ends
    `blocked` before submit. A form is never sent without the token it asked for.
    `dry` stops before the submit press: a timing run that sends nothing."""
    import re
    t0 = time.time()
    signup = cfg.get("MODE") == "signup"
    ok_rx, fail_rx = re.compile(cfg["OK"] if signup else cfg["OK_CONTACT"], re.I), re.compile(cfg["FAIL_TEXT"], re.I)

    PAID[0] = None
    def done(status, note):
        report_outcome(status)
        if shot:
            try:
                b.shot(shot)
            except (TimeoutError, RuntimeError):
                pass
        if status == "submitted" and cfg.get("REF_RX"):   # records lane: the portal's request number (business-2 11-30)
            try:
                m = re.search(cfg["REF_RX"], b.eval(cfg["BODY"]) or "", re.I)
                note = (f"ref={m.group(1)}|" if m else "ref=|") + note
            except Exception:
                note = "ref=|" + note
        return {"key": row["key"], "address": row["address"], "status": status, "note": note[:300],
                "exitIp": (b.ident or {}).get("ip"), "seconds": round(time.time() - t0, 1)}

    try:
        b.navigate(row["url"], settle=2.0)
    except Exception as e:
        return done("error", f"navigate: {e}")
    # Chrome's own error page (TLS/connection failure) has no form, and was graded noform: 12-02 signup
    # noform re-check, 276 of 660 "missed" forms were https ERR_SSL_PROTOCOL_ERROR / ERR_CONNECTION_CLOSED
    # sites that serve the form over http. Try http once; still an error page -> blocked, not noform.
    def egress_canary():
        """'' when the proxy carries a known-good page; else what failed. A dead VPN exit shows as
        ERR_EMPTY_RESPONSE or as HTTP 500 on every site (12-05: 815 blocked rows, then 38 'http 500')."""
        try:
            # Not generate_204: Chrome does not commit a 204 navigation, so the tab kept the site's
            # error/5xx page and every canary read as dead (12-05 17:00-23:40, signups 0 rows). about:blank
            # first, then a page that answers 200, and the URL must actually be the canary's.
            b.navigate("about:blank", settle=0.3)
            b.navigate("https://www.google.com/robots.txt", settle=1.0)
            e = b.eval(NAVERR)
            if e:
                return e
            if "google.com/robots.txt" not in (b.eval("location.href") or ""):
                return "canary did not load"
            cs = int(b.eval("(performance.getEntriesByType('navigation')[0] || {}).responseStatus || 0") or 0)
            return "" if cs in (0, 200) else f"canary http {cs}"
        except Exception as e:
            return f"canary navigate: {e}"[:80]
    def clear_challenge():
        """True once the page is not a bot interstitial (or never was); False if it is still one after
        CF_WAIT_S. Presses a visible Turnstile box at most twice, the first time after ~6 s, since
        most managed challenges pass on their own."""
        t0c = time.time(); pressed = 0; hnd = None; renav = False
        while True:
            try:
                st = json.loads(b.eval(CF_STATE) or "null")
            except Exception:
                st = None
            if os.environ.get("CF_DEBUG"):
                try:
                    dbg = b.eval("JSON.stringify({t: document.title, u: location.href.slice(0, 80), body: (document.body && document.body.innerText || '').slice(0, 160),"
                                 " inputs: [...document.querySelectorAll('input')].map(i => (i.name || i.id) + ':' + i.type).slice(0, 8),"
                                 " ifr: [...document.querySelectorAll('iframe')].map(f => f.src.slice(0, 60)),"
                                 " anc: (() => { const o = []; let e = document.querySelector(\"input[name='cf-turnstile-response']\"); for (let k = 0; e && k < 6; k++, e = e.parentElement) { const r = e.getBoundingClientRect(); o.push(e.tagName + '#' + e.id + '.' + (e.className || '').toString().slice(0, 20) + ' ' + [r.left, r.top, r.width, r.height].map(Math.round).join(',') + ' sh=' + !!e.shadowRoot + ' kids=' + e.children.length); } return o; })()})")
                except Exception as e:
                    dbg = f"eval {e}"
                open(os.environ["CF_DEBUG"], "a").write(f"CFDBG {round(time.time() - t0c)}s st={st} {dbg}\n")
            if not st:
                # A passed challenge reloads the page: mid-navigation the tab reads about:blank with no
                # title, which is not a cleared page (ucfsd 12-09). Only an http(s) page counts.
                try:
                    href = b.eval("location.href") or ""
                except Exception:
                    href = ""
                if href.startswith("http"):
                    return True
                if pressed and not renav:
                    # After a press the tab sat on about:blank for the rest of the wait (ucfsd 12-09,
                    # calibration trusted, press on the box): the challenge's own reload leaves this
                    # session on a blank frame. Load the row again; a cf_clearance cookie now passes it.
                    renav = True
                    try:
                        b.navigate(row["url"], settle=2.0)
                    except Exception:
                        pass
                    continue
                st = {"box": None, "dpr": 1}
            el = time.time() - t0c
            if el > CF_WAIT_S:
                return False
            box = st.get("box")
            if box and pressed < 2 and el > 6:
                try:
                    if hnd is None:
                        hnd = w.Hands(b); cal = hnd.calibrate()
                        if os.environ.get("CF_DEBUG"):
                            open(os.environ["CF_DEBUG"], "a").write(f"CFDBG calibrate {cal} geom={hnd.geometry()}\n")
                    x = box[0] + random.uniform(22, 34); y = box[1] + box[3] / 2 + random.uniform(-4, 4)
                    if os.environ.get("CF_DEBUG"):
                        open(os.environ["CF_DEBUG"], "a").write(f"CFDBG press page=({x:.0f},{y:.0f}) screen=({hnd.dx + x:.0f},{hnd.dy + y:.0f})\n")
                    hnd.move_screen(round(hnd.dx + x * st["dpr"]), round(hnd.dy + y * st["dpr"]))
                    time.sleep(random.uniform(0.15, 0.4))
                    w.xdo("click", "1")
                except Exception:
                    pass
                pressed += 1
                time.sleep(5)
                continue
            time.sleep(2)
    NAVERR = "(location.href.startsWith('chrome-error:') ? (document.body.innerText.match(/ERR_[A-Z_]+/) || ['ERR'])[0] : '')"
    try:
        nerr = b.eval(NAVERR)
        if nerr and row["url"].startswith("https://"):
            b.navigate("http://" + row["url"][8:], settle=2.0)
            nerr = b.eval(NAVERR)
        if nerr:
            # ⛔ Canary before blaming the site: when the VPN exit dies mid-run (auth-storm guard
            # stops it; the proxy then answers ERR_EMPTY_RESPONSE to everything), every row read
            # `blocked` and was never retried (r40/r75/r75intl 12-04..05, ~550 rows). A canary
            # that also fails = egress dead: status `egress`, which lane.py turns into no ROW + shard exit.
            cerr = egress_canary()
            if cerr:
                return done("egress", f"egress dead: {nerr} on site, {cerr} on canary")
            return done("blocked", f"net: {nerr} over https and http")
    except Exception:
        pass
    # A Cloudflare managed challenge ("Just a moment...") on the VPN exit was graded blocked after
    # discovery polled it for ~20 s and then re-navigated to four guessed paths, each of which
    # restarts the challenge (r40f 12-06..08: 99 rows "challenge: Just a moment..."). Sit on the
    # first page until it clears; if a Turnstile checkbox is showing, press it with the real pointer.
    # cf_clearance then covers every later navigation on that origin.
    if not signup and not clear_challenge():
        try:
            title = b.eval("document.title") or ""
        except Exception:
            title = ""
        return done("blocked", f"challenge: {title[:50]} (did not clear in {CF_WAIT_S}s)")

    # Forms render late (JS builders, consent walls): ask again for ~20 s.
    def discover(polls=10):
        f = {}; revealed = []  # one reveal attempt per page
        for _ in range(polls):
            try:
                f = json.loads(b.eval(DISCOVER_SIGNUP if signup else cfg["DISCOVER_CONTACT"]) or "{}")
            except Exception as e:
                f = {"ok": False, "why": f"discover failed: {e}"}
            if f.get("ok") and not signup:
                try:
                    sc = json.loads(b.eval(MSG_FORM_SCOPE) or "{}")
                except Exception:
                    sc = {}
                if sc.get("rescope"):
                    src = cfg["DISCOVER_CONTACT"]
                    pat = "const em = [...document.querySelectorAll("
                    if pat in src:
                        try:
                            f = json.loads(b.eval(src.replace(pat, "const em = [...(window.__ubScope || document).querySelectorAll(", 1)) or "{}")
                        except Exception as e:
                            f = {"ok": False, "why": f"rescoped discover failed: {e}"}
                    else:
                        f = {"ok": False, "why": "message landed outside the email's form; rescope pattern missing"}
            if f.get("ok"):
                break
            if f.get("why") in ("no-email-input", "no-signup-form") and len(revealed) < 2 and (not revealed or revealed[-1] == "opener"):
                try:
                    revealed.append(b.eval(REVEAL_SIGNUP if signup else REVEAL_FORM))
                    if revealed[-1]:
                        time.sleep(1.5)
                        continue
                except Exception:
                    revealed.append(None)
            time.sleep(2)
        return f

    def go(u, polls=10):
        try:
            b.navigate(u, settle=2.0)
            return discover(polls)
        except Exception as e:
            return {"ok": False, "why": f"{u}: {e}"}

    found = discover()
    if not found.get("ok") and not signup and cfg.get("FOLLOW_RX"):
        # records lane: follow the page's own request-form link(s) -- NEVER the generic Contact
        # fallbacks below, which would file a records request through a general contact form.
        try:
            hrefs = json.loads(b.eval("(rx => JSON.stringify([...new Set([...document.querySelectorAll('a[href]')]"
                ".filter(a => !/\\.(pdf|docx?|rtf)(\\?|$)|^mailto:|^tel:/i.test(a.getAttribute('href')))"
                ".filter(a => new RegExp(rx, 'i').test((a.innerText || '') + ' ' + a.href)).map(a => a.href))].slice(0, 3)))("
                + json.dumps(cfg["FOLLOW_RX"]) + ")") or "[]")
        except Exception:
            hrefs = []
        for h in hrefs:
            found = go(h)
            if found.get("ok"):
                break
    elif not found.get("ok") and not signup:
        # Rows often carry only a homepage: follow the site's own Contact link
        # once and look again (r8 2026-10-26: 5/7 homepages ended `noform`).
        try:
            href = b.eval(CONTACT_LINK)
        except Exception:
            href = None
        if href:
            found = go(href)
        # The row URL is a guessed /pages/contact that 404s (lcf 11-30: 4/5 rows): the
        # homepage's own Contact link is the real page (/pages/contact-us and the like).
        if not found.get("ok"):
            try:
                home = b.eval("location.origin")
                if home and str(home).startswith("http"):
                    b.navigate(home + "/", settle=2.0)
                    h2 = b.eval(CONTACT_LINK)
                    if h2 and h2 != href:
                        href = h2; found = go(h2)
            except Exception:
                pass
        # No Contact link, or none that held a form: the conventional paths
        # (business 11-08 false-noform list: Shopify /pages/contact, WP /contact-us).
        if not found.get("ok"):
            try:
                origin = b.eval("location.origin")
            except Exception:
                origin = None
            for path in ("/contact", "/contact-us", "/pages/contact", "/pages/contact-us"):
                if not origin or not str(origin).startswith("http") or found.get("ok"):   # "null" on an error page (11-23)
                    break
                if href and href.rstrip("/").endswith(path):
                    continue
                f = go(origin + path, polls=4)  # a guessed path: ~8 s, not 20
                if f.get("ok") or "discover failed" not in f.get("why", ""):
                    found = f
        # A form-provider iframe (Typeform, Jotform, HubSpot, Google Forms...) is
        # cross-origin, so DISCOVER_CONTACT cannot see into it: open its src.
        if not found.get("ok"):
            try:
                src = b.eval(FORM_IFRAME)
            except Exception:
                src = None
            if src:
                found = go(src)
    if not found.get("ok") and cfg.get("FOLLOW_RX"):
        try:
            src = b.eval(FORM_IFRAME)
        except Exception:
            src = None
        if src:
            found = go(src)
    if not found.get("ok"):
        # A bot challenge has no form either; call it what it is so it counts as
        # blocked, not noform (peace4kids.org 11-08 served "Just a moment...").
        try:
            title = b.eval("document.title") or ""
        except Exception:
            title = ""
        if CHALLENGE.search(title):
            return done("blocked", f"challenge: {title[:60]}")
        try:   # an HTTP error page is not "no form" either (12-02 re-check: 205 noform rows were 5xx)
            st = int(b.eval("(performance.getEntriesByType('navigation')[0] || {}).responseStatus || 0") or 0)
        except Exception:
            st = 0
        if st >= 500:
            cerr = egress_canary()
            if cerr:
                return done("egress", f"egress dead: http {st} on site, {cerr} on canary")
        if st >= 400 and signup:   # signup only: a contact lane ends on a guessed /contact path that may 404
            return done("blocked", f"http {st}: {found.get('why', 'no form')}")
        if cfg.get("SIGNUP_RX"):   # records lane: a login/account wall is needs-signup, not noform (never sign up)
            try:
                pw = b.eval("!!document.querySelector('input[type=password]')")
                if pw or re.search(cfg["SIGNUP_RX"], b.eval(cfg["BODY"]) or "", re.I):
                    return done("needs-signup", found.get("why", "no form") + (" (password field)" if pw else " (account text)"))
            except Exception:
                pass
        return done("noform", found.get("why", "no form"))
    # Edlio "secure messages" (/apps/contact/): mousedown on any field opens
    # #authentication_modal, "verify your identity ... Sign in with" Google or
    # Microsoft, and the send needs that OAuth token. Not a dismissable popup:
    # r40 12-05 read it as "covered by header.cf / p.modal-message /
    # div.modal-content". We never sign in, so it is a login wall.
    if not signup:
        try:
            if b.eval("!!(document.querySelector('#authentication_modal') && document.querySelector('#auth_id,[name=auth_id]'))"):
                return done("noform", "login-required: Edlio secure messages (Google/Microsoft sign-in)")
        except Exception:
            pass
    if not signup:
        try:
            why = b.eval(NOT_CONTACT)
        except Exception:
            why = ""
        if why:
            return done("not-contact-form", why)
    try:
        why = b.eval(QUOTE_FORM)
    except Exception:
        why = ""
    if why:
        return done("skip-quoteform", why)
    try:
        why = b.eval(COMMENT_FORM)
    except Exception:
        why = ""
    if why:
        return done("skip-commentform", why)
    try:
        if b.eval(SPLIT_NAME) == "split":
            flds = found.setdefault("fields", {})
            flds["first"], flds["last"], flds["full"] = True, True, False
    except Exception:
        pass
    town = row.get("town") or row["address"].split("@")[0]
    # A row may carry its own subject and message (per-recipient text, e.g. the
    # ca-up lane); "\n" in the TSV cell is a newline.
    values = {"email": row["address"], "first": row["first"], "last": row["last"],
              "full": (row["first"] + " " + row["last"]).strip(),
              "subject": (row.get("subject") or cfg["SUBJECT"]).replace("\\n", "\n"),
              "message": (row.get("message") or cfg["MSG_TMPL"].replace("{address}", row["address"])
                          .replace("{town}", town)).replace("\\n", "\n"),
              # Required phone fields (FILL_REQUIRED only): the designated Pushbuild
              # forms number, every brand -- never Ben's (memo 730c660a; business
              # 2026-11-04 08:53). A row may override it.
              # "-" = this brand has no phone: a required phone stays empty and the row
              # ends noform-required, never sending another brand's number (business-2 11-24).
              "phone": "" if (row.get("phone") or "").strip() == "-" else (row.get("phone") or "(857) 410-6988"),
              # Required company/address fields (FILL_REQUIRED only; business 2026-11-04
              # 10:53): the brand's own name as company, the Grandville mailing address.
              "company": row.get("company") or BRAND_NAME.get(row["address"].rsplit("@", 1)[-1].split(".", 1)[-1]
                                                              if row["address"].count(".") > 1 and row["address"].rsplit("@", 1)[-1].startswith("mail.")
                                                              else row["address"].rsplit("@", 1)[-1], "Pushbuild"),
              "address": "2885 Sanford Ave SW #13488", "city": "Grandville", "state": "MI",
              "state_name": "Michigan", "zip": "49418"}
    if not signup:   # base-domain gate on everything we write into the form
        if GATE is None:
            return done("skip-basedomain", "sendgate unavailable (no /gate/sendgate.py); not sent unscreened")
        left = []
        for k in ("subject", "message"):
            values[k], h = GATE.screen(values[k], row["address"])
            left += h
        if left:
            return done("skip-basedomain", "base domain left after fix: " + ",".join(sorted(set(left))))
    # WPForms math captcha (see MATHCAPTCHA): a required arithmetic field drover
    # otherwise leaves empty -> "This field is required". Contact lane only.
    if not signup:
        try:
            math_ans = b.eval(MATHCAPTCHA)
        except Exception:
            math_ans = None
        if math_ans:
            values["mathcaptcha"] = math_ans
            found.setdefault("fields", {})["mathcaptcha"] = True
    hands = w.Hands(b)
    try:
        hands.calibrate()
        if not signup:          # a signup's target can BE a Klaviyo/Privy popup
            try:
                b.eval(HIDE_POPUPS)
            except (RuntimeError, TimeoutError):
                pass
        # A cookie modal can cover the form and lock the page's scroll (live
        # 2026-10-25, ghentmn.gov: CookieConsent's #cc-main over every field,
        # "could not scroll into view"). Dismiss it by hand, refusing first.
        for _ in range(2):
            if not b.eval(DISMISS_CONSENT):
                break
            hands.click("[data-ub-cc]")
            time.sleep(random.uniform(0.6, 1.2))
        for k in ("first", "last", "full", "email") if signup else ("first", "last", "full", "email", "subject", "message", "mathcaptcha"):
            if k != "email" and k != "message" and not found["fields"].get(k):
                continue
            sel = f"[data-ub-f='{k}']"
            try:
                click_field(b, hands, w, sel)
            except RuntimeError as e:
                # The page re-rendered after discovery (hydration, a popup remount) and the
                # data-ub-f marks are gone: "no element [data-ub-f='email']" (signups 11-30:
                # 38 rows, rising daily). Re-discover once, which re-marks, then retry.
                if "no element [data-ub-f=" in str(e):
                    f2 = discover(polls=4)
                    if not f2.get("ok"):
                        raise
                    found["fields"].update(f2.get("fields") or {})
                    click_field(b, hands, w, sel)
                else:
                    # A newsletter popup landed on the footer form after discovery;
                    # hide it and try once more (memo eaf5c323). Only for a
                    # reach/landing failure -- anything else is a real error.
                    if "covered by" not in str(e) and "pointer would not land" not in str(e) and "could not scroll" not in str(e):
                        raise
                    hid = "" if "could not scroll" in str(e) else b.eval(DISMISS_OVERLAY + f"({json.dumps(sel)})")
                    hid = hid or b.eval(DISMISS_MODAL + f"({json.dumps(sel)})")
                    if not hid:
                        raise
                    time.sleep(random.uniform(0.4, 0.9))
                    click_field(b, hands, w, sel)
            # Type, then verify by reading the field back. xdotool returns when it
            # has SENT keystrokes, not when the page processed them, and a late
            # re-render (React/Wix/Gravity Forms) can drop the tail or take focus
            # away entirely (measured: "Our " for "Our Store", "" for a full name).
            # So CONVERGE instead of erroring on the first miss: when the field is
            # a prefix of the target, type only the missing suffix (covers the
            # empty case too); otherwise clear and retype. Re-focus each round,
            # because a dropped tail usually means focus was lost mid-type.
            # A field's maxlength silently drops the tail, so the readback can
            # never match (live 2026-11-03: 14 resi rows stuck at 150/180 chars).
            # Fit the value to the limit first, at a sentence, else word, boundary.
            ml = b.eval(f"(e => e ? e.maxLength : -1)(document.querySelector({json.dumps(sel)}))")
            want = fit(values[k], ml) if k in ("subject", "message") and isinstance(ml, int) and ml > 0 else values[k]
            got = ""
            hands.type(want)
            for _ in range(4):
                for _ in range(10):                 # let in-flight keystrokes land
                    got = b.eval(f"(e => e && e.value)(document.querySelector({json.dumps(sel)}))") or ""
                    if got == want:
                        break
                    time.sleep(0.15)
                if got == want:
                    break
                if not b.eval(f"(t => !!t && (document.activeElement === t || t.contains(document.activeElement)))"
                              f"(document.querySelector({json.dumps(sel)}))"):
                    click_field(b, hands, w, sel)   # focus was lost; take it back
                if want.startswith(got):
                    hands.type(want[len(got):])            # finish the tail (empty got => whole value)
                else:
                    w.xdo("key", "ctrl+a"); w.xdo("key", "Delete")   # wrong/extra chars: clear, retype
                    hands.type(want)
            if got != want:
                g, v = str(got), want
                at = next((i for i in range(min(len(g), len(v))) if g[i] != v[i]), min(len(g), len(v)))
                return done("error", f"field {k} reads back {len(g)}/{len(v)} chars after 4 tries, differs at {at}: "
                                     f"got {g[max(0, at - 20):at + 20]!r} want {v[max(0, at - 20):at + 20]!r}")
            time.sleep(random.uniform(0.3, 1.0))
        for i in range(len(found.get("boxes") or [])):
            sel = f"[data-ub-f='box{i}']"
            tgt = b.eval(CHECKBOX_TARGET + "(" + json.dumps(sel) + ")") or sel
            hands.click(tgt)
            time.sleep(random.uniform(0.2, 0.6))
    except RuntimeError as e:
        return done("blocked", f"form field unreachable — {e}")
    # ⛔ Before any captcha is bought: fill required/aria-required fields the
    # typed path never marked (aria-required slips past DISCOVER_CONTACT's
    # native-`required` filter; a field can also turn required after discovery),
    # then end the row `noform-required` -- no solve, no pointless submit -- if
    # one is still empty. The lane bought 258 tokens that then hit "This field is
    # required" (business 2026-11-03); a required phone has no persona value, so
    # such a form ends here instead of at a paid-and-failed submit.
    if True:  # signups too (11-09)
        # Required vue-select dropdowns first (NextRequest records portals: St. Louis MO, Tangipahoa LA,
        # Suwannee FL ended noform-required on an empty "Department", rerq 12-07). Open in one eval, pick
        # in the next: the options render on Vue's next tick. Prefer cfg SELECT_PREFER, else the first.
        for _ in range(4):
            try:
                if not b.eval(VSELECT_OPEN):
                    break
                time.sleep(0.6)
                b.eval(VSELECT_PICK + "(" + json.dumps(cfg.get("SELECT_PREFER") or "") + ")")
                time.sleep(0.4)
            except Exception:
                break
        try:
            req_fill = json.loads(b.eval(FILL_REQUIRED + "(" + json.dumps(values) + ")") or "{}")
        except Exception:
            req_fill = {}
        rem = req_fill.get("remaining") or []
        if rem:
            names = ", ".join((f.get("label") or f.get("k") or f.get("t") or "?") for f in rem)
            return done("noform-required", f"required field(s) empty, solve not bought: {names}")
    kind = "none"
    if not dry and hasattr(b, "net_watch"):
        b.net_watch()
    url_form = b.eval("location.href")  # baseline: a nav away from here after a
    # bought token means the form submitted. paid_solve's write can hang BECAUSE
    # the widget callback submitted and then navigated, which was logged `unsure`
    # and deflated the pass rate (Ben, #unibrowse 2026-10-26).
    if b.eval(CAPTCHA_PRESENT):
        kind = "captcha"
        for name, sel, fx, fy, field in WIDGETS:
            if not b.eval(f"!!document.querySelector({json.dumps(sel)})"):
                continue
            kind = name
            try:
                left, top, bw, bh, dpr = hands.reach(sel)
            except RuntimeError:
                # The checkbox could not be brought into view even with reach()'s
                # scripted fallback: on an INVISIBLE reCAPTCHA the anchor iframe
                # is present but has no clickable box (trentontn.net, live
                # 2026-10-25). Don't give up -- break to the paid_solve path,
                # which detects invisible/v2 and buys the right token (and
                # refuses a v3/no-widget cleanly). Strictly better than ending
                # the row here: a reachable box was already reached above.
                break
            hands.move_screen(round(hands.dx + (left + bw * fx) * dpr), round(hands.dy + (top + bh * fy) * dpr), width=24 * dpr)
            pre, dwell = w.hm.press_timing(w.CFG)
            w.xdo("sleep", f"{pre:.3f}", "mousedown", "1", "sleep", f"{dwell:.3f}", "mouseup", "1")
            for _ in range(8):
                time.sleep(1)
                if b.eval(TOKEN + f"({json.dumps(field)})"):
                    break
            break
        token = any(b.eval(TOKEN + f"({json.dumps(f)})") for *_, f in WIDGETS)
        if not token and kind == "captcha":
            try:
                st = json.loads(b.eval(TS_BOX) or "null")
            except Exception:
                st = None
            if st and st.get("box"):
                kind = "turnstile"
                time.sleep(random.uniform(0.6, 1.4))
                bx = st["box"]; x = bx[0] + random.uniform(22, 34); y = bx[1] + bx[3] / 2 + random.uniform(-4, 4)
                hands.move_screen(round(hands.dx + x * st["dpr"]), round(hands.dy + y * st["dpr"]), width=24 * st["dpr"])
                pre, dwell = w.hm.press_timing(w.CFG)
                w.xdo("sleep", f"{pre:.3f}", "mousedown", "1", "sleep", f"{dwell:.3f}", "mouseup", "1")
                for _ in range(12):
                    time.sleep(1)
                    if b.eval(TOKEN + '("cf-turnstile-response")'):
                        token = True; kind += "+pressed"
                        break
                else:
                    if not st.get("input"):
                        # Widget in a closed shadow root: its token is not readable here. Submit after the
                        # press; the network grade (net:no-request vs a POST) still says if it went.
                        token = True; kind += "+pressed?"
        if signup and not token and kind == "captcha":
            # Score-only reCAPTCHA (v3): no widget, nothing to press or buy;
            # the page mints its own token on submit. Signups never buy one.
            kind += "+v3"
        if not token and kind != "none" and not kind.endswith("+v3"):
            # business 11-23: on Shopify the hCaptcha is invisible and Shopify's own submit handler
            # re-runs it, so a bought token is never used (12/12 Shopify rows 11-23 graded
            # net:no-request after the press). Don't buy until a native-submit path is proven.
            try:
                # eval runs in an isolated world, where window.Shopify is never visible (cb4-cb6 guard
                # never fired: 50 Shopify buys 11-23). Use DOM signals the isolated world can see.
                shop = bool(b.eval("!!document.querySelector('input[name=form_type][value=contact],"
                                   "script[src*=\"cdn.shopify.com\"],link[href*=\"cdn.shopify.com\"],"
                                   "meta[name=shopify-checkout-api-token],meta[name=shopify-digital-wallet]')", timeout=8))
                # Tiendanube/Nuvemshop: same shape, 1 of 22 paid solves sent anything (11-24, ink lane .ar/.br).
                tn = not shop and bool(b.eval("!!document.querySelector('link[href*=\"mitiendanube.com\"],"
                                              "script[src*=\"mitiendanube.com\"],link[href*=\"nuvemshop\"],script[src*=\"nuvemshop\"]')", timeout=8))
            except (RuntimeError, TimeoutError):
                shop = tn = False
            if shop and os.environ.get("SHOPIFY_PAID") == "1" and kind in ("hcaptcha", "recaptcha"):   # +recaptcha: thread-business-2 11-30, same broker daily cap
                # thread-business-2 11-29 (Ben accepted freelance/am4, lcf only): buy the token, then
                # submit the form NATIVELY (HTMLFormElement.prototype.submit skips Shopify's submit
                # listener, which is what re-ran the invisible hCaptcha and discarded the bought token).
                shop_native = True
            elif shop and kind == "hcaptcha" and os.environ.get("SHOPIFY_FREE", "1") == "1":
                # thread-business-2 12-01 (Ben #unibrowse 10-23: visible captchas get our own XTEST input):
                # the checkbox loop above already pressed any visible box. Shopify's hCaptcha is invisible
                # and its own submit handler runs it, so press submit by hand and let it score us. Never
                # bought. A challenge served after the press ends the row "skip-shopify" with no "|", so
                # the lane retries it once (two tries), then it stays blocked.
                kind = "hcaptcha+shopx"
            elif shop:
                return done("blocked", f"{kind}: shopify contact form, solve not bought")
            if tn:
                return done("blocked", f"{kind}: tiendanube form, solve not bought")
        if not token and row.get("nobuy") and kind != "none" and not kind.endswith(("+v3", "+shopx")):
            # business-2 11-23 (Ben #business 09:39, solver $60/month): a retry of a row that failed for a
            # non-captcha reason never buys a solve; the lane marks those rows nobuy=1.
            return done("blocked", f"{kind}: retry row, solve not bought")
        if not token and not signup and not dry and kind != "none" and not kind.endswith("+v3"):
            # 11-23 (r40 Gem County): a solve was bought, then "no submit control found". Look first.
            try:
                pre = json.loads(b.eval(SUBMIT_CONTACT, timeout=8) or "{}")
            except (RuntimeError, TimeoutError, ValueError):
                pre = {"ok": True}
            if not pre.get("ok"):
                return done("blocked", f"{kind}: no submit control found, solve not bought")
        if not token and not dry and os.environ.get("DROVER_SOLVER_URL") and row.get("key", "").split("|")[0] not in os.environ.get("NOPAID_BRANDS", "").split(",") and kind in (("recaptcha", "hcaptcha") if signup else ("recaptcha", "hcaptcha", "turnstile", "captcha")):   # +hcaptcha on signups (Ben, ask a5d 2026-10-26; was reCAPTCHA-only a3s)
            token, why = paid_solve(b, row["url"], kind, cfg)
            if token is None:
                # The bought token's write hung because the callback submits
                # ASYNCHRONOUSLY (INJECT fires it on setTimeout), so the nav/alert
                # outlives the eval -- which is WHY the write never answered. Poll
                # for the late outcome instead of reading once: a callback that
                # navigated or confirmed is a real send and should count, not fall
                # to `unsure` (miscount that deflated the pass rate, Ben #unibrowse
                # 10-26). ⛔ No positive signal ⇒ stays `unsure` (may have sent),
                # NEVER `blocked` -- a re-run of a sent row is a second message.
                deadline = time.time() + 10
                while True:
                    after, navd = "", False
                    try:
                        after = b.eval(cfg["BODY"]) or ""
                        navd = bool(url_form) and (b.eval("location.href") or url_form) != url_form
                    except Exception:
                        pass
                    failed = bool(re.search(cfg["FAIL_TEXT"], after, re.I))
                    if not failed and re.search(cfg["OK_CONTACT"], after, re.I):
                        return done("submitted", f"{kind}+paid|callback|ok-text")
                    if navd and not failed:
                        return done("submitted", f"{kind}+paid|callback|navigated")
                    if time.time() >= deadline:
                        break
                    time.sleep(1.5)
                g = net_grade(b)
                # Measured 2026-11-05 (r48): every graded hang so far sent NO
                # request -- the token landed but the widget callback never
                # posted. Nothing went out, so pressing submit ourselves cannot
                # double-send; carry on to the normal submit path with the token.
                try:
                    landed = bool(g and g[1].startswith("net:no-request")
                                  and any(b.eval(TOKEN + f"({json.dumps(f)})", timeout=8) for *_, f in WIDGETS))
                except (RuntimeError, TimeoutError):
                    landed = False
                if not landed:
                    return done(*g) if g else done("unsure", f"{kind}: {why}")
                token, kind = True, kind + "+late"
            if not token and (why.startswith("no reCAPTCHA widget to solve")
                              or why == "no sitekey on the page"):
                # Score-only reCAPTCHA (v3): nothing to press or buy; the page
                # mints its own token when the form submits. Send it by hand and
                # let the page's reply score the row (live 2026-10-25: 17 of 32
                # rows were refused here without a press). "no sitekey on the
                # page" is the SAME case: v3's api.js sets CAPTCHA_PRESENT but
                # renders no widget and leaves data-sitekey empty, so there is
                # nothing to solve -- blocking here was calling a captcha
                # "present" when none was there to clear (Ben, #unibrowse
                # 2026-10-26; measured on atkinsar.gov, alton.nh.gov).
                kind += "+v3"
            elif not token:
                return done("blocked", f"{kind}: {why} — did not submit")
            else:
                kind += "+paid"
                # The challenge popup a pressed checkbox opened can still sit over
                # the form after the bought token lands (live 2026-10-25: five rows
                # "submit ... covered"). Escape does not close it (chunk y: ten
                # rows still covered); a person clicks the page beside it, which
                # lands on reCAPTCHA's full-page backdrop and dismisses it.
                for _ in range(2):
                    r = b.eval(CHALLENGE_RECT)
                    if not r:
                        break
                    left, top, cw, ch, vw, vh, dpr = r
                    x = random.uniform(20, left - 20) if left > 80 else random.uniform(left + cw + 20, vw - 20)
                    y = random.uniform(vh * 0.3, vh * 0.7)
                    hands.move_screen(round(hands.dx + x * dpr), round(hands.dy + y * dpr))
                    time.sleep(random.uniform(0.1, 0.3))
                    w.xdo("click", "1")
                    time.sleep(random.uniform(0.6, 1.2))
                else:
                    w.xdo("key", "Escape")
        if not token and not kind.endswith(("+v3", "+shopx")):
            served = b.eval("[...document.querySelectorAll(\"iframe[src*='bframe'],iframe[src*='hcaptcha.com'][src*='challenge']\")]"
                            ".some(f => { const r = f.getBoundingClientRect(); return r.top > -1000 && r.height > 100; })")
            return done("blocked", f"{kind}: " + ("challenge served — did not submit" if served
                                                  else "no token and nothing solved — did not submit"))
    if cfg.get("FEE_RX"):   # records lane: a payment step or fee quote is never paid and never submitted (Ben #business 11-29 17:48)
        try:
            cc = b.eval("!!document.querySelector('input[autocomplete^=cc-],input[name*=card i][name*=num i],iframe[src*=stripe],iframe[src*=paypal]')")
            fm = re.search(cfg["FEE_RX"], b.eval(cfg["BODY"]) or "", re.I)
            if cc or fm:
                return done("fee-declined", "card field" if cc else f"fee text: {fm.group(0)[:80]!r}")
        except (RuntimeError, TimeoutError):
            pass
    if dry:
        # Dry stops short of the press, so say whether the press could land: reach()
        # the submit control the way the press would, without clicking (11-23: action-bar forms filled but clipped the button).
        # SUBMIT_CONTACT marks the button; it ran only after this branch, so every contact
        # dry read "no element [data-ub-f='submit']" (12-05). Mark it, then run the message gate.
        ms = ""
        if not signup:
            try:
                b.eval(SUBMIT_CONTACT)
                m = json.loads(b.eval(MSG_LANDED) or "{}")
                ms = f", message {'ok ' + str(m.get('n')) + ' chars' if m.get('ok') else 'BAD: ' + str(m.get('why'))}"
            except Exception as e:
                ms = f", message check failed: {str(e)[:60]}"
        try:
            hands.reach("[data-ub-f='submit']"); sv = "reachable"
        except (RuntimeError, TimeoutError) as e:
            sv = f"unreachable: {str(e)[:80]}"
        return done("dry", f"{kind}: filled, not sent (submit {sv}{ms})")
    before = b.eval(cfg["BODY"]) or ""
    url0 = b.eval("location.href")
    # Signup discovery already marked the button inside the signup form itself.
    sub = {"ok": True, "label": found.get("label", "")} if signup else json.loads(b.eval(SUBMIT_CONTACT) or "{}")
    if not sub.get("ok"):
        return done("blocked", f"{kind}: no submit control found")
    if not signup:
        try:
            ml = json.loads(b.eval(MSG_LANDED) or "{}")
        except Exception as e:
            ml = {"ok": False, "why": f"check failed: {e}"}
        if not ml.get("ok"):
            return done("blocked", f"{kind}: not pressed, {ml.get('why')}")
    # A form with target=_blank (Mailchimp's embed code) posts into a NEW tab, which the
    # network watch never sees, so every such press graded net:no-request (signup lane
    # 11-20: 23 of 40 sampled no-request sites). Submit in this tab instead.
    b.eval("(() => { const f = document.querySelector(\"[data-ub-f='submit']\")?.closest('form');"
           " if (f && f.target && !/^_(self|top|parent)$/i.test(f.target)) f.target = '_self'; })()")
    if getattr(b, "net", None) is not None:
        b.net.clear()                               # grade only what the press sends
    try:
        if shop_native:
            # Write the bought token into the form itself (Shopify's widget textarea can sit
            # outside it), then submit natively on a timer so this eval returns before the
            # page navigates. Native submit fires no submit event, so Shopify's handler never runs.
            r = b.eval_main(SHOPIFY_NATIVE_SUBMIT, timeout=8)
            if not r or not json.loads(r).get("ok"):
                return done("blocked", f"{kind}: shopify native submit not possible ({r})")
        else:
            hands.click("[data-ub-f='submit']")
    except RuntimeError as e:
        # A cookie bar or a bottom-anchored chat widget (Intercom/Drift/Tawk)
        # can sit over a footer submit button, exactly as a newsletter popup
        # covers a footer field (memo eaf5c323). The field path above dismisses
        # that and retries; the submit path did not, so every such row logged
        # `blocked: submit control unreachable` (live 2026-10-26). ⛔ a4o-safe:
        # a "covered by"/"pointer would not land" error means the pointer never
        # landed, so the button was NOT pressed -- dismiss the coverer and retry
        # once sends nothing new. Any OTHER RuntimeError is a real block.
        sub_sel = "[data-ub-f='submit']"
        if "covered by" not in str(e) and "pointer would not land" not in str(e) and "could not scroll" not in str(e):
            return done("blocked", f"{kind}: submit control unreachable — {e}")
        hid = "" if "could not scroll" in str(e) else b.eval(DISMISS_OVERLAY + f"({json.dumps(sub_sel)})")
        hid = hid or b.eval(DISMISS_MODAL + f"({json.dumps(sub_sel)})")
        if not hid:
            return done("blocked", f"{kind}: submit control unreachable — {e}")
        time.sleep(random.uniform(0.4, 0.9))
        try:
            hands.click(sub_sel)
        except RuntimeError as e2:
            return done("blocked", f"{kind}: submit unreachable after dismissing {hid} — {e2}")
    # ⛔ From here the town may have the message. Anything that goes wrong is
    # `unsure`, never `error`: the lane sweeps `error` rows again, and a re-run
    # of a row that did send is a second message to a stranger. The marker on
    # stderr tells lane.py the same if this process dies past this point.
    print("PRESSED", file=sys.stderr, flush=True)
    # Poll up to ~12s for a definitive signal rather than one flat 5s read: an
    # AJAX form confirms, clears or navigates on its own clock, so a single early
    # read missed the late ones -- the "no confirmation" bucket that deflated the
    # pass rate (~85 rows, Ben #unibrowse 2026-10-26). ⛔ Only a POSITIVE signal
    # settles it `submitted`; a still-populated field under an unchanged body
    # stays `blocked`, so a genuine non-submit is never inflated into a false pass.
    s = sub.get("label", "")
    # cfg["BODY"] is document.body.innerText and carries NO input VALUES, so a form
    # that submits over AJAX and then clears or replaces its fields leaves
    # after == before though it sent. Ask the form itself (gone, or no longer our
    # text ⇒ sent; still our text ⇒ the press did nothing). Reclassifies only a
    # terminal row (no "|"-less note ⇒ never swept, never re-sent), so a wrong call
    # cannot cost a second message to a town.
    efield = ("(s => { const e = document.querySelector(s);"
              " return e ? ('v:' + (e.value || '')) : 'gone'; })("
              + json.dumps("[data-ub-f='email']") + ")")
    deadline, read_ok, after, url1 = time.time() + 12, False, before, url0
    while True:
        time.sleep(1.5)
        try:
            after, url1 = b.eval(cfg["BODY"]) or "", b.eval("location.href")
            read_ok = True
        except Exception:
            if time.time() < deadline:
                continue                                # mid-navigation: re-read
            break                                       # never readable in-window
        if kind.endswith("+shopx") and b.eval(SHOP_CHALLENGE):
            return done("blocked", "skip-shopify: hcaptcha challenge served after the press, nothing sent")
        bad = fail_rx.search(after)
        if bad and not fail_rx.search(before):          # only a NEW refusal counts
            return done("blocked", f"{kind}|{s}|rejected: {bad.group(0)!r}")
        if ok_rx.search(after) and not ok_rx.search(before):
            return done("submitted", f"{kind}|{s}|ok-text")
        if url1 != url0:                                # a real navigation
            return done("submitted", f"{kind}|{s}|navigated")
        try:
            st = b.eval(efield) or ""
        except Exception:
            st = "v:" + values["email"]
        if st == "gone":
            return done("submitted", f"{kind}|{s}|form-gone")
        if not st.startswith("v:" + values["email"]):
            return done("submitted", f"{kind}|{s}|fields-cleared")
        if time.time() >= deadline:
            break
    if not read_ok:
        g = net_grade(b)
        return done(*g) if g else done("unsure", f"{kind}: submit pressed, page unreadable after")
    # Weakest signal, and only after the full settle window so a transient mid-poll
    # redraw cannot trip it: innerText changed with no confirmation phrase or nav.
    if after != before:
        return done("submitted", f"{kind}|{s}|page-changed")
    if kind.endswith("+shopx") and b.eval(SHOP_CHALLENGE):
        return done("blocked", "skip-shopify: hcaptcha challenge served after the press, nothing sent")
    g = net_grade(b)
    if g:
        return done(g[0], f"{kind}|{s}|{g[1]}")
    if getattr(b, "net", None) is None:
        return done("blocked", f"{kind}|{s}|no confirmation")
    return done("unsure", f"{kind}|{s}|no confirmation, POST still in flight")
