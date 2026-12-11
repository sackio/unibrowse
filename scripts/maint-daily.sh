#!/usr/bin/env bash
# maint-daily.sh — daily unibrowse maintenance sweep. Prints ONLY anomalies; silent = healthy.
# Ben, #assistant 2026-11-13 12:55 (schedule `maint-daily`). Built by the unibrowse seat 2026-11-14.
# Read-only: it never deletes, kills or restarts anything. Findings → #unibrowse, decisions → Ben.
#   (1) /extensions vs expected browsers; duplicate ids; 1006 disconnects (stale/killed workers) in 24h
#   (2) host-browser-watch OWNED_EXTS still names desktop Chrome
#   (3) macro failures in the last 24h (mcp-server logs, server4)
#   (4) drover/sidecar Chrome leaks + orphan /tmp/drover-* profiles (office)
#   (5) drover keepwarm logouts in the last 24h
set -uo pipefail
API=${UNIBROWSE_API:-http://localhost:9010}
DESKTOP=ext_018237f9-6041-43d6-b318-98da990f11d2
CLAUDELOGIN=ext_bb94966c-06eb-4da2-852d-10272d4790af
SLIPWAY=ext_ea841696-207b-471f-9263-d6e2de9a0f00
WATCH=/mnt/nas/data/code/unibrowse-ops/scripts/unibrowse-host-browser-watch.sh
LEAK_HOURS=${LEAK_HOURS:-12}

# (1)
curl -sS -m 10 "$API/extensions" 2>/dev/null | EXPECT="$DESKTOP:desktop-chrome $CLAUDELOGIN:claudelogin $SLIPWAY:slipway" python3 -c '
import json, os, sys, time, collections
try: d = json.load(sys.stdin)
except Exception: print("(1) /extensions unreachable or not JSON"); sys.exit()
c = d.get("connected") or []
c = list(c.values()) if isinstance(c, dict) else c
ids = collections.Counter(e.get("extensionId") for e in c)
for pair in os.environ["EXPECT"].split():
    i, name = pair.split(":")
    if not ids.get(i): print(f"(1) MISSING {name} {i}")
for i, n in ids.items():
    if n > 1: print(f"(1) DUPLICATE extensionId {i} x{n}")
cut = (time.time() - 86400) * 1000
bad = collections.Counter(r.get("extensionId") for r in d.get("recentDisconnects") or [] if r.get("code") == 1006 and r.get("at", 0) >= cut)
for i, n in bad.items(): print(f"(1) 1006 disconnects in 24h: {i} x{n} (still connected: {bool(ids.get(i))})")
'

# (2)
grep -q "$DESKTOP" "$WATCH" 2>/dev/null || echo "(2) OWNED_EXTS in $WATCH no longer names desktop Chrome $DESKTOP"

# (3)
m=$(timeout 60 ssh -n -o BatchMode=yes -o ConnectTimeout=10 -p 4999 ben@192.168.1.168 \
    'docker logs --since 24h unibrowse-mcp-server 2>&1 | grep -iE "macro" | grep -ciE "fail|error|exception"' 2>/dev/null)
[ -z "$m" ] && echo "(3) could not read mcp-server logs on server4" || { [ "$m" -gt 0 ] && echo "(3) macro failure lines in mcp-server logs, 24h: $m"; }

# (4)
now=$(date +%s)
declare -A live=()
for p in $(pgrep -f -- '--user-data-dir=/tmp/drover-' 2>/dev/null); do
  a=$(tr '\0' ' ' < /proc/$p/cmdline 2>/dev/null) || continue
  case "$a" in *--type=*) continue ;; esac
  dir=$(grep -o -- '--user-data-dir=/tmp/drover-[^ ]*' <<<"$a" | cut -d= -f2)
  live[$dir]=1
  # Standing sessions are long-lived BY DESIGN (drover-session-apis* is kept up by drover-apis-watchdog.sh).
  cid=$(grep -o 'docker-[0-9a-f]\{12\}' /proc/$p/cgroup 2>/dev/null | head -1 | cut -c8-)
  cname=$([ -n "$cid" ] && docker inspect -f '{{.Name}}' "$cid" 2>/dev/null)
  case "$cname" in /drover-session-*|/drover-solve-broker) continue ;; esac
  age=$(( (now - $(stat -c %Y /proc/$p)) / 3600 ))
  [ "$age" -ge "$LEAK_HOURS" ] && echo "(4) drover Chrome pid $p up ${age}h on $dir (leak?)"
done
for dir in /tmp/drover-*/; do
  dir=${dir%/}; [ -d "$dir" ] || continue
  [ -n "${live[$dir]:-}" ] && continue
  [ "$dir" = /tmp/drover-slots ] && continue   # host_slot lock dir (drover _lock.py), not a profile
  echo "(4) orphan profile dir $dir ($(du -sh "$dir" 2>/dev/null | cut -f1), no live Chrome)"
done

# (5)
ACTIVE_CRON=$(crontab -l 2>/dev/null | grep -v '^[[:space:]]*#')
for f in /tmp/drover-*-warm.log; do
  [ -f "$f" ] || continue
  # A job whose cron line is commented out was paused on purpose (e.g. amazon, a0ak 11-23): not a miss.
  grep -qF "$f" <<<"$ACTIVE_CRON" || continue
  # The logs carry no timestamps, so judge the CURRENT state: the last warm/LOGGED line only.
  [ "$(find "$f" -mmin -1500 2>/dev/null)" ] || { echo "(5) $(basename "$f" .log): no run in 25h"; continue; }
  # Count the trailing streak of LOGGED OUT lines and stamp the log's age, so a miss that predates
  # a manual re-sign-in (mtime older than the re-sign-in) is visibly stale, and a 7-run streak
  # is not read as a one-off (doordash, 12-11).
  last=$(grep -E 'WARM|warm ok' "$f" | tail -1)
  if grep -qiE 'logged.?out|not logged' <<<"$last"; then
    streak=$(grep -E 'WARM|warm ok' "$f" | tac | awk '/warm ok/{exit} {n++} END{print n+0}')
    echo "(5) $(basename "$f" .log): $last [streak=$streak, last run $(date -r "$f" +%m-%dT%H:%M)]"
  fi
done
exit 0
