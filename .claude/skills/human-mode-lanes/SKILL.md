---
name: human-mode-lanes
description: >-
  How Drover runs form, signup and posting lanes so they pass bot detection: human mode for everything, a fresh healthy VPN exit, treating unconfirmed submits as bugs, retrying freely, converting programmatic macros to human-mode ones. Owner seat: drover (with business.outreach and unibrowse). Source: Ben, Slack, Oct-Nov 2026.
  Use when building, running or debugging a form or posting lane.
  Trigger phrases include: "drover form lane", "human mode", "submit contact forms", "captcha failing", "VPN exit flagged", "convert macro to human", "post on forums", "no confirmation after submit", "rotate VPN exit", "drover outreach lane".
---

# Human-mode lanes (Drover)

Lanes that fill forms, sign up or post to outside sites must look like a person. Drover owns the browser; business.outreach owns the lists. Authoritative docs: `/mnt/nas/data/code/drover/docs/HUMAN_MODE.md`.

## Procedure
1. Run the lane in human mode (realistic mouse, scroll and typing). Read programmatically if you like; write in human mode.
2. Lease a fresh VPN exit (skill `vpn-proxy`) and rotate it every few rows. The existing runner is `/mnt/nas/data/code/business/outreach/bin/human_lane.py`.
3. Before spending many tries on an exit, check its health. Keep VPN logic generic: NordVPN, Mullvad, residential proxies.
4. After each submit, confirm success (page change, network response, or the confirmation email). If you cannot confirm, count it as a bug and sniff the network to find the signal.
5. Fix errors that are ours. Retry anything unsure; a duplicate send is fine.
6. Convert old programmatic unibrowse macros into human-mode Drover macros. Keep both versions and save the human one.
7. Captchas: solve first. If the wall needs Ben, use `captcha-relay` and `slipway-handoff`. Slipway is the last lane.
8. For outreach lanes, do not save logs or profiles; it is better without them.
9. Count results with `/mnt/nas/data/code/business/outreach/bin/human_tally.py` and `submission_audit.py`.

## Ben's rules
- ⛔ "you need to use human mode for everything" (#business-outreach 2026-10-23).
- Posting anywhere: "anytime it's posting anywhere it needs to use human mode" (#business-outreach 2026-10-31).
- Go slow: "going slow enough to not trigger bot detection" (#business-outreach 2026-11-02).
- Posts "pass human mode tests and then they're authorized to post" (#business-outreach 2026-11-17).
- Unconfirmed submit: "we need to consider that a bug when we can't confirm" (#unibrowse-v2 2026-11-05).
- Double sends are fine: "I don't care about sending a second one" (#unibrowse-v2 2026-11-04).
- Keep fixing errors: "the errors are in our control" (#unibrowse-v2 2026-11-04). Captcha pass rate has a limit.
- Check exit health: "check the health of these VPN exits quickly" (#unibrowse-v2 2026-10-24).
- Do not lose stealth: "make sure our macros don't lose our stealthiness" (#unibrowse-v2 2026-11-01).
- Cool off when blocked: "let's just cool it a little and see what happens" (#business-outreach 2026-10-31).
- ⛔ Standing rule: human mode always. Ben: "drover always use human mode ... human mode really needs to rule the day" (#unibrowse 2026-10-31). Drover's own human mode must not break or get blocked: "drover should have its own human mode which does not have issues and it's not blocked by anything" (#unibrowse 2026-11-15).
- No deep-link direct hits: "crawl into things realistically" (#unibrowse 2026-10-31). Arrive the way a person would, by navigating links, scrolling, moving the mouse and typing "with potential mistakes and not perfect intentionality" (same day). ⚠️ Typed mistakes stay OFF in credential, address and quantity fields: a corrected typo there is a real error.
- Reading is human-paced too (#unibrowse 2026-11-22, ask a0ai): follow links, no loops over URLs, no curl posing as a browser on a site we're signed into. drover enforces the gaps and, on `standing` profiles, 40 page loads by URL per site per hour. Amazon's [removed per Ben's directive] (2026-11-22) is not a stop: drive Amazon in human mode on drover, always, and tell Ben if you see it (#unibrowse 2026-11-22 13:16 and 13:19). On any other site, such a notice is Ben's call: tell Ben.
- Read programmatically, act in human mode: "programmatic to read things and human mode to do things, keeping our stealthiness" (#unibrowse 2026-11-01).
- Egress: "only the outreach tasks should use iproyal, all other non-house stuff (I.e. alpaca) should use nordvpn" (#unibrowse 2026-10-27). Our own warm accounts stay on the house IP (the drover skill).
- Fingerprint: "emulate what looks like a real GPU without a real GPU" (#unibrowse 2026-10-31).
- Torrent lane only: "use double VPN tunnel Nord and mullvad" (#unibrowse-torrent 2026-11-07). This is not a rule for form lanes.
- Newer rule wins: Ben's earlier "use Slipway for captchas" (#business-platform-ops 2026-11-11) is the current route, not the old relay.

## Related skills
- `vpn-proxy`
- `captcha-relay`
- `slipway-handoff`
- `/mnt/nas/data/code/business/.claude/skills/signup-harvest`
- `human-voice`
