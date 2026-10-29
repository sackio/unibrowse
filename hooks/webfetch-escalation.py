#!/usr/bin/env python3
"""
Hook — when a WebFetch hits a bot wall, tell the seat to ESCALATE to a real
browser (drover / unibrowse) instead of concluding the page is unreachable.

WHY THIS EXISTS. Ben, Slack #unibrowse 2026-10-29, verbatim intent: whenever a
web address is fetched and anything walls it, the seat should immediately reach
for drover or unibrowse rather than giving up. A plain WebFetch of a
Cloudflare/Akamai/captcha-walled page comes back as a challenge page or a 403,
and a seat with no browser context reports "site unreachable" — the exact
dead-end this removes. Ask `unibrowse/a7f`+`a7g`, GO 2026-10-29.

THE DESIGN — three events on the WebFetch tool, because a wall shows up two ways:
  · PostToolUse         — the fetch SUCCEEDED (HTTP 200) but returned a challenge
                          page ("Just a moment", "verify you are human", ...).
  · PostToolUseFailure  — the fetch FAILED (403/429/503). A failed call never
                          fires PostToolUse (guide, from the hooks reference,
                          2026-10-29), so this second hook is load-bearing, not
                          redundant.
  · PreToolUse          — the URL's domain is on a known-walled denylist; cancel
                          the doomed fetch up front and point at drover.

⚠️ ON A 200 CHALLENGE PAGE THE RESULT IS THE SUMMARIZER MODEL'S PROSE, not raw
HTML (guide, 2026-10-29) — "Just a moment" may come back reworded. So the matcher
keys on a set of loose, challenge-specific phrases, not one exact string. Each
phrase is specific enough that an incidental mention in ordinary content is rare;
a false positive only adds a non-blocking suggestion line, never blocks anything.

⛔ POST/FAIL NEVER BLOCK. They emit `hookSpecificOutput.additionalContext` (the
field Claude actually reads back — plain stdout on exit 0 is NOT shown; guide +
settings schema) plus `systemMessage`. Only PreToolUse, for a denylisted domain,
uses `permissionDecision: "deny"` — and that is a redirect, not a prohibition.

⚠️ NOISE IS BOUNDED. One nudge per (session, domain), re-armed after RE_ARM_SECONDS.
A denylist DENY always fires (suppressing it would let the doomed fetch run).

⛔ FAIL TOWARD SILENCE on the advisory path, toward ALLOW on the deny path: any
exception is swallowed and we exit 0. A WebFetch must never fail because this
hook could not print a paragraph, and the denylist must never wedge fetching.

The event is passed as argv[1] (pre|post|fail) so the script never has to guess
the input field name across event types; it also reads hook_event_name from
stdin for the output echo.

DEBUG: set WEBFETCH_HOOK_DEBUG=1 to append every invocation (event, domain,
matched signal, a short result sample) to the log — used to measure, on the real
binary, which event fires and what the result text contains. Off by default.
"""

import json
import os
import re
import sys
import time

RE_ARM_SECONDS = 7200
MARKER_DIR = "/tmp/claude-webfetch-escalation"
DENYLIST_FILE = "/mnt/nas/data/code/unibrowse/hooks/webfetch-walled-domains.txt"
LOG_FILE = os.path.expanduser("~/.claude/webfetch-escalation.log")

# Challenge-page signatures. Deliberately specific: each one is strongly
# associated with a bot wall, so an incidental mention in page content is rare.
# "cloudflare" / "access denied" ALONE are too broad and are omitted on purpose.
WALL = re.compile(
    r"just a moment"
    r"|checking your browser before"
    r"|enable javascript and cookies"
    r"|verify (?:that )?you(?:'re| are) (?:a )?human"
    r"|are you a human"
    r"|i'm not a robot"
    r"|complete the security check"
    r"|cdn-cgi/challenge"
    r"|challenge-platform"
    r"|cf-chl-"
    r"|attention required[^\n]{0,40}cloudflare"
    r"|cloudflare[^\n]{0,40}attention required"
    r"|ddos protection by"
    r"|access to this page has been denied"
    r"|you don'?t have permission to access"
    r"|unusual traffic"
    r"|human-check"
    r"|captcha|turnstile|hcaptcha|recaptcha|px-captcha|perimeterx",
    re.I,
)

# Failure-path HTTP statuses that mean "blocked", not "broken".
HTTP_BLOCK = re.compile(
    r"\b(?:status(?:\s*code)?[:\s]*)?(?:403|429|503)\b"
    r"|forbidden"
    r"|too many requests"
    r"|temporarily unavailable",
    re.I,
)

