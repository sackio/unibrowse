#!/bin/bash
# r75 Pushbuild contact-form pitch (Ben #business-outreach 13:15 a93 + 13:20 a94): VPN, solver on, <=200/day (business-2 11-04 10:50, Ben 10:46) (Ben 10-30 12:01), dedupe on org.
set -u; D=$(cd "$(dirname "$0")" && pwd); umask 077
exec 9>"$D/.lock"; flock -n 9 || { echo "lane busy: a run is already in progress"; exit 0; }  # day and off-hours runs must not overlap (duplicate sends)
O=/mnt/nas/data/code/business/outreach/data; LOG=$O/browser-log.tsv
K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"  # barn again, priorityClass drover-batch (cluster 11-08 10:31, step 1: 4 pods); office docker runner kept as run.sh.office
[ "${LANE_K:-}" = office ] && K="/mnt/nas/data/code/drover/drover/outreach/lanes/kl.sh"  # 11-20: lanecron office fallback
python3 - "$O" <<'PY' > "$D/rows.tsv"
import csv, sys, os
import time
dl=list(open(f'{sys.argv[1]}/r75-forms-done.tsv'))[1:]
RK=os.environ.get('RETRY_KEYS',''); RT=set(open(RK).read().split()) if RK and os.path.exists(RK) else set(); skip={l.split('\t')[1] for l in dl}-RT;  # RETRY_KEYS: errored orgs re-run after a fix (Ben #unibrowse-v2 11-03 15:00)
import re
sys.path.insert(0,'/mnt/nas/data/code/drover/drover/outreach'); import capskip; CK=capskip.keys()
O_=sys.argv[1]; SHOP={l.split('\t')[0] for l in open(f'{O_}/drover-formcheck.tsv') if l.split('\t')[3:4]==['Shopify']}  # business-2 11-24: 51/56 r75f rows were Shopify hcaptcha forms, paid solves are off -> skip Shopify before picking
SHOP|={l.split('\t')[2] for l in open(f'{O_}/drover-signups-done.tsv') if 'shopify contact form' in l}
SHOP|={l.split('\t')[1].split(':',1)[-1] for l in open(f'{O_}/r75-forms-done.tsv') if 'shopify contact form' in l}
def shop(u): h=u.split('/')[2].lower() if '//' in u else ''; h=h[4:] if h.startswith('www.') else h; return '/pages/contact' in u or h in SHOP
AM=str.maketrans({'\u2019':"'",'\u2018':"'",'\u201c':'"','\u201d':'"','\u2014':'-','\u2013':'-','\u00b7':'-','\u2026':'.','\u00a0':' ','\u00a2':' cents'})  # unibrowse 12-10: er: award rows say 14.69¢; asciify maps it too
sys.path.insert(0,'/mnt/nas/data/code/drover/drover/outreach/lanes'); import pbcap; PBL=pbcap.left('pb:')
left=1500; seen=set()  # per-RUN batch, not a daily cap: one job's configmap holds <3 MB (11-09: 18,987 rows refused). no daily cap: 500/day is a floor, not a cap (business 11-08 16:38, Ben a0ll 'try every form we can'); r75intl runs first
print('url\taddress\tfirst\tlast\tkey\ttown\tsubject\tmessage')
import itertools; AW=f'{sys.argv[1]}/awards-forms.tsv'  # business-2 11-30: awards rows live in their own file, because r40_r41_send.py rewrites r75-forms.tsv every cycle; read first so 23k pb rows don't starve them
SKN={s.strip() for s in skip}
for j, r in enumerate(itertools.chain(*(csv.DictReader(open(f), delimiter='\t') for f in [x for x in (AW, f'{sys.argv[1]}/elec-awards-forms.tsv', f'{sys.argv[1]}/ink-lanes-forms.tsv', f'{sys.argv[1]}/wws-forms.tsv') if os.path.exists(x)] + [f'{sys.argv[1]}/r75-forms.tsv']))):
    if r['org'].replace('\u2019',"'").replace('\u2018',"'").split('|')[0].strip() in SKN or r['org'] in seen or left<=0: continue
    u0=r['form_url'].strip()
    if f"r75|{r['org']}|{u0}" in CK: continue
    if shop(u0): continue  # 11-18: captcha-gated and non-ASCII rows filled the 1500 batch, so 0 sent for days
    if re.search(r'[^\x00-\x7f]', (r['subject']+r['message']+u0).translate(AM)): continue  # dedupe on org; 500/day (Ben a0ll 11-08 10:29)
    if pbcap.is_pb(r['org']):  # business ASSIGN 12-09: pb/pbi forms capped per day (pbcap.py, data/pb-forms-cap)
        if PBL <= 0 or pbcap.broken(r['message']): continue
        PBL -= 1
    seen.add(r['org']); left-=1
    u = r['form_url'].strip()
    pass
    who = {'sh:': ['hello@getsharpest.com', 'Drew', 'Ellis'], 're:': ['hello@returnedequity.com', 'Returned', 'Equity'], 'at:': ['hello@appliancetroubleshoot.com', 'Alex', 'Reyes'], 'in:': ['hello@inklingbook.com', 'Riley', 'Hart'], 'ot:': ['hello@ourtownstore.com', 'Jamie', 'Our Town Store'], 'sc:': ['hello@sceneclip.com', 'SceneClip', 'Team'], 'mi:': ['hello@memeidea.com', 'Meme Idea', 'Team'], 'er:': ['hello@electricityratewatch.com', 'Morgan', 'Lane'], 'ww:': ['hello@getwhereweserved.com', 'Ellen', 'Hayes']}.get(r['org'][:3], ['hello@pushbuild.com', 'Sam', 'Ortiz'])  # sh: = Sharpest awards forms (Ben a1k 11-30 22:34)
    print('\t'.join([u] + who + [f"r75|{r['org']}|{u}", r['org'], r['subject'], r['message']]))
