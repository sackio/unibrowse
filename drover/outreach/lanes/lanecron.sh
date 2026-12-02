#!/bin/bash
# lanecron.sh <lane>...: run form lanes on barn from cron (no LLM turn) and post one line per lane to
# business.outreach via the ATC broker; a failure also goes to thread-unibrowse-2 (agents 11-10: script, not LLM).
export PATH="/home/ben/.local/bin:/home/ben/bin:/home/ben/.local/bin:/home/ben/code/scripts:/home/ben/go/bin:/usr/local/go/bin:/home/ben/anaconda3/bin:/home/ben/anaconda3/condabin:/home/ben/.local/bin:/home/ben/code/scripts:/usr/local/bin/google-cloud-sdk/bin:/home/ben/go/bin:/usr/local/go/bin:/home/ben/anaconda3/bin:/home/ben/anaconda3/condabin:/home/ben/.nvm/versions/node/v22.19.0/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/games:/usr/local/games:/snap/bin:/mnt/data/code/scripts:/home/ben/scripts:/home/ben/scripts:/mnt/data/code/scripts:/home/ben/scripts:/mnt/data/code/scripts" HOME=/home/ben
S=/mnt/nas/data/code/drover/drover/outreach/lanes
post() { python3 -c 'import json,sys;print(json.dumps({"from":"thread-unibrowse-2","to":sys.argv[1],"content":sys.argv[2],"durable":True}))' "$1" "$2" |
  curl -sS -m 20 -X POST http://192.168.1.168:3030/messages -H 'Content-Type: application/json' -d @- >/dev/null; }
mkdir -p $S/rv-cron
# unibrowse 11-21: run.sh is read whole into memory (bash -c, $0 = its real path) so an edit during a run cannot corrupt it (11-20 09:19 ots: "unexpected EOF").
# BARN HOLD (thread-business-2 12-01 20:13 ET; Ben #quantum-navigator 21:59Z "P20 5-day run only"): while $S/BARN-HOLD holds a
# future epoch, no lane dispatches to barn. Lanes listed in $S/BARN-HOLD.office run on office docker instead; all others skip silently.
HOLD_UNTIL=$(head -1 $S/BARN-HOLD 2>/dev/null | tr -dc 0-9)
for l in "$@"; do
  if [ -n "$HOLD_UNTIL" ] && [ "$(date +%s)" -lt "$HOLD_UNTIL" ]; then
    grep -qx "$l" $S/BARN-HOLD.office 2>/dev/null || { echo "$(date '+%m-%d %H:%M') $l skipped: BARN-HOLD" >> $S/rv-cron/barn-hold.log; continue; }
    o=$S/rv-cron/$l-$(date +%m%d-%H%M).out
    ( cd $S && flock -n 9 || { echo "lane busy"; exit 0; }; LANE_K=office KL_MAX_SHARDS=${HOLD_SHARDS:-2} bash -c "$(cat $S/$l/run.sh)" $S/$l/run.sh ) 9>$S/rv-cron/$l.lock > $o 2>&1; rc=$?
    [ $rc -ne 0 ] && post unibrowse.v2 "lanecron $l (office, BARN-HOLD) FAILED rc=$rc, see $o: $(tail -2 $o | tr '\n' ' ' | cut -c1-300)"
    continue
  fi
  o=$S/rv-cron/$l-$(date +%m%d-%H%M).out
  ( cd $S && flock -n 9 || { echo "lane busy"; exit 0; }; LANE_K=barn bash -c "$(cat $S/$l/run.sh)" $S/$l/run.sh ) 9>$S/rv-cron/$l.lock > $o 2>&1; rc=$?
  # unibrowse 11-20: barn unschedulable -> rerun the same lane on office docker (1 shard, 3g) rather than lose the day (r82f too: business-2 11-22 13:44)
  if [ $l != r75f ] && [ $l != ifta ] && grep -q BARN-UNSCHEDULABLE $o && [ "$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)" -ge 4 ]; then echo "FALLBACK-OFFICE (no DM; failure path still alerts, unibrowse 11-23 pace)" >> $o
    ( cd $S && flock -n 9 || { echo "lane busy"; exit 0; }; LANE_K=office KL_MAX_SHARDS=1 bash -c "$(cat $S/$l/run.sh)" $S/$l/run.sh ) 9>$S/rv-cron/$l.lock >> $o 2>&1; rc=$?; fi
  [ -f $S/$l/pods.log ] && cp $S/$l/pods.log $o.pods
  rows=$(grep -m1 -oE '^rows [0-9]+' $o | cut -d' ' -f2)
  gate=$(grep -m1 -o 'no send window open\|lane busy\|no lease' $o)
  st=$(grep -oE ' \| (submitted|noform|blocked|failed[:a-z-]*) \| ' $o | tr -d ' |' | sort | uniq -c | tr -s ' ' | tr '\n' ' ')
  res=$(grep -cE ' \| (submitted|noform|blocked|failed[:a-z-]*) \| ' $o); zr=$(tail -3 $o | grep -c '^0 {}')
  crash=$(grep -m1 -E '^Traceback|ROWS-BUILD-FAILED|TZCOL-ERROR|ZERO-ROWS' $o)  # unibrowse 11-21: a crash before tzcol printed 'no send window' and stayed silent for a week
  if [ $rc -ne 0 ] || [ -n "$crash" ] || { [ -z "$rows" ] && [ -z "$gate" ]; } || { [ "${rows:-0}" -gt 0 ] && [ "$zr" -gt 0 ]; }; then
    post unibrowse.v2 "lanecron $l FAILED rc=$rc, see $o: $( { [ -n "$crash" ] && grep -m1 -E '^[A-Za-z]+Error|ROWS-BUILD-FAILED|TZCOL-ERROR|ZERO-ROWS' $o; tail -2 $o; } | tr '\n' ' ' | cut -c1-300)"
  elif [ -n "$gate" ]; then :            # nothing ran: stay silent
  elif [ "$rows" = 0 ]; then [ $l = jfp ] || post business.outreach "$l $(date +%m-%d): rows 0 (lane done or empty today)"
  else  # business-2 11-10: no routine counts; only a stop or a submit rate under 15% of rows with a result
    sub=$(grep -c ' | submitted | ' $o); tot=$(grep -cE ' \| (submitted|noform|blocked|failed[:a-z-]*) \| ' $o)
    [ "$tot" -ge 10 ] && [ $((sub*100)) -lt $((tot*15)) ] && post business.outreach "$l $(date '+%m-%d %H:%M'): submit rate $sub/$tot under 15% | $st"
  fi
done
