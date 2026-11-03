#!/bin/bash
# drover-apis-watchdog.sh  —  keep the fixed election drover session (:28790) alive.
#
# Owned by the `unibrowse` seat (sibling of the */5 host-browser watchdog).
# apis's elexdrover reads blocked Clarity election states through
# http://192.168.1.199:28790 (the `drover-session-apis` container running
# `drover_worker.py serve`). When the held browser crashes (e.g. the 2026-11-02
# ~09:46 office chromium-host restart) the HTTP server stays up but the CDP pipe
# breaks -> every POST returns BrokenPipeError/500 and elexdrover sees HTTP 500.
# This probes with a read-only eval and restarts the container when the browser
# is dead, so the session self-heals through election night.
#
# Install (office crontab):  */2 * * * * /mnt/nas/data/code/unibrowse/scripts/drover-apis-watchdog.sh
set -u
C=drover-session-apis
URL="http://127.0.0.1:28790/"
LOG=/mnt/nas/data/code/unibrowse/logs/drover-apis-watchdog.log
mkdir -p "$(dirname "$LOG")"

# Don't restart a container that is still warming (fresh browser launch takes
# ~15-30s), or a flapping probe would restart-loop it.
started=$(docker inspect -f '{{.State.StartedAt}}' "$C" 2>/dev/null)
if [ -n "$started" ]; then
  age=$(( $(date +%s) - $(date -d "$started" +%s 2>/dev/null || echo 0) ))
  [ "$age" -lt 90 ] && exit 0
fi

# Read-only health probe: a live browser answers {"value":1}; a dead one 500s
# (BrokenPipeError), refuses the connection, or times out.
resp=$(curl -sS -m 10 -X POST "$URL" -H 'Content-Type: application/json' \
         -d '{"op":"eval","expr":"1"}' 2>&1)
echo "$resp" | grep -q '"value"' && exit 0

# Unhealthy -> restart and record it.
docker restart "$C" >/dev/null 2>&1
echo "$(date -Is) UNHEALTHY resp=[${resp:0:140}] -> restarted $C" >> "$LOG"

# Best-effort notify apis so a recovery is visible (durable so a drain keeps it).
curl -sS -m 8 -X POST http://192.168.1.168:3030/messages \
  -H 'Content-Type: application/json' \
  -d '{"to":"apis","from":"unibrowse","durable":true,"content":"drover-session-apis (:28790) was unhealthy (dead browser) and the watchdog auto-restarted it. Give it ~30s, then retest."}' \
  >/dev/null 2>&1
exit 0