PY
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/asciify.py "$D/rows.tsv"
python3 /mnt/nas/data/code/drover/drover/outreach/capskip.py drop "$D/rows.tsv"  # business-2 11-10: captcha-gated rows skipped while the solver cap holds
[ -n "${RETRY_KEYS:-}" ] && python3 /mnt/nas/data/code/drover/drover/outreach/lanes/nobuy.py "$D/rows.tsv" "$RETRY_KEYS"  # business-2 11-23: retries never buy a solve
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/tzcol.py "$D/rows.tsv" || { echo "no send window open (recipient-local Mon-Fri 08:30-11:30/13:00-15:30)"; exit 0; }
echo "rows $(($(wc -l < "$D/rows.tsv") - 1))"
# business-2 11-21 09:35: r75 off office (apis bid sweeps need the slot) -> worker16, taking signup slot 6 (worker16 max 7, quantum-library 11-20)
exec 8>/tmp/drover-signups-w16-6.lock; flock -w 5400 8 || { echo "worker16 slot 6 busy for 90 min"; exit 0; }
LEASE_HOLDER=thread-unibrowse-2 vpn-proxy lease us 90 > "$D/url" 2> "$D/err" || { echo "no lease"; exit 1; }
LID=$(grep -oE 'lease [0-9a-f]{8}' "$D/err" | grep -oE '[0-9a-f]{8}$' | tail -1)
$K delete job drover-r75 --ignore-not-found --wait=true >/dev/null; $K delete configmap drover-r75 --ignore-not-found >/dev/null; $K delete secret drover-proxy-r75 --ignore-not-found >/dev/null
$K create configmap drover-r75 --from-file=rows.tsv="$D/rows.tsv" --from-file=contact-config.json="$D/config.json" >/dev/null
EXIT=$(curl -s -m 20 -x "$(cat "$D/url")" https://api.ipify.org || echo unknown)  # per-exit block-rate ledger (business 11-08 10:32)
$K create secret generic drover-proxy-r75 --from-literal=DROVER_PROXY="$(cat "$D/url")" >/dev/null; rm -f "$D/url"
# 12-07 (unibrowse, business-2 msgs 00802a9e/ecad3929): parallelism 1 -> 5; 1 pod serial ran 32 rows/h and left at:/er: award rows queued behind pb.
# 12-03: 2Gi/3Gi as lcf (12-01) after drover-r75-0 OOMKilled at 1536Mi.
sed -e "s#name: drover-outreach#name: drover-r75#g; s#name: drover-proxy}#name: drover-proxy-r75}#" \
    -e "s#image: .*drover/worker:.*#image: 192.168.1.168:32000/drover/worker:2026-12-08a#" \
    -e "s#priorityClassName: drover-batch#priorityClassName: business-outreach#" \
    -e "s#requests: {cpu: \"1\", memory: 1536Mi}#requests: {cpu: \"1\", memory: 2Gi}#; s#limits: {cpu: \"1\", memory: 1536Mi}#limits: {cpu: \"1\", memory: 3Gi}#; s#completions: 4#completions: 6#; s#parallelism: 4#parallelism: 5#; s#maxFailedIndexes: 4#maxFailedIndexes: 6#; s#DROVER_SHARDS, value: \"4\"#DROVER_SHARDS, value: \"6\"#" \
    -e "s#--config /lane/contact-config.json#--config /lane/contact-config.json --row-wall 1500#" \
    -e "s#^  completions:#  activeDeadlineSeconds: $(python3 /mnt/nas/data/code/drover/drover/outreach/lanes/winend.py America/New_York America/Los_Angeles)\n  completions:#" \
    /mnt/nas/data/code/drover/drover/k8s/outreach-job.yaml | $K apply -f - >/dev/null || exit 1
# Ben #business-outreach 11-20 09:37 lane order: 1 toyf+toy signups, 2 inkf+ink signups, 3 OTS, 4 r75+pb signups, 5 re, 6 r82 spare only. r82 is spare-only: suspend it if Pending while this lane runs.
HELD=$($K get pods -l job-name --field-selector=status.phase=Pending -o jsonpath='{range .items[*]}{.metadata.labels.job-name}{"\n"}{end}' 2>/dev/null | grep -E '^drover-r82$' | sort -u)
for j in $HELD; do $K patch job "$j" --type=merge -p '{"spec":{"suspend":true}}' >/dev/null; done
trap 'for j in $HELD; do $K patch job "$j" --type=merge -p "{\"spec\":{\"suspend\":false}}" >/dev/null; done' EXIT
# No office fallback (system 11-08 18:40: office CPU saturated by 3 lane shards, zombie chromes). The job waits
# on barn; activeDeadlineSeconds ends it at the window close if it never places.
cap() { { if [ "${LANE_K:-}" = barn ]; then python3 /mnt/nas/data/code/drover/drover/outreach/joblogs.py drover-r75; else $K logs -l job-name=drover-r75; fi; } 2>/dev/null | grep '^ROW ' | cut -c5- | python3 /mnt/nas/data/code/drover/drover/outreach/capskip.py filter >> "$D/rows.all"; }
: > "$D/rows.all"; rm -f "$D/written"
# done rows are written every poll (business-3 10-30 13:27), so a killed shard loses nothing already submitted
post() { cap; python3 "$D/post.py" "$D/rows.all" "$LOG" "$D/written"; }
n=0
until $K get job drover-r75 -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do $K get pods -l job-name=drover-r75 --field-selector=status.phase=Failed -o name 2>/dev/null | while read p; do [ -s "$D/failed-${p##*/}.log" ] || $K logs ${p#pod/} --tail=80 > "$D/failed-${p##*/}.log" 2>&1; done; post; sleep 30; n=$((n+1)); if [ "${LANE_K:-}" = barn ] && [ $n -eq 30 ] && ! $K get pods -l job-name=drover-r75 --no-headers 2>/dev/null | grep -qE 'Running|Completed|Error'; then { date; $K describe pods -l job-name=drover-r75 | grep -E 'FailedScheduling' | tail -2; } > "$D/pods.log" 2>&1; $K delete job drover-r75 >/dev/null; $K delete secret drover-proxy-r75 >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true; echo "BARN-UNSCHEDULABLE: no pod scheduled in 15 min: $(tail -1 "$D/pods.log" | cut -c1-200)"; exit 3; fi; done
post; rm -f "$D/written"
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/exitledger.py "$D/rows.all" r75 "$EXIT"
$K logs -l job-name=drover-r75 --tail=40 --prefix --max-log-requests=10 > "$D/pods.log" 2>&1  # why a shard failed (11-09: six jobs died together at 08:50, cause unread)
$K delete job drover-r75 >/dev/null; $K delete secret drover-proxy-r75 >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true  # rc 3 = lease already reaped (run outlived its 90m lease), not a lane failure
