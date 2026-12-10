#!/bin/bash
# realf: OTS realtor closing-gift contact forms (Ben in business 12-09 15:12; text ACCEPTED business/a1bn); 50 per weekday max
set -u; D=$(cd "$(dirname "$0")" && pwd); umask 077
exec 9>"$D/.lock"; flock -n 9 || { echo "lane busy: a run is already in progress"; exit 0; }  # day and off-hours runs must not overlap (duplicate sends)
O=/mnt/nas/data/code/business/outreach/data; LOG=$O/browser-log.tsv
K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"  # barn again, priorityClass drover-batch (cluster 11-08 10:31, step 1: 4 pods); office docker runner kept as run.sh.office
[ "${LANE_K:-}" = office ] && K="/mnt/nas/data/code/drover/drover/outreach/lanes/kl.sh"  # 11-20: lanecron office fallback
python3 - "$O" <<'PY' > "$D/rows.tsv"
import csv, sys, os
import time
dl=list(open(f'{sys.argv[1]}/realf-forms-done.tsv'))[1:]
RK=os.environ.get('RETRY_KEYS',''); RT=set(open(RK).read().split()) if RK and os.path.exists(RK) else set(); skip={l.split('\t')[1] for l in dl}-RT;  # RETRY_KEYS: errored orgs re-run after a fix (Ben #unibrowse-v2 11-03 15:00)
import re
sys.path.insert(0,'/mnt/nas/data/code/drover/drover/outreach'); import capskip; CK=capskip.keys()
AM=str.maketrans({'\u2019':"'",'\u2018':"'",'\u201c':'"','\u201d':'"','\u2014':'-','\u2013':'-','\u00b7':'-','\u2026':'.','\u00a0':' '})
today=time.strftime('%Y-%m-%d'); left=50-sum(1 for l in dl if l.startswith(today)); seen=set()  # <=50 per weekday (Ben a0tt via business-2 11-18)
#  # per-RUN batch, not a daily cap: one job's configmap holds <3 MB (11-09: 18,987 rows refused). no daily cap: 500/day is a floor, not a cap (business 11-08 16:38, Ben a0ll 'try every form we can'); r75intl runs first
print('url\taddress\tfirst\tlast\tkey\ttown\tsubject\tmessage\tcompany')
SKN={s.strip() for s in skip}
import urllib.request
def lp(u):
    try:
        q=urllib.request.Request(u, headers={'User-Agent':'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36'})
        with urllib.request.urlopen(q, timeout=8) as h: return 'luxury presence' in (h.headers.get('x-powered-by') or '').lower()
    except Exception: return False
for j, r in enumerate(csv.DictReader(open(f'{sys.argv[1]}/ots-realtor-forms.tsv'), delimiter='\t')):
    if r['org'].replace('\u2019',"'").replace('\u2018',"'").split('|')[0].strip() in SKN or r['org'] in seen or left<=0: continue
    u0=r['form_url'].strip()
    if f"realf|{r['org']}|{u0}" in CK: continue  # 11-18: captcha-gated and non-ASCII rows filled the 1500 batch, so 0 sent for days
    if re.search(r'[^\x00-\x7f]', (r['subject']+r['message']+u0).translate(AM)): continue  # dedupe on org; 500/day (Ben a0ll 11-08 10:29)
    if os.environ.get('LP_SKIP') == '1' and lp(u0):  # off since drover@709ae0c presses LP's Turnstile; business-2 12-10: Luxury Presence submit fires no request; held as skip-lp (re-queue with RETRY_KEYS once drover handles it)
        open(f'{sys.argv[1]}/realf-forms-done.tsv','a').write(f"{today}\t{r['org']}\tskip-lp\tx-powered-by: Luxury Presence\n"); continue
    seen.add(r['org']); left-=1
    u = r['form_url'].strip()
    pass
    print('\t'.join([u, 'hello@getourtownstore.com', 'Jamie', 'Our Town Store', f"realf|{r['org']}|{u}", r['org'], r['subject'], r['message'], 'Our Town Store']))
