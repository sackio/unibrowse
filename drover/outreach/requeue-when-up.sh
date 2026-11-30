#!/bin/bash
# One-shot: when every PROBE domain answers on TWO consecutive runs, append KEYS (pre-press nav-timeout
# rows, retryable once per lane.py) to the signups retry queue under the server1 pick lock, then rename
# KEYS so it never runs twice. One 200 is not enough: GoDaddy builder flapped 11-30 03:40.
# Usage (server1 cron): requeue-when-up.sh <keys-file> <probe-domain>...
K=$1; shift; O=/mnt/nas/data/code/business/outreach/data; RQ=$O/drover-signups-retry.keys; ST=/tmp/requeue-when-up.ok
[ -s "$K" ] || exit 0
for P in "$@"; do c=$(timeout 15 curl -s -o /dev/null -m 12 -w '%{http_code}' "https://$P"); [ "$c" = 000 ] && { rm -f $ST; exit 0; }; done
[ -e $ST ] || { touch $ST; exit 0; }
rm -f $ST
exec 9>/tmp/drover-signups-pick.lock; flock -w 120 9 || exit 1
cat "$RQ" "$K" 2>/dev/null | awk '!s[$0]++' > "$RQ.new" && mv "$RQ.new" "$RQ"
n=$(wc -l < "$K"); mv "$K" "$K.queued-$(date +%m%d%H%M)"
echo "$(date '+%F %T') requeued $n keys (probes $* up twice)" >> $O/drover-signups-claims.log
