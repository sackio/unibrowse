#!/bin/bash
# r75intl Pushbuild contact-form notes to CA/AU (business-2 11-08 10:27; Ben business/a0lg, legal conditions): message as-is, VPN, solver on, <=200/day, dedupe on org. nosolicit pre-check; done log is the CASL record (url+date+result, append-only).
set -u; D=$(cd "$(dirname "$0")" && pwd); umask 077
exec 9>"$D/.lock"; flock -n 9 || { echo "lane busy: a run is already in progress"; exit 0; }  # day and off-hours runs must not overlap (duplicate sends)
O=/mnt/nas/data/code/business/outreach/data; LOG=$O/browser-log.tsv
K="/mnt/nas/data/code/drover/drover/outreach/lanes/kl.sh"  # office docker, cluster seat 11-06 09:37 (was barn kubectl)
[ "${LANE_K:-}" = barn ] && K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"  # LANE_K=barn: barn drover-batch (evenings/weekends, Ben a0lp 11-08)
python3 - "$O" <<'PY' > "$D/rows.tsv"
import csv, sys, os
import time
dl=list(open(f'{sys.argv[1]}/r75intl-forms-done.tsv'))[1:]
RK=os.environ.get('RETRY_KEYS',''); RT=set(open(RK).read().split()) if RK and os.path.exists(RK) else set(); skip={l.split('\t')[1] for l in dl}-RT;  # RETRY_KEYS: errored orgs re-run after a fix (Ben #unibrowse-v2 11-03 15:00)
sys.path.insert(0,'/mnt/nas/data/code/drover/drover/outreach/lanes'); import pbcap; PBL=pbcap.left('pbi:')
left=1500; seen=set()  # per-RUN batch, not a daily cap: one job's configmap holds <3 MB (11-09: 18,987 rows refused). no daily cap: 500/day is a floor, not a cap (business 11-08 16:38, Ben a0ll 'try every form we can'); r75intl runs first
print('url\taddress\tfirst\tlast\tkey\ttown\tsubject\tmessage\tcountry\tregion')
SKN={s.strip() for s in skip}
for j, r in enumerate(csv.DictReader(open(f'{sys.argv[1]}/r75intl-forms.tsv'), delimiter='\t')):
    if r['org'].replace('\u2019',"'").replace('\u2018',"'").split('|')[0].strip() in SKN or r['org'] in seen or left<=0: continue  # dedupe on org
    if pbcap.is_pb(r['org']):  # business ASSIGN 12-09: pb/pbi forms capped per day (pbcap.py, data/pb-forms-cap)
        if PBL <= 0 or pbcap.broken(r['message']): continue
        PBL -= 1
    seen.add(r['org']); left-=1
    u = r['form_url'].strip()
    pass
    print('\t'.join([u, 'hello@pushbuild.com', 'Sam', 'Ortiz', f"r75i|{r['org']}|{u}", r['org'], r['subject'], r['message'], r.get('country','').strip(), (r.get('region') or '').strip()]))
