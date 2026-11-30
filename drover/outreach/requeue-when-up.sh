#!/bin/bash
# One-shot: when PROBE answers, append KEYS (pre-press nav-timeout rows, retryable once per lane.py)
# to the signups retry queue under the server1 pick lock, then rename KEYS so it never runs twice.
# Usage (server1 cron): requeue-when-up.sh <probe-domain> <keys-file>
P=$1; K=$2; O=/mnt/nas/data/code/business/outreach/data; RQ=$O/drover-signups-retry.keys
[ -s "$K" ] || exit 0
c=$(timeout 15 curl -s -o /dev/null -m 12 -w '%{http_code}' "https://$P") ; [ "$c" = 000 ] && exit 0
exec 9>/tmp/drover-signups-pick.lock; flock -w 120 9 || exit 1
cat "$RQ" "$K" 2>/dev/null | awk '!s[$0]++' > "$RQ.new" && mv "$RQ.new" "$RQ"
mv "$K" "$K.queued-$(date +%m%d%H%M)"
echo "$(date '+%F %T') requeued $(wc -l < "$K".queued-*) keys ($P http $c)" >> $O/drover-signups-claims.log
