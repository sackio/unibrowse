#!/bin/bash
# OTS town contact rerun (business-3 10-29 20:16; Ben #business-outreach 20:15): VPN, captcha solving ON, 150/day.
# Queue = keys whose LATEST row is captcha|captcha:blocked (contact-requests.tsv) or unsure|captcha (data/ots-contact-forms.tsv).
# Status is written back onto that latest row in both files. Groton excluded.
set -u; D=$(cd "$(dirname "$0")" && pwd); umask 077
exec 9>"$D/.lock"; flock -n 9 || { echo "lane busy: a run is already in progress"; exit 0; }  # day and off-hours runs must not overlap (duplicate sends)
B=/mnt/nas/data/code/business/outreach; O=$B/data; LOG=$O/browser-log.tsv; DONE=$O/ots-forms-done.tsv
K="/mnt/nas/data/code/drover/drover/outreach/lanes/kl.sh"  # office docker, cluster seat 11-06 09:37 (was barn kubectl)
[ "${LANE_K:-}" = barn ] && K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"  # LANE_K=barn: barn drover-batch (evenings/weekends, Ben a0lp 11-08)
[ -f "$DONE" ] || printf 'date\tkey\turl\tstatus\tnote\n' > "$DONE"
python3 - "$B" "$DONE" <<'PY' > "$D/rows.tsv" || { echo "ROWS-BUILD-FAILED: row builder crashed (traceback above); nothing sent"; exit 1; }  # unibrowse 11-21: was masked as 'no send window' 11-12..11-18
import csv, sys, time, os
B, DONE = sys.argv[1:3]
dl = list(open(DONE))[1:]
# retry.keys (one key per line): errored rows re-queued after a code fix (Ben #unibrowse-v2 11-03 15:00); consumed by this run
RK = os.environ.get('RETRY_KEYS', ''); RT = {l.strip() for l in open(RK) if l.strip()} if RK and os.path.exists(RK) else set()
skip = {l.split('\t')[1] for l in dl if '\t' in l} - RT  # a tab-less done line (11-12..18) crashed every run
left = 150 - sum(l.startswith(time.strftime('%Y-%m-%d')) for l in dl)
ch = {r['node_id']: r['town_slug'] for r in csv.DictReader(open('/mnt/nas/data/code/sourcery/gtm/exports/maker/contact_channels.csv'))}
if os.path.exists(f'{B}/recrawl.tsv'):
    for r in csv.DictReader(open(f'{B}/recrawl.tsv'), delimiter='\t'): ch.setdefault(r['key'], r['town_slug'])
tw = {r[2]: r[0].split(',')[0].strip() for r in csv.reader(open('/mnt/nas/data/code/maker/site/data/towns-us.tsv'), delimiter='\t') if len(r) > 2}
q = {}
last = {r['key']: r for r in csv.DictReader(open(f'{B}/contact-requests.tsv'), delimiter='\t')}
for k, r in last.items():
    if r['status'] in ('captcha', 'captcha:blocked', 'drover:unlogged-1030') or k in RT: q[k] = (r['note'], r['address'], tw.get(ch.get(k), ''), ch.get(k, ''), r['status'].startswith('drover:unlogged'))
last = {r['key']: r for r in csv.DictReader(open(f'{B}/data/ots-contact-forms.tsv'), delimiter='\t')}
for k, r in last.items():
    if (r['status'] in ('unsure', 'captcha', 'drover:unlogged-1030') or k in RT) and k not in q: q[k] = (r['url'], r['address'], r['town'], '', r['status'].startswith('drover:unlogged'))
# business-3 10-31 09:10: town forms that are police, emergency, complaint, permit, records or newsletter pages -> noform, never submitted
import re
BADTOWN=re.compile(r'police(?!museum|historic|-museum|-historic)|sheriff|emergency|/oem|complaint|concern|report-a|permit|records?-request|public-records|/records|foia|foil|newsletter|list\.aspx|notify-?me|subscri|e-?news|criminal|code-enforcement|violation', re.I)
print('url\taddress\tfirst\tlast\tkey\ttown\tsubject\tmessage')
for k, (u, a, t, slug, late) in sorted(q.items(), key=lambda kv: (kv[1][4], kv[0])):  # unlogged-1030 rows last (business-3 10-30)
    if k in skip or left <= 0 or not t or not u.startswith('http'): continue
    if 'groton' in (a + t + slug).lower(): continue
    if BADTOWN.search(u): open(DONE,'a').write(f"{time.strftime('%Y-%m-%d')}\t{k}\t{u}\tnoform\twrong-form(police/emergency/complaint/permit/records/newsletter)\n"); continue
    left -= 1
    print('\t'.join([u, a, 'Our Town', 'Store', f"ots|{k}|{u}", t, '', '']))
