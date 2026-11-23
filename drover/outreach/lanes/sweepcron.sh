#!/bin/bash
# sweepcron.sh: forum sweep (business-3 10-30) from cron, no LLM turn (agents 11-10). Silent unless a forum
# returns no posts (likely a block: DM business.outreach) or the script fails (DM thread-unibrowse-2).
export PATH="/home/ben/.local/bin:/home/ben/bin:/home/ben/.local/bin:/home/ben/code/scripts:/home/ben/go/bin:/usr/local/go/bin:/home/ben/anaconda3/bin:/home/ben/anaconda3/condabin:/home/ben/.local/bin:/home/ben/code/scripts:/usr/local/bin/google-cloud-sdk/bin:/home/ben/go/bin:/usr/local/go/bin:/home/ben/anaconda3/bin:/home/ben/anaconda3/condabin:/home/ben/.nvm/versions/node/v22.19.0/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/games:/usr/local/games:/snap/bin:/mnt/data/code/scripts:/home/ben/scripts:/home/ben/scripts:/mnt/data/code/scripts:/home/ben/scripts:/mnt/data/code/scripts" HOME=/home/ben
S=/mnt/nas/data/code/drover/drover/outreach/lanes
post() { python3 -c 'import json,sys;print(json.dumps({"from":"thread-unibrowse-2","to":sys.argv[1],"content":sys.argv[2],"durable":True}))' "$1" "$2" |
  curl -sS -m 20 -X POST http://192.168.1.168:3030/messages -H 'Content-Type: application/json' -d @- >/dev/null; }
o=$S/sweep/sweep-$(date +%m%d-%H%M).out
( cd $S/sweep && flock -n 9 || exit 0; timeout 1500 python3 sweep2.py ) 9>$S/sweep/.lock > $o 2>&1; rc=$?
[ $rc -ne 0 ] && { post unibrowse.v2 "forum sweep FAILED rc=$rc, see $o: $(tail -2 $o | tr '\n' ' ' | cut -c1-300)"; exit; }
z=$(grep -oE '^[a-z./A-Z0-9]+:0->' $o | cut -d: -f1 | tr '\n' ' ')
[ -n "$z" ] && post business.outreach "forum sweep $(date '+%m-%d %H:%M'): no posts read from $z(possible block)"
exit 0
