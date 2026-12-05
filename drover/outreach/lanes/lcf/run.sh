#!/bin/bash
# lcf: Pushbuild Landed Cost contact-form pitch to Shopify stores with no usable email (Ben #freelance-apps 11-25 17:06, freelance/a0lh; text a0wg). Cloned from ifta. Every row nobuy: captcha forms are skipped, never solved.
set -u; D=$(cd "$(dirname "$0")" && pwd); umask 077
exec 9>"$D/.lock"; flock -n 9 || { echo "lane busy: a run is already in progress"; exit 0; }  # day and off-hours runs must not overlap (duplicate sends)
O=/mnt/nas/data/code/business/outreach/data; LOG=$O/browser-log.tsv
K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"  # barn again, priorityClass drover-batch (cluster 11-08 10:31, step 1: 4 pods); office docker runner kept as run.sh.office
[ "${LANE_K:-}" = office ] && K="/mnt/nas/data/code/drover/drover/outreach/lanes/kl.sh"  # 11-20: lanecron office fallback
python3 "$D/rows.py" "$O" > "$D/rows.tsv"
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/asciify.py "$D/rows.tsv"
: capskip-off  # Ben freelance/am4 ACCEPTED: pay the hCaptcha on store contact forms (captcha budget); paid rows submitted 11-30
cut -f5 "$D/rows.tsv" | tail -n +2 > "$D/keys"; : nobuy-off  # lifted per Ben freelance/am4 once a paid row submitted (2/2 on 11-30, thread-business-2)
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/tzcol.py "$D/rows.tsv" || { echo "no send window open (recipient-local Mon-Fri 08:30-11:30/13:00-15:30)"; exit 0; }
echo "rows $(($(wc -l < "$D/rows.tsv") - 1))"
LEASE_HOLDER=thread-unibrowse-2 vpn-proxy lease us 90 > "$D/url" 2> "$D/err" || { echo "no lease"; exit 1; }
LID=$(grep -oE 'lease [0-9a-f]{8}' "$D/err" | grep -oE '[0-9a-f]{8}$' | tail -1)
$K delete job drover-lcf --ignore-not-found --wait=true >/dev/null; $K delete configmap drover-lcf --ignore-not-found >/dev/null; $K delete secret drover-proxy-lcf --ignore-not-found >/dev/null
$K create configmap drover-lcf --from-file=rows.tsv="$D/rows.tsv" --from-file=contact-config.json="$D/config.json" >/dev/null
EXIT=$(curl -s -m 20 -x "$(cat "$D/url")" https://api.ipify.org || echo unknown)  # per-exit block-rate ledger (business 11-08 10:32)
$K create secret generic drover-proxy-lcf --from-literal=DROVER_PROXY="$(cat "$D/url")" >/dev/null; rm -f "$D/url"
# 12-01 (business-2): lcf solves go to /solve/lcf, so the broker counts them against lcf's $0.50/day reserve.
# 12-01: 2Gi/3Gi + the base yaml mem guard after drover-lcf OOMKilled at 1536Mi. SHOPIFY_PAID stays (Ben freelance/am4; business-2 11:32).
sed -e "s#name: drover-outreach#name: drover-lcf#g; s#name: drover-proxy}#name: drover-proxy-lcf}#" \
    -e "s#image: .*drover/worker:.*#image: 192.168.1.168:32000/drover/worker:2026-12-05ck#" \
    -e "s#- {name: NOPAID_BRANDS#- {name: SHOPIFY_PAID, value: \"1\"}\n            - {name: NOPAID_BRANDS#" \
    -e "s#- {name: NOPAID_BRANDS#- {name: SOLVE_LANE, value: lcf}\n            - {name: DROVER_SOLVER_URL, value: \"$($K get secret drover-solver -o jsonpath='{.data.DROVER_SOLVER_URL}' | base64 -d)/lcf\"}\n            - {name: NOPAID_BRANDS#" \
    -e "s#requests: {cpu: \"1\", memory: 1536Mi}#requests: {cpu: \"1\", memory: 2Gi}#; s#limits: {cpu: \"1\", memory: 1536Mi}#limits: {cpu: \"1\", memory: 3Gi}#; s#completions: 4#completions: 6#; s#maxFailedIndexes: 4#maxFailedIndexes: 6#; s#DROVER_SHARDS, value: \"4\"#DROVER_SHARDS, value: \"6\"#" \
    -e "s#--config /lane/contact-config.json#--config /lane/contact-config.json --row-wall 1500#" \
    -e "s#^  completions:#  activeDeadlineSeconds: $(python3 /mnt/nas/data/code/drover/drover/outreach/lanes/winend.py America/New_York America/Los_Angeles)\n  completions:#" \
    /mnt/nas/data/code/drover/drover/k8s/outreach-job.yaml | $K apply -f - >/dev/null || exit 1
# Ben #business-outreach 11-20 09:37 lane order: 1 toyf+toy signups, 2 inkf+ink signups, 3 OTS, 4 r75+pb signups, 5 re, 6 r82 spare only. r82 is spare-only: suspend it if Pending while this lane runs.
HELD=$($K get pods -l job-name --field-selector=status.phase=Pending -o jsonpath='{range .items[*]}{.metadata.labels.job-name}{"\n"}{end}' 2>/dev/null | grep -E '^drover-r82$' | sort -u)
for j in $HELD; do $K patch job "$j" --type=merge -p '{"spec":{"suspend":true}}' >/dev/null; done
trap 'for j in $HELD; do $K patch job "$j" --type=merge -p "{\"spec\":{\"suspend\":false}}" >/dev/null; done' EXIT
# No office fallback (system 11-08 18:40: office CPU saturated by 3 lane shards, zombie chromes). The job waits
# on barn; activeDeadlineSeconds ends it at the window close if it never places.
cap() { { if [ "${LANE_K:-}" = barn ]; then python3 /mnt/nas/data/code/drover/drover/outreach/joblogs.py drover-lcf; else $K logs -l job-name=drover-lcf; fi; } 2>/dev/null | grep '^ROW ' | cut -c5- | python3 /mnt/nas/data/code/drover/drover/outreach/capskip.py filter >> "$D/rows.all"; }
: > "$D/rows.all"; rm -f "$D/written"
# done rows are written every poll (business-3 10-30 13:27), so a killed shard loses nothing already submitted
export LCF_RUN="lcf-$(date +%Y%m%dT%H%M%S)-$$"  # traced in landedcost-sent msg_id (thread-business-2 11-30)
post() { cap; python3 "$D/post.py" "$D/rows.all" "$LOG" "$D/written"; }
n=0
until $K get job drover-lcf -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do $K get pods -l job-name=drover-lcf --field-selector=status.phase=Failed -o name 2>/dev/null | while read p; do [ -s "$D/failed-${p##*/}.log" ] || $K logs ${p#pod/} --tail=80 > "$D/failed-${p##*/}.log" 2>&1; done; post; sleep 30; n=$((n+1)); if [ "${LANE_K:-}" = barn ] && [ $n -eq 30 ] && ! $K get pods -l job-name=drover-lcf --no-headers 2>/dev/null | grep -qE 'Running|Completed|Error'; then { date; $K describe pods -l job-name=drover-lcf | grep -E 'FailedScheduling' | tail -2; } > "$D/pods.log" 2>&1; $K delete job drover-lcf >/dev/null; $K delete secret drover-proxy-lcf >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true; echo "BARN-UNSCHEDULABLE: no pod scheduled in 15 min: $(tail -1 "$D/pods.log" | cut -c1-200)"; exit 3; fi; done
post; rm -f "$D/written"
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/exitledger.py "$D/rows.all" lcf "$EXIT"
$K logs -l job-name=drover-lcf --tail=40 --prefix --max-log-requests=10 > "$D/pods.log" 2>&1  # why a shard failed (11-09: six jobs died together at 08:50, cause unread)
$K delete job drover-lcf >/dev/null; $K delete secret drover-proxy-lcf >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true  # rc 3 = lease already reaped (run outlived its 90m lease), not a lane failure
