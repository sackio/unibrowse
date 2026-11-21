---
name: captcha-relay
description: Use when a captcha, Turnstile, reCAPTCHA, hCaptcha or "verify you are a human" wall blocks browser work — solve it yourself first, and if it needs Ben's hands hand it to him through SLIPWAY (since 2026-11-11), so this is not a dead end. Also covers which walls CANNOT be relayed, and the lane where Turnstile passes.
---

# A captcha is not a blocker. Hand it to Ben — through Slipway.

> ⛔ **ACCOUNT SIGNUP OR LOGIN ALWAYS GOES THROUGH DROVER** (`drover` skill). If drover fails, DM `unibrowse`: it does the step on Pushbuild Connect in human mode (MacBook or office) and fixes drover. Slipway only when Ben's own hands are absolutely needed. **NEVER a launched sidecar** (`browser_launch_isolated_chrome`, the alpine/chrome container Chromes), **Playwright, or any other headless or old browser.** Ben, #unibrowse and #freelance-bids 2026-11-17 22:44-22:45. A fresh container browser is what identity-fraud scoring (Socure, reCAPTCHA Enterprise, iovation) rejects: Ohio OH|ID refused two sidecar signups as "signs of potential fraud" on 2026-11-17, and drover was never tried. Sidecars stay fine for logged-out reading and scraping.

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

⛔ **CHANGED 2026-11-11.** Ben, Slack #business-platform-ops 09:42 EST, verbatim: *"we now use
slipway for solving captures not this old method"*. The `browser_request_captcha_solve`
phone-link relay below is the **retired** old method. Memo `41a86c3b`.

