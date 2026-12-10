#!/usr/bin/env python3
"""Watch a kept Gmail profile's unread inbox and DM a seat on each new message.

Zero-LLM. Reads Gmail's Atom feed (/mail/u/0/feed/atom: the unread Inbox, up to
20 entries) inside the drover profile, diffs the entry ids against a state file,
and DMs `--to` one line per new message: sender, subject, time. Bodies never
leave the mailbox; the recipient opens the mail itself.

Built 2026-12-10 for eatwandel-molly (thread-assistant-9 missed a client reply
for 5 h). Gmail forwarding was not an option there: the Workspace refuses the
address ("Invalid forwarding address"), so this polls instead.

    inbox_watch.py --profile eatwandel-molly --to thread-assistant-9

Skips quietly when another seat holds the profile (reservation or a live
Chrome). The first run only seeds the state, so a backlog is not replayed.
Exit 0 = ran or skipped, 2 = the feed did not parse (signed out?), DM'd once
per state change so a dead session is not repeated every tick.
"""
import argparse, html, json, os, re, signal, sys, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _lock

ATC = "http://192.168.1.168:3030/messages"
STATE_DIR = "/mnt/nas/data/.secrets/drover-profiles"


def post(to, text):
    try:
        urllib.request.urlopen(urllib.request.Request(
            ATC, data=json.dumps({"to": to, "from": "inbox-watch", "content": text, "durable": True}).encode(),
            headers={"Content-Type": "application/json"}), timeout=15)
        return True
    except Exception as e:
        print("post failed:", e, file=sys.stderr)
        return False


def entries(xml):
    out = []
    for e in re.findall(r"<entry>(.*?)</entry>", xml, re.S):
        g = lambda tag: html.unescape((re.search(r"<%s>(.*?)</%s>" % (tag, tag), e, re.S) or [None, ""])[1]).strip()
        out.append({"id": g("id"), "subj": g("title") or "(no subject)", "at": g("issued"),
                    "name": g("name"), "email": g("email")})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True)
    ap.add_argument("--to", required=True, help="ATC seat to DM")
    ap.add_argument("--seat", default="inbox-watch", help="reservation holder name")
    a = ap.parse_args()
    # cron's `timeout` sends SIGTERM: unwind through Live.__exit__ so the container stops
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    state_f = os.path.join(STATE_DIR, a.profile + ".inbox-watch.json")
    st = json.load(open(state_f)) if os.path.exists(state_f) else {}

    if _lock.reserved_by_other(a.profile, a.seat):
        print("skip: reserved by", (_lock.reservation(a.profile) or {}).get("seat")); return 0
    from live import Live
    try:
        with Live(a.profile, a.seat, ttl_min=5) as L:
            L.nav("https://mail.google.com/mail/u/0/feed/atom", settle=2)
            xml = L.read("(document.getElementById('webkit-xml-viewer-source-xml')||document.documentElement).innerHTML") or ""
    except SystemExit as e:          # reserved / Chrome lock held: another seat is driving it
        print("skip:", e); return 0

    if "<fullcount>" not in xml:
        if not st.get("broken"):
            post(a.to, "⚠️ inbox-watch: could not read the unread feed for drover profile `%s` "
                       "(signed out?). New mail is NOT being watched until it reads again." % a.profile)
        st["broken"] = True
        json.dump(st, open(state_f, "w")); return 2
    if st.get("broken"):
        post(a.to, "inbox-watch: `%s` feed reads again; watching resumed." % a.profile)
    st["broken"] = False

    cur = entries(xml)
    seen = set(st.get("seen", []))
    first = "seen" not in st
    new = [e for e in cur if e["id"] not in seen]
    if not first:
        for e in reversed(new):      # oldest first
            who = "%s <%s>" % (e["name"], e["email"]) if e["name"] else e["email"]
            post(a.to, "📬 New mail in %s inbox — from %s — \"%s\" (%s)" % (a.profile, who, e["subj"][:160], e["at"]))
    # keep ids still unread plus a tail of recent ones, so a re-unread does not re-fire
    st["seen"] = ([e["id"] for e in cur] + [i for i in st.get("seen", []) if i not in {e["id"] for e in cur}])[:200]
    st["last_run"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    json.dump(st, open(state_f, "w"))
    print("ok: %d unread, %d new%s" % (len(cur), len(new), " (seeded)" if first else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