PY
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/asciify.py "$D/rows.tsv"
python3 /mnt/nas/data/code/drover/drover/outreach/capskip.py drop "$D/rows.tsv"  # business-2 11-10: captcha-gated rows skipped while the solver cap holds
[ -n "${RETRY_KEYS:-}" ] && python3 /mnt/nas/data/code/drover/drover/outreach/lanes/nobuy.py "$D/rows.tsv" "$RETRY_KEYS"  # business-2 11-23: retries never buy a solve
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/tzcol.py "$D/rows.tsv" || { echo "no send window open (recipient-local Mon-Fri 08:30-11:30/13:00-15:30)"; exit 0; }
echo "rows $(($(wc -l < "$D/rows.tsv") - 1))"
LEASE_HOLDER=thread-unibrowse-2 vpn-proxy lease us 90 > "$D/url" 2> "$D/err" || { echo "no lease"; exit 1; }
LID=$(grep -oE 'lease [0-9a-f]{8}' "$D/err" | grep -oE '[0-9a-f]{8}$' | tail -1)
python3 "$D/nosolicit.py" "$D/rows.tsv" "$(cat "$D/url")" "$LOG"; [ "$(wc -l < "$D/rows.tsv")" -le 1 ] && { rm -f "$D/url"; vpn-proxy release "$LID" >/dev/null 2>&1; echo "all rows nosolicit"; exit 0; }
$K delete job drover-r75i --ignore-not-found --wait=true >/dev/null; $K delete configmap drover-r75i --ignore-not-found >/dev/null; $K delete secret drover-proxy-r75i --ignore-not-found >/dev/null
$K create configmap drover-r75i --from-file=rows.tsv="$D/rows.tsv" --from-file=contact-config.json="$D/config.json" >/dev/null
EXIT=$(curl -s -m 20 -x "$(cat "$D/url")" https://api.ipify.org || echo unknown)
$K create secret generic drover-proxy-r75i --from-literal=DROVER_PROXY="$(cat "$D/url")" >/dev/null; rm -f "$D/url"
sed -e "s#name: drover-outreach#name: drover-r75i#g; s#name: drover-proxy}#name: drover-proxy-r75i}#" \
    -e "s#image: .*drover/worker:.*#image: 192.168.1.168:32000/drover/worker:2026-12-08a#" \
    -e "s#priorityClassName: drover-batch#priorityClassName: business-outreach#; s#memory: 2Gi}#memory: 1536Mi}#g" \
    -e "s#completions: 4#completions: 3#; s#parallelism: 4#parallelism: 1#; s#maxFailedIndexes: 4#maxFailedIndexes: 3#; s#DROVER_SHARDS, value: \"4\"#DROVER_SHARDS, value: \"3\"#" \
    -e "s#--config /lane/contact-config.json#--config /lane/contact-config.json --row-wall 1500#" \
    -e "s#^  completions:#  activeDeadlineSeconds: $(python3 /mnt/nas/data/code/drover/drover/outreach/lanes/winend.py America/Toronto America/Vancouver Europe/London Australia/Sydney Australia/Perth Pacific/Auckland)\n  completions:#" \
    /mnt/nas/data/code/drover/drover/k8s/outreach-job.yaml | $K apply -f - >/dev/null || exit 1
# Ben #business-outreach 11-20 09:37 lane order: 1 toyf+toy signups, 2 inkf+ink signups, 3 OTS, 4 r75+pb signups, 5 re, 6 r82 spare only. r82 is spare-only: suspend it if Pending while this lane runs.
HELD=$($K get pods -l job-name --field-selector=status.phase=Pending -o jsonpath='{range .items[*]}{.metadata.labels.job-name}{"\n"}{end}' 2>/dev/null | grep -E '^drover-r82$' | sort -u)
for j in $HELD; do $K patch job "$j" --type=merge -p '{"spec":{"suspend":true}}' >/dev/null; done
trap 'for j in $HELD; do $K patch job "$j" --type=merge -p "{\"spec\":{\"suspend\":false}}" >/dev/null; done' EXIT
cap() { { if [ "${LANE_K:-}" = barn ]; then python3 /mnt/nas/data/code/drover/drover/outreach/joblogs.py drover-r75i; else $K logs -l job-name=drover-r75i; fi; } 2>/dev/null | grep '^ROW ' | cut -c5- | python3 /mnt/nas/data/code/drover/drover/outreach/capskip.py filter >> "$D/rows.all"; }
: > "$D/rows.all"; rm -f "$D/written"
# done rows are written every poll (business-3 10-30 13:27), so a killed shard loses nothing already submitted
post() { cap; python3 "$D/post.py" "$D/rows.all" "$LOG" "$D/written"; }
n=0
until $K get job drover-r75i -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do $K get pods -l job-name=drover-r75i --field-selector=status.phase=Failed -o name 2>/dev/null | while read p; do [ -s "$D/failed-${p##*/}.log" ] || $K logs ${p#pod/} --tail=80 > "$D/failed-${p##*/}.log" 2>&1; done; post; sleep 30; n=$((n+1)); if [ "${LANE_K:-}" = barn ] && [ $n -eq 30 ] && ! $K get pods -l job-name=drover-r75i --no-headers 2>/dev/null | grep -qE 'Running|Completed|Error'; then { date; $K describe pods -l job-name=drover-r75i | grep -E 'FailedScheduling' | tail -2; } > "$D/pods.log" 2>&1; $K delete job drover-r75i >/dev/null; $K delete secret drover-proxy-r75i >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true; echo "BARN-UNSCHEDULABLE: no pod scheduled in 15 min: $(tail -1 "$D/pods.log" | cut -c1-200)"; exit 3; fi; done
post; rm -f "$D/written"
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/exitledger.py "$D/rows.all" r75i "$EXIT"
$K logs -l job-name=drover-r75i --tail=40 --prefix --max-log-requests=10 > "$D/pods.log" 2>&1  # why a shard failed (11-09: six jobs died together at 08:50, cause unread)
$K delete job drover-r75i >/dev/null; $K delete secret drover-proxy-r75i >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true  # rc 3 = lease already reaped (run outlived its 90m lease), not a lane failure
