#!/usr/bin/env python3
"""Zero-LLM Slack sweep for browser/login work (skill unibrowse-browser-sweep, Ben #unibrowse 10-28).

Searches Slack for browser/login terms since the last run, keeps only hits that need the unibrowse
seat (anything Ben or Laura said with a term; an agent post only when it names a browser lane AND
carries an ask/failure cue), DMs those to the `unibrowse` seat, and posts the sweep receipt.
A run with no kept hits sends no DM, so no model turn is spent.

  slack-browser-sweep.py            normal run (office cron, every 3h at :53)
  slack-browser-sweep.py --dry      print what it would DM; no DM, no receipt, state untouched
  slack-browser-sweep.py --hours N  first-run / override lookback (default: since last run, else 3h)

The Slack USER token (search.messages refuses bot tokens) lives only in the bridge env on server4;
it is read over ssh into memory and never printed. State: ~/.local/state/unibrowse/slack-sweep.json
(HOST-LOCAL to office).
"""
import json, os, re, subprocess, sys, time, urllib.parse, urllib.request

ATC = "http://192.168.1.168:3030"
SEAT = "unibrowse"
STATE = os.path.expanduser("~/.local/state/unibrowse/slack-sweep.json")
TERMS = ["drover", "browser", "login", "log in", "sign in", "captcha", "account", "unibrowse", "slipway", "warm session"]
BEN = {"sack", "U0NGEHS2J"}                               # Ben: any term counts (Laura's posts are not browser work unless they name a lane)
LANE = re.compile(r"drover|unibrowse|slipway|captcha|logged out|warm session|human mode|pushbuild connect", re.I)
CUE = re.compile(r"needs? (you|unibrowse|a human|ben)|can'?t|cannot|unable to|blocked|stuck|stall|failing|failed|broken|logged out|"
                 r"waiting (on|for)|ask(ed|ing)? (unibrowse|you|ben)|how do (i|we)|who can", re.I)
SELF = {"unibrowse"}                                       # our own posts (and thread-unibrowse-* via the bridge)


def token():
    env = subprocess.run(["ssh", "-p", "4999", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "ben@192.168.1.168",
                          "cat ~/.config/atc-slack-bridge/env"], capture_output=True, text=True, timeout=30).stdout
    for ln in env.splitlines():
        if ln.startswith("SLACK_USER_TOKEN="):
            return ln.split("=", 1)[1].strip().strip("\"'")
    sys.exit("SWEEP-ERROR: SLACK_USER_TOKEN not found in server4 bridge env")


def search(tok, term, after):
    q = urllib.parse.urlencode({"query": f'"{term}" after:{after}', "count": 100, "sort": "timestamp"})
    req = urllib.request.Request("https://slack.com/api/search.messages?" + q, headers={"Authorization": "Bearer " + tok})
    d = json.load(urllib.request.urlopen(req, timeout=30))
    if not d.get("ok"):
        sys.exit(f"SWEEP-ERROR: search.messages {term!r}: {d.get('error')}")
    return d["messages"]["matches"]


def post(path, body):
    req = urllib.request.Request(ATC + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))


def main():
    dry = "--dry" in sys.argv
    hours = float(sys.argv[sys.argv.index("--hours") + 1]) if "--hours" in sys.argv else None
    st = json.load(open(STATE)) if os.path.exists(STATE) else {}
    now = time.time()
    since = now - hours * 3600 if hours else st.get("last", now - 3 * 3600)
    seen = set(st.get("seen", []))
    # Slack's after: is exclusive and follows the token owner's LOCAL day: go back one extra day, filter by ts
    after = time.strftime("%Y-%m-%d", time.localtime(since - 86400))
    tok, raw = token(), {}
    for t in TERMS:
        for m in search(tok, t, after):
            if float(m["ts"]) > since:
                raw.setdefault(m["channel"]["id"] + m["ts"], m)
    kept = []
    for k, m in sorted(raw.items(), key=lambda kv: float(kv[1]["ts"])):
        who = m.get("username") or m.get("user") or ""
        ch = m["channel"].get("name", m["channel"]["id"])
        if k in seen or who in SELF or ch.startswith("unibrowse"):
            continue
        txt = m.get("text", "")
        if who in BEN or (LANE.search(txt) and CUE.search(txt)):
            kept.append((ch, who, m))
    flat = lambda s: re.sub(r"\s+", " ", s)[:200]
    lines = [f"• #{ch} {who} {time.strftime('%H:%M', time.localtime(float(m['ts'])))}: {flat(m.get('text', ''))} <{m.get('permalink', '')}>"
             for ch, who, m in kept]
    summary = f"zero-LLM sweep: {len(raw)} term hits since {time.strftime('%m-%d %H:%M', time.localtime(since))}, {len(kept)} handed to {SEAT}"
    if dry:
        print(summary); print("\n".join(lines)); return
    if kept:
        post("/messages", {"from": "slack-browser-sweep", "to": SEAT, "durable": True,
                           "subject": f"slack-browser-sweep: {len(kept)} hit(s) to triage",
                           "content": "Triage per skill unibrowse-browser-sweep (DM the owning seat if actionable, else nothing):\n"
                                      + "\n".join(lines)[:3500]})
    post(f"/sweeps/{SEAT}/slack-browser-sweep/done", {"by": "slack-browser-sweep.py", "summary": summary,
                                                    "evidence": f"office {STATE}"})
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    keep_seen = [k for k, m in raw.items()] + [s for s in st.get("seen", []) if s not in raw]
    tmp = STATE + ".tmp"; json.dump({"last": now, "seen": keep_seen[:2000]}, open(tmp, "w")); os.replace(tmp, STATE)
    print(summary)


if __name__ == "__main__":
    main()