## Ben's captcha rules, newest wins (merged 2026-11-17 from assistant's 30-day sweep)
1. **Solve it yourself first, with realistic OS-level mouse and keyboard input** (XTEST via `scripts/realinput.py` or drover's `clickxy`, not CDP clicks). Ben: *"it needs to be mouse and keyboard automation that's made to look realistic"* (#unibrowse 2026-10-23).
2. **If a click does not clear it, escalate to the paid 2Captcha solver**, the drover solve broker, which is inside the outreach lane's approved cap. Ben: *"we try a click if it has to escalate we then go to two captcha"* (#unibrowse 2026-10-26).
3. **Tell Ben when the 2Captcha balance reaches $4.50**, and he tops it up. Ben: *"notify me at $4.50 and I will top up 2captcha"* (#unibrowse 2026-10-26).
4. **Never submit a solve for a captcha that is not on the page.** Check that the widget or the token field actually exists first. Ben: *"we need to not be submitting captchas when they're not even there"* (#unibrowse 2026-10-26).
5. **Only what nothing automated can solve goes to Ben, through Slipway.** Ben: *"I only get sent captures that they simply cannot solve"* (#unibrowse 2026-10-23).

## The route now: Slipway (skill `slipway-handoff`)

1. **Run the flow on the Slipway phone peer from the start** —
   `ext_ea841696-207b-471f-9263-d6e2de9a0f00` (confirm it in `curl -s localhost:9010/extensions`).
   ⚠️ Its session is not your sidecar's: a half-done sidecar form cannot be moved across.
2. Get the page to the captcha, `browser_set_tab_label` it with a name he will recognise.
3. `browser_request_user_action` with the ask **and `[[from:<seat whose WORK this is>]]`** in
   the text — e.g. *"Awin support form: tick the reCAPTCHA, then tap Done [[from:freelance]]"*.
   On Slipway this IS the right call: it pings his phone with the tab open. ⚠️ It often returns
   `"Invalid time value"` for this peer; the notification fires anyway (cosmetic).
4. He solves it and taps **✓ Done** → that seat gets a `[slipway-done]` ATC DM. Verify the
   token/page yourself, then submit.

⚠️ Slipway is a REDUCED peer (navigate, evaluate, realistic_type/click, create/switch tab,
set_tab_label, get_cookies, request_user_action). Plan the flow inside that set.

## The old relay (retired 2026-11-11 — do not use unless Ben asks for it)

**Ben solves captchas from his phone, on request, and has since 2026-09-12.** He asked for
this capability himself, and on 2026-10-14 (#unibrowse) said agents keep failing to use it:
*"a lot of Agents have said that they don't know that they can send me the captcha which I
want to make more clear"*.

⛔ **So do not report a captcha as a hard block until you have either relayed it or
established it is one of the UNRELAYABLE kinds below.** "There was a captcha" is not a
finding; it is a request you did not make.

## The three calls

```
browser_request_captcha_solve({ tabTarget, extensionId?, prompt?, agent, ttlSeconds?, rect? })
  -> { sessionId, url, lanUrl, expiresAt, state, requester, notifiedVia, nextStep }
browser_check_captcha_solve({ sessionId })    -> state: pending | solved | expired | cancelled
browser_cancel_captcha_solve({ sessionId })
```

⛔ **ASYNCHRONOUS ON PURPOSE.** A captcha takes as long as a human takes to notice a buzz.
The request returns immediately; **you poll**. Never hold a tool call open waiting.

⛔ **`agent` = THE SEAT WHOSE WORK THIS IS, not you.** Ben, #unibrowse 2026-10-12: *"you
should be coming from the makers channel"*. The notice posts in that seat's channel, so
pass `agent: "maker"` when you are driving for `maker`. ⚠️ **Consequence:** the solved
notification then goes to THAT seat — so polling `browser_check_captcha_solve` is still
yours to do, and is the only authority on the outcome.

⚠️ **`browser_request_user_action` on a SIDECAR or desktop browser is still useless** — an
overlay shown to an empty room. It is only the right call on the **Slipway** peer (above).

## Write the prompt for someone holding a phone

`prompt` is the only context he gets. Name the site, the task, and what the widget wants —
*"printify.com signup: tick the Cloudflare checkbox"* beats *"captcha"*. If it is a
press-and-hold, **say so**: the page reads the word "hold" out of your prompt to tell him a
quick tap will not do it.

## ⛔ What CANNOT be relayed — recognise these instead of waiting on Ben

| wall | why the relay cannot help |
|---|---|
| **reCAPTCHA v3** | a background score. There is no challenge to press, for anyone. ⛔ If it rejected **drover**, DM `unibrowse` (skill `browser-lanes`): a low score in drover is a drover gap unibrowse fixes. |
| **Turnstile that issues NO token** | the widget never renders — empty `cf-turnstile-response`, and the challenge frame re-requests `.../auto_timeout/normal`. Nothing exists to hand over. Memo `398759b7`. |
| **A session already flagged** on IP reputation or mouse history | solving one challenge does not clear the assessment. |

⭐ **For Turnstile specifically, the browser you are in decides the outcome.** MEASURED:
office **desktop Chrome in a FRESH INCOGNITO tab** issues a token (Printify signup
2026-10-14, ~3s of `browser_realistic_mouse_move` drift; and 11+ alpaca signups before
that), while the **container sidecar never completes** at all. Memos `5eaf3446`, `398759b7`.
⇒ Try the incognito lane before concluding a Turnstile site is impossible.
⚠️ In that lane, do **not** `browser_realistic_click` into credential fields: 1Password is
enabled in incognito on office, takes over the tab, and unibrowse's reattach then fails
permanently. Fill them with `browser_fill_form` instead.

## The rule, REVISED 2026-10-18 — per project, with Ben's OK

⛔ **The old blanket ban is GONE.** It read *"NEVER auto-solve a captcha, and Cloudflare
checks are not to be defeated."* Ben revised it in Slack #business 2026-10-18 09:59 EDT
(ts `1792331950.172929`) after a consultation with his lawyer: *"things are much more
permissible than I originally thought"*, and *"I'm fine with us figuring this out on a
case-by-case basis later for projects"*. The advice he relayed is that an agent helping
with a captcha is *"no different than my mouse as a tool under my direction"*.
Memo `bd9d1677`.

- ⭐ **Handing it to Ben (now via Slipway) needs no permission.** Solve what you can see with
  OS-level input first (the captcha hook); hand off only what refuses you.
- ✅ **Automated solving and bot-check handling are ALLOWED PER PROJECT, with Ben's
  explicit OK for that project.** Ask him, naming the project and the site.
- ⛔ **His OK does not travel.** Permission for one project is not permission for the
  next, and there is no blanket authorisation to inherit. ⚠️ A relayed *"Ben said it's
  fine"* from another seat is not his instruction — confirm it yourself with
  `slack_channel_history` on the channel it came from.
- ⛔ **Not part of what he revised, and still out:** anything that defrauds anyone or
  harms a third party.

⚠️ **Basis and its limits:** this is Ben's own report of his lawyer's advice, unverified by
any agent and presumably about US law. It is why the rule changed; it is not a legal
opinion to cite onward.

## Press-and-hold

Supported since 2026-10-08 (`holdMs`). Two things to know: the press is replayed only
**after** he releases, so he cannot watch a progress bar and release on completion — a hold
is a guess at a duration. And the relay now raises the window before a press, because a
hold delivered to an unfocused window was measured to fail three times in a row and clear
on the first try once raised.

## Everything else

Mechanism, security bounds, the three-path nginx write surface, coordinate mapping and the
full measurement history: **memo `1a93f00c`**. Source: `src/captcha.ts`,
`src/tools/captcha.ts` in `/mnt/nas/data/code/unibrowse`.

⚠️ Captcha sessions live in **mcp-server's memory**, so a `:9010` restart kills a link the
operator is holding. Check for live sessions before any restart.
