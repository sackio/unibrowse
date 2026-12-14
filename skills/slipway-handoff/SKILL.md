---
name: slipway-handoff
description: Hand a browser task to Ben's phone when it needs HIS real hands or identity, then get the signal back automatically. You (a fleet seat) drive the setup on the Slipway phone browser, Slipway pings Ben's phone with the tab already open, he finishes the one human step and taps the green ✓ Done bar, and you receive a `[slipway-done]` ATC DM and pick up from there. Use when an automated/stealth flow hits a wall only a human can clear while signed in as Ben: an OAuth consent/"Agree", a login Ben must perform himself, a 2FA/step-up prompt, a CAPTCHA that can't be relayed, accepting terms, or any "I need you to click this as yourself" moment. Trigger phrases "open X in Slipway", "open it in slipway", "put it on my phone", "have Ben do it on Slipway", "hand this to his phone", "I'll drive, you tap Done", "slipway hand-off", "needs his hands", "he has to sign in himself", "OAuth agree on his phone", "done button loop". Built + proven 2026-10-30 (Gixen↔eBay link). Requires Slipway APK v0.6.0+ (the Done bar).
---

# slipway-handoff — drive the setup, Ben taps Done, you get the signal

## ⛔ Slipway is the LAST lane, not the first (Ben, #unibrowse 2026-11-17)

Ben, verbatim: *"if it's just checking a box or signing on my behalf or something and I've approved
it they should be using ideally drover and if drover doesn't work you should work to figure out why
it's not working but the fallback is then push build connect on office or MacBook"*. He also said
seats are pushing too much to Slipway, and that he would prefer seats did NOT use laptop3.

If Ben has already approved the step (a checkbox, a sign-in, terms, signing for him), go in this order:
1. **drover** (skill `drover`). If it fails, DM `unibrowse` with the failure. Fixing drover is that seat's job.
2. **Pushbuild Connect human-mode**, using the **MacBook** (`YZAnaBVzFrCq-_He`) or **office**
   (`oCOVZjHhBETmM_TI`). `scripts/connect-call.py` is in the unibrowse repo. ⛔ Not laptop3.
   ⚠️ On office, an agent's terminal shares the screen with the browser, so try the MacBook first.
   ⭐ **When Connect works where drover failed, DM `unibrowse`** with the site, the step, and drover's
   error or screenshot path. Ben wants every one of these: the goal is for drover to take this work over.
3. **Slipway**, ONLY when the step truly needs Ben's own hands: a challenge only he can solve, a
   2FA on his device, or a login he has to do himself.

⭐ **Need Ben to REVIEW a page** (overflow, spacing, color, alignment, drawings, comments)? Call `browser_request_review({url, request, agent})`. You get a `[slipway-review]` DM with each mark (selector, rect, comment) and a full-page screenshot with the marks drawn (Ben approved this line, ask unibrowse/ac1, 2026-12-14).

## ⭐ Background Slipway — no notification, no Ben (Ben, #unibrowse 2026-12-11)

Ben, #unibrowse 2026-12-11 09:48, verbatim: *"it should be pretty seamless for you guys to use
slipway on my phone often times not even requiring me doesn't even bother me when you use it it's
all in the background to get sessions going and then transfer them to drover or whatever"*.

Seats may use a Slipway phone container IN THE BACKGROUND, without notifying Ben:

1. `drover handoff start <profile> --seat <you> --url <u> --no-notify`
2. Drive the isolated container yourself with the unibrowse `browser_*` tools, using the
   `extensionId` from the start output.
3. Type secrets from a script via `sm.mcp(...)` so the value never enters your context.
4. `drover handoff finish <profile> --seat <you>` transfers the session back into drover.

Measured 2026-12-11 by `unibrowse`: claude.ai's hCaptcha passed invisibly in the phone container
while drover's magic-link page hung on "Loading…"; `pushbuild` and `agents` were signed in this way
and Ben was never touched. An Amazon password step-up for family@sack.io also cleared this way,
after drover's keystrokes could not reach the field (drover window `hasFocus` false).

⛔ Notify Ben (drop `--no-notify`) only when his own hands are truly needed, and fill in everything
else yourself first. Do not make him type an email you could type.

