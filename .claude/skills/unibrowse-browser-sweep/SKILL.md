---
name: unibrowse-browser-sweep
description: Standing sweep run by the unibrowse seat every couple of hours - read active Slack channels for anything that involves the browser, logins or warm sessions, make sure what Ben asked got done, audit outreach form submissions for blocks, and report pending, in place and done. Owner seat is unibrowse. Source: Ben, Slack, Oct-Nov 2026. Trigger phrases include: "sweep slack for browser stuff", "what's pending on browser automation", "who is asking about logging in", "what is being blocked and why", "audit the submissions", "loose ends on drover and slipway", "who has a warm google login", "check on the warm sessions", "standing check", "browser situational awareness".
---

# unibrowse-browser-sweep

The unibrowse seat owns everything browser related. Seats should not be asking Ben how to log in or drive a site; they come to unibrowse.

## Procedure
Since 2026-11-21 (Ben, ask a0aa) the search is a script with no model in it: `scripts/slack-browser-sweep.py`, run by office cron `53 */3 * * *`. It searches one term per call (Slack's index does not take `OR`), keeps only hits since its last run that need unibrowse, DMs those to `unibrowse` as "slack-browser-sweep: N hit(s) to triage", and posts the receipt itself. A run with nothing kept sends nothing. The old ATC schedule `slack-browser-sweep` is paused. Preview with `scripts/slack-browser-sweep.py --dry --hours N`.
1. When that DM arrives, triage only the listed hits. Do not search Slack again unless a hit needs its surrounding thread.
2. Decide who handles each hit, in Ben's lane order (#unibrowse 2026-11-17): **drover** first; if drover fails, unibrowse works out why. Then **Pushbuild Connect** on the MacBook, or on office (⚠️ an agent terminal shares office's screen, so use AT-SPI, never coordinate clicks). **Never laptop3.** **Slipway** only when it truly needs Ben's hands. DM the asking seat directly. Do not broadcast: ATC bars it, so DM only the seats that must act.
3. Warm sessions: do not re-check them by hand. The drover keepwarm cron and `unibrowse-login-watch` already alert. Act only on a new alert, and re-verify by rendered content before paging Ben (see `warm-login-sessions`).
4. Outreach audit, when a hit concerns submissions: count submitted / blocked / no-form from `business/outreach/data/drover-signups-done.tsv`. A site with no form is not a failure. Propose fixes to the owning seat.
5. Anything Ben asked for that is stalled: DM the owning seat. Post to Ben (#unibrowse) only for what needs him, in one message, naming the exact credential or tap.
6. Each time a seat or Ben had to ask about a login is a centralization gap. Fix it, or record it as a promise.
7. The script posts the receipt. Post it by hand only after a manual sweep: `POST http://192.168.1.168:3030/sweeps/unibrowse/slack-browser-sweep/done {"by":"unibrowse","summary":"<one line>"}`. A missing receipt within 240 min counts as a MISS in Ben's digest.

## Ben's rules
- "I want you to do a sweep every couple hours of active slack channels seeing if there's anything in there that involves you in the browser" (#unibrowse 2026-10-28)
- "you need to get a handle on all the times that these agents or threads are asking me about logged in accounts and how to access stuff it really should be going to you" (#unibrowse 2026-10-28)
- "there should be an ongoing standing check of what kind of submissions are going through or not and proposing fixes" (#unibrowse 2026-10-31)
- "I need you to continue sweeping all of slack and seeing every time people are talking about browsers or logging in things need to be centralized" (#unibrowse 2026-11-01)
- "when there's no form on the site that shouldn't count against us" (#unibrowse 2026-10-26)
- "we bar global broadcasts find another way and inform the active ones" (#unibrowse 2026-10-28)
- "I want to understand anytime that drover does not work but human mode with pushbuilt connect does" (#unibrowse 2026-11-17)

## Related skills
- unibrowse-heal
- slipway-handoff
- captcha-relay
- human-mode-lanes
- drover
- warm-login-sessions