ADVICE = """⚠️ THIS FETCH LOOKS WALLED (bot/Cloudflare/captcha), not unreachable. Do NOT conclude the page is down or give up — the content is behind a wall WebFetch can't pass, and this fleet has tools that can.

⭐ ESCALATE to a real browser:
  · `drover` skill — stealth branded Chrome with kept logins; beats Cloudflare/Akamai AI walls and the agent-detection that blocks plain fetches. The default for a walled or login-gated site.
  · unibrowse MCP `browser_navigate` + the `browser_*` tools — for interactive scraping where you want the rich toolset.

⭐ NAVIGATE LIKE A HUMAN on a walled site: open the homepage and click INTO the section, don't deep-link the final URL — a direct hit on a deep API/product URL is the most bot-like thing you can do. If a captcha renders, you can solve it yourself (see the captcha-relay skill); only an invisible/score challenge goes to the operator.

Skill: `drover`. If you hit this repeatedly on one host, the domain can be added to the denylist so the doomed fetch is skipped: /mnt/nas/data/code/unibrowse/hooks/webfetch-walled-domains.txt"""

DENY_REASON = (
    "This domain is known to wall plain fetches (bot/Cloudflare/captcha). A WebFetch "
    "will return a challenge page or a 403, not the content. Use the `drover` skill "
    "(stealth Chrome, kept logins) or unibrowse `browser_navigate` instead — and "
    "navigate like a human (homepage → into the section), not a deep link."
)


def log(event, domain, signal, sample):
    if os.environ.get("WEBFETCH_HOOK_DEBUG") != "1":
        return
    try:
        with open(LOG_FILE, "a") as fh:
            fh.write(json.dumps({
                "t": int(time.time()), "event": event, "domain": domain,
                "signal": signal, "sample": (sample or "")[:300],
            }) + "\n")
    except Exception:
        pass


def already_fired(session_id, domain):
    """One nudge per (session, domain). Marker-write failure means fire."""
    try:
        os.makedirs(MARKER_DIR, exist_ok=True)
        key = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{session_id or 'nosess'}__{domain or 'nodom'}")[:180]
        path = os.path.join(MARKER_DIR, key)
        now = time.time()
        if os.path.exists(path) and now - os.path.getmtime(path) < RE_ARM_SECONDS:
            return True
        with open(path, "w") as fh:
            fh.write(str(int(now)))
        return False
    except Exception:
        return False


def domain_of(payload):
    """Host from WebFetch tool_input.url, lowercased, www. stripped."""
    try:
        url = ""
        ti = payload.get("tool_input") or {}
        if isinstance(ti, dict):
            url = str(ti.get("url") or ti.get("prompt") or "")
        if not url:
            return ""
        m = re.search(r"https?://([^/\s]+)", url, re.I)
        host = (m.group(1) if m else "").lower().split(":")[0]
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def denylisted(domain):
    if not domain:
        return False
    try:
        with open(DENYLIST_FILE) as fh:
            for line in fh:
                e = line.strip().lower()
                if not e or e.startswith("#"):
                    continue
                if domain == e or domain.endswith("." + e):
                    return True
    except Exception:
        pass
    return False


def result_text(payload):
    """Flatten the result side of the event, bounded."""
    parts = []
    for key in ("tool_response", "tool_output", "error", "tool_error"):
        val = payload.get(key)
        if val is None:
            continue
        try:
            parts.append(val if isinstance(val, str) else json.dumps(val)[:200000])
        except Exception:
            pass
    return "\n".join(parts)[:400000]


def emit_advice(event):
    print(json.dumps({
        "systemMessage": ADVICE,
        "hookSpecificOutput": {"hookEventName": event, "additionalContext": ADVICE},
    }))


def main():
    mode = (sys.argv[1] if len(sys.argv) > 1 else "post").lower()
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return

    event = str(payload.get("hook_event_name") or {
        "pre": "PreToolUse", "post": "PostToolUse", "fail": "PostToolUseFailure",
    }.get(mode, "PostToolUse"))
    domain = domain_of(payload)

    if mode == "pre":
        if denylisted(domain):
            log(event, domain, "denylist", "")
            print(json.dumps({
                "hookSpecificOutput": {
                    "hookEventName": event,
                    "permissionDecision": "deny",
                    "permissionDecisionReason": DENY_REASON,
                },
            }))
        return

    # post / fail — scan the result for a wall signature.
    blob = result_text(payload)
    m = WALL.search(blob)
    if not m and mode == "fail":
        m = HTTP_BLOCK.search(blob)
    log(event, domain, (m.group(0) if m else None), blob)
    if not m:
        return
    if already_fired(str(payload.get("session_id") or ""), domain):
        return
    emit_advice(event)


try:
    main()
except Exception:
    pass
sys.exit(0)