PY
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/asciify.py "$D/rows.tsv"
python3 /mnt/nas/data/code/drover/drover/outreach/capskip.py drop "$D/rows.tsv"  # business-2 11-10: captcha-gated rows skipped while the solver cap holds
[ -n "${RETRY_KEYS:-}" ] && python3 /mnt/nas/data/code/drover/drover/outreach/lanes/nobuy.py "$D/rows.tsv" "$RETRY_KEYS"  # business-2 11-23: retries never buy a solve
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/tzcol.py "$D/rows.tsv" || { echo "no send window open (recipient-local Mon-Fri 08:30-11:30/13:00-15:30)"; exit 0; }
if [ "${LANE_K:-}" = office ]; then python3 /mnt/nas/data/code/drover/drover/outreach/lanes/officefit.py "$D/rows.tsv" || { echo "no send window open"; exit 0; }; fi  # office docker has no deadline or per-row tz gate
echo "rows $(($(wc -l < "$D/rows.tsv") - 1))"
LEASE_HOLDER=thread-unibrowse-2 vpn-proxy lease us 90 > "$D/url" 2> "$D/err" || { echo "no lease"; exit 1; }
LID=$(grep -oE 'lease [0-9a-f]{8}' "$D/err" | grep -oE '[0-9a-f]{8}$' | tail -1)
$K delete job drover-realf --ignore-not-found --wait=true >/dev/null; $K delete configmap drover-realf --ignore-not-found >/dev/null; $K delete secret drover-proxy-realf --ignore-not-found >/dev/null
$K create configmap drover-realf --from-file=rows.tsv="$D/rows.tsv" --from-file=contact-config.json="$D/config.json" >/dev/null
EXIT=$(curl -s -m 20 -x "$(cat "$D/url")" https://api.ipify.org || echo unknown)  # per-exit block-rate ledger (business 11-08 10:32)
$K create secret generic drover-proxy-realf --from-literal=DROVER_PROXY="$(cat "$D/url")" >/dev/null; rm -f "$D/url"
sed -e "s#name: drover-outreach#name: drover-realf#g; s#name: drover-proxy}#name: drover-proxy-realf}#" \
    -e "s#image: .*drover/worker:.*#image: 192.168.1.168:32000/drover/worker:2026-12-10lp#" \
    -e "s#priorityClassName: drover-batch#priorityClassName: business-outreach#" \
    -e "s#memory: 2Gi}#memory: 1536Mi}#g; s#completions: 4#completions: 2#; s#parallelism: 4#parallelism: 2#; s#maxFailedIndexes: 4#maxFailedIndexes: 2#; s#DROVER_SHARDS, value: \"4\"#DROVER_SHARDS, value: \"2\"#" \
    -e "s#--config /lane/contact-config.json#--config /lane/contact-config.json --row-wall 1500#" \
    -e "s#^  completions:#  activeDeadlineSeconds: $(python3 /mnt/nas/data/code/drover/drover/outreach/lanes/winend.py America/New_York America/Los_Angeles)\n  completions:#" \
    /mnt/nas/data/code/drover/drover/k8s/outreach-job.yaml | $K apply -f - >/dev/null || exit 1
# Ben #business-outreach 11-20 10:03 lane order: 1 toyf+toy signups, 2 OTS, 3 realf+ink signups, 4 r75+pb signups, 5 re, 6 r82 spare only. Suspend lower-ranked Pending Jobs while this lane runs; resume them on exit.
HELD=$($K get pods -l job-name --field-selector=status.phase=Pending -o jsonpath='{range .items[*]}{.metadata.labels.job-name}{"\n"}{end}' 2>/dev/null | grep -E '^drover-(r75|r75i|r82|signups-.*)$' | sort -u)
for j in $HELD; do $K patch job "$j" --type=merge -p '{"spec":{"suspend":true}}' >/dev/null; done
trap 'for j in $HELD; do $K patch job "$j" --type=merge -p "{\"spec\":{\"suspend\":false}}" >/dev/null; done' EXIT
# No office fallback (system 11-08 18:40: office CPU saturated by 3 lane shards, zombie chromes). The job waits
# on barn; activeDeadlineSeconds ends it at the window close if it never places.
cap() { { if [ "${LANE_K:-}" = barn ]; then python3 /mnt/nas/data/code/drover/drover/outreach/joblogs.py drover-realf; else $K logs -l job-name=drover-realf; fi; } 2>/dev/null | grep '^ROW ' | cut -c5- | python3 /mnt/nas/data/code/drover/drover/outreach/capskip.py filter >> "$D/rows.all"; }
: > "$D/rows.all"; rm -f "$D/written"
# done rows are written every poll (business-3 10-30 13:27), so a killed shard loses nothing already submitted
post() { cap; python3 "$D/post.py" "$D/rows.all" "$LOG" "$D/written"; python3 /mnt/nas/data/code/drover/drover/outreach/lanes/prunekeys.py "$D/rows.tsv" "$O/ots-realtor-forms.tsv" >/dev/null 2>&1 || true; }  # orgs pruned mid-run are skipped by lane.py (business-2 11-23)
n=0
until $K get job drover-realf -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do $K get pods -l job-name=drover-realf --field-selector=status.phase=Failed -o name 2>/dev/null | while read p; do [ -s "$D/failed-${p##*/}.log" ] || $K logs ${p#pod/} --tail=80 > "$D/failed-${p##*/}.log" 2>&1; done; post; sleep 30; n=$((n+1)); if [ "${LANE_K:-}" = barn ] && [ $n -eq 30 ] && ! $K get pods -l job-name=drover-realf --no-headers 2>/dev/null | grep -qE 'Running|Completed|Error'; then { date; $K describe pods -l job-name=drover-realf | grep -E 'FailedScheduling' | tail -2; } > "$D/pods.log" 2>&1; $K delete job drover-realf >/dev/null; $K delete secret drover-proxy-realf >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true; echo "BARN-UNSCHEDULABLE: no pod scheduled in 15 min: $(tail -1 "$D/pods.log" | cut -c1-200)"; exit 3; fi; done
post; rm -f "$D/written"
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/exitledger.py "$D/rows.all" realf "$EXIT"
{ $K get job drover-realf -o jsonpath='{.status}'; echo; $K get pods -l job-name=drover-realf -o wide; $K get events --sort-by=.lastTimestamp | grep drover-realf | tail -20; } > "$D/events.log" 2>&1  # 11-18: toyf ended with 0 rows and no trace
$K logs -l job-name=drover-realf --tail=40 --prefix --max-log-requests=10 > "$D/pods.log" 2>&1  # why a shard failed (11-09: six jobs died together at 08:50, cause unread)
$K delete job drover-realf >/dev/null; $K delete secret drover-proxy-realf >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true  # rc 3 = lease already reaped (run outlived its 90m lease), not a lane failure
