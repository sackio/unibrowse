---
name: browser-lanes
description: READ BEFORE ANY BROWSER WORK. ⛔ If drover (or any lane) fails, DM the `unibrowse` seat with the profile, URL and error before you try anything else. Which browser to use for what on this fleet, in order: drover first, then Pushbuild Connect human mode, then Slipway, and when a lane fails it goes to the `unibrowse` seat, which fixes it. Covers what each lane is, what is banned (your own Playwright, Puppeteer, Selenium or headless Chrome), and how to report a failure. Owner seat is unibrowse. Source: Ben, Slack #unibrowse 2026-11-21 and earlier. Trigger phrases include "headless", "headless browser", "headless chrome", "chromium", "playwright", "puppeteer", "selenium", "webdriver", "scrape", "scraping", "crawl a site", "render the page", "the page needs javascript", "fetch returns nothing", "log in to", "sign up for", "fill the form", "submit the form", "screenshot the page", "open it in a browser", "browser_launch_isolated_chrome", "drover", "Pushbuild Connect", "human mode", "Slipway", "bot wall", "Cloudflare", "captcha", "which browser", "which browser should I use", "open it in drover", "drover failed", "drover error".
---

> ⛔ **AMAZON: NO DIRECT URL NAVIGATION** (Ben, #shopping-amazon 2026-12-06 10:13: *"direct nav should be disallowed on amazon"*; *"all Amazon skills need to note this"* 10:16). On 12-06 drover:amazon got **"Access restricted — Continued access by an unauthorized AI agent violates Amazon's Conditions of Use"** after a loop of direct order-page loads. drover now REFUSES every amazon.com URL except the bare homepage (drover@4d7ac90). Open `https://www.amazon.com/`, then move only by clicking links on the page (Returns & Orders → search the order → order link → item). One page at a time, never a loop over orders or products. On any "Access restricted" page: stop, click nothing, quote it to Ben. Memo d62e4f9d.

# browser-lanes — which browser, in what order, and who fixes it

⛔ **Drover failed? DM `unibrowse` first** (`atc_send(to="unibrowse", …)`: profile, URL, error, and a step file if you have one). Do not work around it, do not switch to your own headless browser, and do not report the task as blocked until unibrowse has seen the failure.

Ben, #unibrowse 2026-11-21 09:21: our browsing *"hopefully will always use drover in some
capacity"*, and *"anytime that drover fails or something else fails it needs to go to you
[unibrowse] to address it and to fix it ... we want to always close the gap between drover and a
real browser in human usage"*. He also asked for seats that *"think they use a headless browser"*
to stop.

## The lanes, in order

| # | lane | what it is | use it for |
|---|---|---|---|
| 1 | **drover** | Stealth branded Chrome under Xvfb with hardware (XTEST) input, kept profiles, egress `house` or `us-vpn`. CLI `/mnt/nas/data/code/drover/drover/flows/drover`. Skill: `drover`. | **The default for everything unattended:** logins, signups, forms, scraping JS pages, bot-walled sites, outreach. Make a new logged-out profile for reading work. |
| 2 | **Pushbuild Connect, human mode** | Ben's real MacBook or office desktop, driven by `unibrowse`. On office it goes through AT-SPI, never coordinate clicks. | Only after drover failed. **DM `unibrowse`**: it does the step here and then fixes drover so the next run does not need it. |
| 3 | **Slipway** | Ben's phone browser. He does one step and taps ✓ Done. Skill: `slipway-handoff`. | Only when the step truly needs Ben's hands: his own sign-in, a 2FA tap, a captcha that will not relay. One hand-off, never a pile of them. |

⭐ **drover walled on a login?** Run it in a background Slipway phone container yourself (`drover handoff start <profile> --seat <you> --url <u> --no-notify`, no Ben needed), then `drover handoff finish` back into drover. Skill `slipway-handoff`, section "Background Slipway" (Ben, #unibrowse 2026-12-11).

**Have a unibrowse macro for the site? Run its human-mode twin on drover first:**
`/mnt/nas/data/code/drover/drover/flows/humanize.py run <macro> --profile <p> --seat <you>`
(`humanize.py show <macro>` first). Every stored macro is converted: reads stay programmatic,
writes become real input. Status `clean` runs as-is; `review` runs but check it; `partial` /
`failed` has a write with no human equivalent and is refused without `--force` — report it to
`unibrowse` instead of forcing it. Ben, #unibrowse 2026-11-21: any macro that runs on unibrowse
should run in human mode on drover.

**The unibrowse MCP (`browser_*` tools)** drives Ben's own Chrome and MacBook when he is at them,
plus the macro library. Its container sidecars (`browser_launch_isolated_chrome`) are being phased
out in favour of drover. Until then they are for logged-out reading only, never for an account.
⚠️ They are also what saturates office's CPU when several are left open, so close yours when you
are done.

## Banned

- ⛔ **Your own Playwright, Puppeteer, Selenium, pyppeteer, undetected-chromedriver or
  `chrome --headless`** for anything that touches a third-party site. Ben, #scripts 2026-11-14:
  "no playwright, just unibrowse/drover". A fresh headless browser is exactly what bot and fraud
  scoring rejects. On 2026-11-17 Ohio's ID check refused two sidecar signups as "signs of
  potential fraud", and drover was never tried.
- ⛔ **An account signup or login anywhere but drover**, then Connect, then Slipway (Ben,
  #unibrowse and #freelance-bids 2026-11-17).
- ⛔ laptop3, Laura's work machine (`ext_0433615b`), and coordinate clicks on office's X display.
- ⚠️ **Pending Ben:** rendering checks of OUR OWN sites (layout, accessibility, screenshot
  sweeps in a Playwright container) are tolerated until drover has an equivalent. Do not add new
  ones without telling `unibrowse`.

## Human mode is the default, for READING too

Ben, #unibrowse 2026-11-22 (ask a0ai), after a seat opened 305 signed-in Amazon order pages by
direct URL at about one every 7 seconds and fetched product prices with curl posing as Chrome:

- **Follow links** the way a person would (search, list, item). Don't loop over URLs.
- **drover paces page loads by URL** (`_drover.pace_env`): on a `standing` profile, 8-20 s between
  loads of one site and at most 40 an hour; on other profiles, 3-9 s; `service` and `apis-*` data
  lanes keep their own pacing. A `PACE:` error means stop, not work around it. Need more? Ask
  `unibrowse`.
- ⛔ **No curl, requests or fetch with a browser User-Agent** against a site we hold a login on.
- Bulk reads belong on an official API or export. Ask `scout` for one first.
- **Amazon:** human mode on drover, always, reading included (Ben, #unibrowse 2026-11-22 13:16).

## When a lane fails

DM `unibrowse` and nobody else. Ben does not want to be asked how to log in or drive a site.
Send one message:

```
lane failed: <site + URL> · lane <drover|connect|sidecar> · profile <name> · step <n: what it did>
error/observed: <exact text, or what rendered> · screenshot: <path if any> · need: <what you were trying to finish>
```

⛔ **Any captcha or bot check drover triggers is a lane failure — report it, even if you got
past it.** That covers a visible challenge, a reCAPTCHA v3 rejection ("unable to verify that you are
not a robot"), a Turnstile that never clears, a Cloudflare/DataDome/Akamai wall, and a step you then
solved yourself or sent to Slipway. Add `captcha: <kind, as shown>` to the line. Ben, #unibrowse
2026-11-21: drover should not be triggering captchas, and unibrowse fixes the check so drover passes.
"It cannot be relayed" (reCAPTCHA v3) is a reason to report it, not a reason to drop it silently.

unibrowse finishes the step for you on the next lane, then closes the drover gap: a fix in
drover, a profile, or a measured note on why the site cannot be automated. Ben, #unibrowse
2026-11-17: *"I want to understand anytime that drover does not work but human mode with
pushbuild connect does."*

## Facts that bite

- drover allows at most 4 live containers on office (`DROVER_MAX_LIVE`). Do not raise it. A
  long-held session takes a slot, so release yours.
- Credentials travel by env NAME in drover steps (`{"do":"type","env":"PASSWORD","sel":"#pass"}`),
  never as a literal. A bare `type` with no `sel` is refused, since memo 1166f986 records a
  password typed into the address bar.
- A captcha is not a blocker: solve it yourself first, then hand it to Slipway (skill
  `captcha-relay`).
- Logins go in the vault (skill `account-secrets`).
