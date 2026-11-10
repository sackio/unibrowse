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
LOG=/mnt/nas/data/code/unibrowse/logs/drover-apis-watchdog.log
mkdir -p "$(dirname "$LOG")"

# Targets: "container:serve_port". The house session is always present; the VPN
# sibling (drover-session-apis-vpn, egress US VPN, added 2026-11-03 for the
# Imperva-walled silverstateelection.nv.gov) exists only during election
# coverage — a missing container is skipped, never restarted.
TARGETS="drover-session-apis:28790 drover-session-apis-vpn:28791"

check_one() {
  name="$1"; port="$2"; url="http://127.0.0.1:${2}/"

  # Skip if the container does not exist (VPN sibling not deployed / torn down).
  started=$(docker inspect -f '{{.State.StartedAt}}' "$name" 2>/dev/null) || return 0
  [ -z "$started" ] && return 0

  # Don't restart one still warming (~15-30s), or a flapping probe restart-loops it.
  age=$(( $(date +%s) - $(date -d "$started" +%s 2>/dev/null || echo 0) ))
  [ "$age" -lt 90 ] && return 0

  # Read-only health probe: a live browser answers {"value":1}; a dead one 500s
  # (BrokenPipeError), refuses the connection, or times out.
  resp=$(curl -sS -m 10 -X POST "$url" -H 'Content-Type: application/json' \
           -d '{"op":"eval","expr":"1"}' 2>&1)
  echo "$resp" | grep -q '"value"' && return 0

  # A bare timeout is not proof of death: under office load spikes (load1 60-108,
  # io PSI 40-84%, measured 2026-11-10) a live browser missed the 10s window and
  # was restarted mid-job. Re-probe once with a longer window before restarting.
  if echo "$resp" | grep -q 'timed out'; then
    resp=$(curl -sS -m 40 -X POST "$url" -H 'Content-Type: application/json' \
             -d '{"op":"eval","expr":"1"}' 2>&1)
    echo "$resp" | grep -q '"value"' && { echo "$(date -Is) SLOW $name (:$port) answered on 40s re-probe; not restarted" >> "$LOG"; return 0; }
  fi

  # Unhealthy -> restart (preserves the container's baked-in env, incl.
  # DROVER_PROXY on the VPN sibling) and record it.
  docker restart "$name" >/dev/null 2>&1
  echo "$(date -Is) UNHEALTHY $name (:$port) resp=[${resp:0:140}] -> restarted" >> "$LOG"

  # Best-effort notify apis so a recovery is visible (durable so a drain keeps it).
  curl -sS -m 8 -X POST http://192.168.1.168:3030/messages \
    -H 'Content-Type: application/json' \
    -d "{\"to\":\"apis\",\"from\":\"unibrowse\",\"durable\":true,\"content\":\"$name (:$port) was unhealthy (dead browser) and the watchdog auto-restarted it. Give it ~30s, then retest.\"}" \
    >/dev/null 2>&1
}

for t in $TARGETS; do
  check_one "${t%%:*}" "${t##*:}"
done
exit 0
