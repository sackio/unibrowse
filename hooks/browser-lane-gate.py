#!/usr/bin/env python3
"""PreToolUse gate: only the unibrowse seat (and its threads) may call mcp__unibrowse__browser_*.

Ben, Slack #unibrowse 2026-12-05 10:58 EST: "I think we need to make it harder for agents
to open browsers on their own and use the old non-human mode because they hit captchaa and
stuff like that". He approved this hook as ask unibrowse/a0bc (10:59).

Every other seat gets a deny telling it to use drover human mode or DM unibrowse
(skill browser-lanes). A session with no ATC_SUBSCRIBER_ID (Ben at a plain terminal) is
let through. Any error inside this script also lets the call through, so a bug here can
never wedge the unibrowse seat itself.
"""
import json
import os
import sys

DENY = ("⛔ Browser tools are reserved for the unibrowse seat (Ben, #unibrowse 2026-12-05). "
        "Opening your own unibrowse tab is the non-human lane that trips captchas and "
        "Cloudflare. Use drover in human mode (skill: drover / browser-lanes), or DM "
        "`unibrowse` with the URL and what you need, and it will run it in human mode.")


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    tool = data.get("tool_name", "")
    if not tool.startswith("mcp__unibrowse__browser_"):
        return
    seat = os.environ.get("ATC_SUBSCRIBER_ID", "")
    if not seat or "unibrowse" in seat:
        return
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": DENY + f" (seat {seat}, tool {tool})"}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