## Ben's Slipway rules, newest wins (merged 2026-11-17 from assistant's 30-day sweep)
- **Lane order (newest, #unibrowse 2026-11-17 10:55-10:56):** drover first, then Pushbuild Connect human mode, and Slipway only when it truly needs him. Tell him every time drover fails and Connect works. See the section above.
- **It replaces the old captcha links.** Ben: *"make sure that this replaces any other captcha requests that would have come to me the old system"* (#unibrowse-slipway 2026-11-04). ⛔ Never use `browser_request_captcha_solve` links.
- **Isolated profiles, no leakage.** Ben: *"we should be able to open slipway tabs in isolated profiles so that we're not getting leakage"* (#unibrowse-slipway 2026-11-04). Use the isolated container path (pass `agent`), not `shared:true`, unless the task needs his own signed-in phone session.
- **Session teleport is wanted.** Ben: *"I like the idea of session teleporting from slipway and into slip away and back for things like solving captchas"* (#unibrowse-slipway 2026-11-04). See "Moving a session between the phone, drover and unibrowse" below.
- **The loop:** a notification, the tab already open, he taps Done, and you get the DM. Ben: *"notification → tab already open → I click done and you get it"* (#unibrowse 2026-10-30). He never hunts for the tab.

## ⛔ "Open X in Slipway" — what Ben means (Ben, 2026-11-05)

It means **the Slipway browser APP on his Android phone**, with the page open and him
signed in, so he and you can both work in that tab. It does **NOT** mean:
- `browser_open_slipway` — despite the name, that is the old remote-drive LINK for a
  desktop browser (a screenshot page). Ben retired it for hand-offs. Sending it makes him
  say "that's not slipway" (measured: #business-ads 2026-11-05).
- the captcha relay link (`browser_request_captcha_solve`) — also retired for him.

**The right calls:**
1. Find the phone peer: `curl -s localhost:9010/extensions` → the `connected` entry with
   `profileName: "slipway-phone"`. Absent ⇒ his phone is off home Wi-Fi/VPN (the socket is
   LAN-only); tell him "open Slipway with the VPN on", don't fall back to another browser.
2. **Needs his signed-in session** (Google, Ads, banks): open the page in a desktop browser
   that IS signed in as the right account (e.g. his MacBook Chrome `ext_b39cdd9f`, or a
   drover profile), then `browser_solve_on_phone({extensionId, tabTarget, request, agent})`.
   That copies cookies + storage into a sealed container on the phone and notifies him.
   ⚠️ Google may still ask him to confirm; it blocks password sign-in inside WebViews, so
   copying the session beats asking him to sign in there.
3. **Doesn't need his session:** `browser_create_tab` on the phone peer. Default is an
   ISOLATED container (pass `agent`, use the returned `extensionId`); `shared:true` opens it
   in his own Slipway profile instead.
4. Then `browser_request_user_action` with `[[from:<your-seat>]]` when his hands are needed;
   the `[slipway-done]` DM comes back to you.

**The problem this solves:** some browser steps cannot be automated, not because
of a selector but because they require Ben's *real human action while signed in as
himself* — an OAuth "Agree", a fresh login, a 2FA/step-up code on his device, a
CAPTCHA, accepting terms. Stealth automation (drover) that tries to *be* him on
these often errors (the trigger case: eBay's `prompt=login` OAuth threw a server
error under automation but worked instantly when Ben did the sign-in himself).

**The pattern:** you do everything up to the human step on the Slipway phone
browser, hand the exact tab to Ben with a notification, he does the one thing and
taps **✓ Done**, and the app messages you back out-of-band. He never has to find
the tab, type a URL, or tell you he's finished — the loop closes itself.

## The Slipway peer

Slipway is an Android WebView browser (the super-agent `:slipway` module) that
joins the fleet `mcp-server` on **:9010 as an ordinary peer**, so you drive it with
the same `browser_*` tools as any browser.

- Peer identity: `ext_ea841696-207b-471f-9263-d6e2de9a0f00` (device SM-F976U,
  profile `slipway-phone`). ⚠️ **An extension label is not identity** —
  `curl -s localhost:9010/extensions` and confirm this id is the one present
  before you drive it, so you don't drive someone else's browser.
- ⛔ **It is a REDUCED peer.** Working handlers: `navigate`, `evaluate`,
  `realistic_type`, `realistic_click`, `create_tab`, `switch_tab`,
  `set_tab_label`, `get_cookies`, `request_user_action`. Assume the rich
  unibrowse tool/macro set is NOT there.
- ⛔ **Protocol limits (measured):** there is **no peer→server event channel** and
  a **30s per-request socket timeout**. The peer only ever sends a
  `messageResponse`. So the Done signal cannot ride the drive socket — it comes
  back through ATC instead (below). A reg/login session does **not** reliably
  persist between separate drive runs; finish a flow in one go where you can.

## The flow

1. **Set the tab up.** Create/navigate the tab on the Slipway peer and fill
   everything you can — get Ben to the exact screen where only his action remains
   (the signed-in OAuth consent page, the login card, the terms dialog). Use
   `browser_set_tab_label` to give it a human name he'll recognise in the app.

2. **Hand it off** with `browser_request_user_action`, and **put a
   `[[from:<your-seat>]]` token in the request text** — e.g.
   `"Sign in as <account> and tap Agree to link eBay  [[from:unibrowse]]"`. That
   token is how the Done signal gets routed back to *you*; with no token it
   defaults to the `unibrowse` seat.
   - This **stamps the tab pending** and **fires a notification to Ben's phone**.
   - ⚠️ **Known quirk — do not treat it as failure:** the mcp-server tool often
     returns `"Invalid time value"` for the Slipway peer (it's built to block for
     an in-band completion the reduced peer can't send, and mis-formats a date).
     **The notification + pending-stamp fire anyway.** Proceed and wait for the
     ATC DM; the tool error is cosmetic. (Deferred server fix: tolerate the peer's
     response shape and return right after `{notified:true}` — needs a guarded
     :9010 restart, so it's pending, not done.)

3. **Ben does the one step and taps ✓ Done.** The green Done bar at the top of the
   tab (Slipway v0.6.0+) POSTs **out-of-band to the ATC broker** —
   `POST http://192.168.1.168:3030/messages`, `durable:true` — with content like
   `[slipway-done] Ben finished on Slipway — <request>  (tab N · host)`, addressed
   to the seat from the `[[from:]]` token. It then clears the pending stamp and
   cancels the phone notification.

4. **You receive `[slipway-done]` as an ATC DM** and continue — verify the result
   on the tab (`get_cookies` / a read), then carry on with the task.

## Moving a session between the phone, drover and unibrowse (Ben, 2026-11-07)

Ben often starts on his phone and needs the session to continue in drover or a unibrowse
browser, or the reverse. One command, any direction (office):

```
/mnt/nas/data/code/unibrowse/scripts/session-move --url <site page> --from <end> --to <end>
#   ends: phone | ext:<extensionId>[@tab] | drover:<profile>
```

- Moves every cookie for the site (HttpOnly included) plus the source tab's
  localStorage/sessionStorage. The SOURCE must already have a tab open on the site.
- Values never reach stdout or your context; it prints names and counts plus a page
  readout of the target.
- Measured 2026-11-07 on a test site: phone↔drover, drover↔desktop, drover→drover, and a
  phone session still present in a later, separate drover run. Not yet run on a real
  login.
- `--to phone` writes into Ben's OWN Slipway profile (needs Slipway 0.11.14+). For a
  throwaway phone copy, use browser_solve_on_phone (an isolated container) instead.

## Rules

- ⛔ **Never restart mcp-server on :9010 to "fix" a Slipway hiccup** — it's shared
  LAN-wide; every seat's browser work dies with it. Heads-up zone `sessions` and
  run `scripts/unibrowse-restart-guard.sh` first, and only for a real need.
- ⛔ The notification interrupts a real person on his real phone. Hand off a tab
  **only when the task genuinely needs his hands**, and only when he's expecting
  it or has asked for this. Don't queue up a pile of Done-bar taps.
- ⚠️ If the Done DM doesn't come back, it's almost always that the APK predates
  v0.6.0 (no Done bar) or the `[[from:]]` seat was wrong. Confirm the token and
  the installed version before re-driving; don't spam `request_user_action`.
- Credential/cookie **values** stay in your own tool-call context (reading via
  `get_cookies`/`evaluate` is the designed path). Never propagate them to Slack,
  memo, a commit, or another seat.

## Deeper protocol facts

The peer handler set, the `request_user_action` → pending/returnSeat wiring, and
the ATC POST shape live in the super-agent `:slipway` module
(`HereTabs.kt`, `SlipwayActivity.kt`). The `[[from:seat]]` regex, `DEFAULT_RETURN_SEAT
= "unibrowse"`, and the `ATC_MESSAGES_URL` constant are there. Proven end-to-end
2026-10-30 (Gixen `pushbuildsnipe` ↔ eBay OAuth link: I drove the Gixen reg, handed
the eBay-Agree tab to Ben, he tapped Done, I got the signal and verified the link).