PY
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/asciify.py "$D/rows.tsv"
python3 /mnt/nas/data/code/drover/drover/outreach/capskip.py drop "$D/rows.tsv"  # business-2 11-10: captcha-gated rows skipped while the solver cap holds
[ -n "${RETRY_KEYS:-}" ] && python3 /mnt/nas/data/code/drover/drover/outreach/lanes/nobuy.py "$D/rows.tsv" "$RETRY_KEYS"  # business-2 11-23: retries never buy a solve
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/tzcol.py "$D/rows.tsv" || { echo "no send window open (recipient-local Mon-Fri 08:30-11:30/13:00-15:30)"; exit 0; }
N=$(($(wc -l < "$D/rows.tsv") - 1)); echo "rows $N"; [ "$N" -gt 0 ] || exit 0
LEASE_HOLDER=thread-unibrowse-2 vpn-proxy lease us 240 > "$D/url" 2> "$D/err" || { echo "no lease"; exit 1; }
LID=$(grep -oE 'lease [0-9a-f]{8}' "$D/err" | grep -oE '[0-9a-f]{8}$' | tail -1)
$K delete job drover-ots --ignore-not-found --wait=true >/dev/null; $K delete configmap drover-ots --ignore-not-found >/dev/null; $K delete secret drover-proxy-ots --ignore-not-found >/dev/null
$K create configmap drover-ots --from-file=rows.tsv="$D/rows.tsv" --from-file=contact-config.json="$D/config.json" >/dev/null
EXIT=$(curl -s -m 20 -x "$(cat "$D/url")" https://api.ipify.org || echo unknown)
$K create secret generic drover-proxy-ots --from-literal=DROVER_PROXY="$(cat "$D/url")" >/dev/null; rm -f "$D/url"
sed -e "s#name: drover-outreach#name: drover-ots#g; s#name: drover-proxy}#name: drover-proxy-ots}#" \
    -e "s#image: .*drover/worker:.*#image: 192.168.1.168:32000/drover/worker:2026-11-23cb4#" \
    -e "s#priorityClassName: drover-batch#priorityClassName: business-outreach#; s#memory: 2Gi}#memory: 1536Mi}#g" \
    -e "s#completions: 4#completions: 3#; s#parallelism: 4#parallelism: 3#; s#maxFailedIndexes: 4#maxFailedIndexes: 3#; s#DROVER_SHARDS, value: \"4\"#DROVER_SHARDS, value: \"3\"#" \
    -e "s#--config /lane/contact-config.json#--config /lane/contact-config.json --row-wall 1500#" \
    -e "s#^  completions:#  activeDeadlineSeconds: $(python3 /mnt/nas/data/code/drover/drover/outreach/lanes/winend.py America/New_York America/Los_Angeles)\n  completions:#" \
    /mnt/nas/data/code/drover/drover/k8s/outreach-job.yaml | $K apply -f - >/dev/null || exit 1
# Ben #business-outreach 11-20 10:03 lane order: 1 toyf+toy signups, 2 OTS, 3 inkf+ink signups, 4 r75+pb signups, 5 re, 6 r82 spare only. Suspend lower-ranked Pending Jobs while this lane runs; resume them on exit.
HELD=$($K get pods -l job-name --field-selector=status.phase=Pending -o jsonpath='{range .items[*]}{.metadata.labels.job-name}{"\n"}{end}' 2>/dev/null | grep -E '^drover-(inkf|r75|r75i|r82|signups-.*)$' | sort -u)
for j in $HELD; do $K patch job "$j" --type=merge -p '{"spec":{"suspend":true}}' >/dev/null; done
trap 'for j in $HELD; do $K patch job "$j" --type=merge -p "{\"spec\":{\"suspend\":false}}" >/dev/null; done' EXIT
JL="python3 /mnt/nas/data/code/drover/drover/outreach/joblogs.py drover-ots"; [ "${LANE_K:-}" = barn ] || JL="$K logs -l job-name=drover-ots"  # joblogs.py reads barn only
cap() { $JL 2>/dev/null | grep '^ROW ' | cut -c5- | python3 /mnt/nas/data/code/drover/drover/outreach/capskip.py filter >> "$D/rows.all"; }
: > "$D/rows.all"; rm -f "$D/written"; n=0
# done/log rows are written every poll (business-3 10-30 13:27); the status write-back below still runs once at the end
post() { cap; python3 "$D/post.py" "$D/rows.all" "$LOG" "$DONE" "$D/written"; }
until $K get job drover-ots -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do
  post; sleep 30; n=$((n+1))
  # unibrowse 11-20: barn full -> pods sat Pending until activeDeadline and the run returned 0 rows silently.
  # After 15 min with no pod Running on barn, keep the scheduler events, tear down, and exit for lanecron's office fallback.
  if [ "${LANE_K:-}" = barn ] && [ $n -eq 30 ] && ! $K get pods -l job-name=drover-ots --no-headers 2>/dev/null | grep -qE 'Running|Completed|Error'; then
    { date; $K describe pods -l job-name=drover-ots | grep -E 'FailedScheduling' | tail -2; } > "$D/pods.log" 2>&1
    $K delete job drover-ots >/dev/null; $K delete secret drover-proxy-ots >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true
    echo "BARN-UNSCHEDULABLE: no pod scheduled in 15 min: $(tail -1 "$D/pods.log" | cut -c1-200)"; exit 3; fi
  [ $((n % 100)) -eq 0 ] && vpn-proxy renew "$LID" 240 >/dev/null 2>&1; done
post; rm -f "$D/written"; sort -u "$D/rows.all" > "$D/rows.jsonl"
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/exitledger.py "$D/rows.all" ots "$EXIT"
python3 - "$D/rows.jsonl" "$LOG" "$DONE" "$B" <<'PY'
import json, sys, time, csv, collections, os
src, LOG, DONE, B = sys.argv[1:5]; d = time.strftime('%Y-%m-%d'); res = {}
for l in open(src):  # log + done rows were already written by post.py
    r = json.loads(l); _, k, u = r['key'].split('|', 2); st = r['status']; n = r['note']
    x = (st if st in ('submitted', 'noform') else 'failed:timeout-typing' if 'row wall' in n
         else 'failed:no-confirmation-may-have-sent' if 'no confirmation' in n
         else 'failed:required-field-not-sent' if 'required' in n
         else 'failed:no-confirmation-may-have-sent' if st == 'unsure' or 'may have submitted' in n else 'blocked' if 'captcha' in n else 'failed:' + st)
    res[k] = x
def wb(path):  # status onto the LATEST row per key; atomic replace
    rows = list(csv.reader(open(path), delimiter='\t')); h = rows[0]; ki, si = h.index('key'), h.index('status')
    lastidx = {r[ki]: i for i, r in enumerate(rows[1:], 1) if len(r) > si}
    for k, x in res.items():
        if k in lastidx: rows[lastidx[k]][si] = 'submitted:captcha' if x == 'submitted' else 'drover:' + x
    t = path + '.tmp'; csv.writer(open(t, 'w', newline=''), delimiter='\t', lineterminator='\n').writerows(rows); os.replace(t, path)
wb(f'{B}/contact-requests.tsv'); wb(f'{B}/data/ots-contact-forms.tsv')
c = collections.Counter(res.values()); print(len(res), dict(c))
PY
# unibrowse 11-21: a job that returned no ROW lines (11-19 x2) says why BEFORE the pods are reaped: job conditions, pod phases, scheduler events, ledger files.
if [ ! -s "$D/rows.jsonl" ]; then UID_=$($K get job drover-ots -o jsonpath='{.metadata.uid}' 2>/dev/null)
  { date; $K get job drover-ots -o jsonpath='{range .status.conditions[*]}{.type}={.reason}: {.message}{"\n"}{end}'; $K get pods -l job-name=drover-ots -o wide; $K describe pods -l job-name=drover-ots | grep -E 'Warning|Failed|BackOff|Evicted|OOM' | tail -8; ls -la /mnt/nas/data/code/business/outreach/data/drover-ledger/drover-ots-$UID_-* 2>&1; } > "$D/zero-rows.log" 2>&1
  echo "ZERO-ROWS: $($K get job drover-ots -o jsonpath='{.status.conditions[*].reason}' 2>/dev/null) pods=[$($K get pods -l job-name=drover-ots --no-headers 2>/dev/null | awk '{print $3}' | sort | uniq -c | tr -s ' ' | tr '\n' ' ')] ledger=$(ls /mnt/nas/data/code/business/outreach/data/drover-ledger/drover-ots-$UID_-*.rows 2>/dev/null | wc -l); detail $D/zero-rows.log"; fi
{ $K logs -l job-name=drover-ots --tail=40 --prefix --max-log-requests=10; [ "${LANE_K:-}" = barn ] && $K describe job drover-ots | sed -n "/Events/,\$p"; } > "$D/pods.log" 2>&1  # why a shard failed (11-09: six jobs died together at 08:50, cause unread)
$K delete job drover-ots >/dev/null; $K delete secret drover-proxy-ots >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true  # rc 3 = lease already reaped (run outlived its 90m lease), not a lane failure
