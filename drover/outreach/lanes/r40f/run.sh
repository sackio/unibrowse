#!/bin/bash
# r40 OTS library forms (business-3 10-28 17:17, Ben a8g; refill 10-31 08:21): VPN, solver on (Ben 10-29 all outreach).
# Holds rows whose message has an empty landmark slot ("including , from"); marks wrong-purpose forms noform.
set -u; D=$(cd "$(dirname "$0")" && pwd); umask 077
exec 9>"$D/.lock"; flock -n 9 || { echo "lane busy: a run is already in progress"; exit 0; }  # day and off-hours runs must not overlap (duplicate sends)
O=/mnt/nas/data/code/business/outreach/data; LOG=$O/browser-log.tsv
K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"  # barn; drover-batch for evenings/weekends (Ben a0lp 11-08)
python3 - "$O" <<'PY' > "$D/rows.tsv"
import os, csv, sys, re, time
WRONG=re.compile(r'print-request|purchase|suggest|rental-request|photography-request|interlibrary|researchrequest|research-request|request-appointment|flag-flying|donat|private-tour|group-tour|reproductions|registration|grand-master|volunteer-sign-up|/requests/', re.I)
# business-3 10-31 09:10: town forms that are police, emergency, complaint, permit, records or newsletter pages -> noform, never submitted
BADTOWN=re.compile(r'police(?!museum|historic|-museum|-historic)|sheriff|emergency|/oem|complaint|concern|report-a|permit|records?-request|public-records|/records|foia|foil|newsletter|list\.aspx|notify-?me|subscri|e-?news|criminal|code-enforcement|violation', re.I)
nf=open(f'{sys.argv[1]}/r40-forms-done.tsv','a')
dl=[l.rstrip('\n').split('\t') for l in list(open(f'{sys.argv[1]}/r40-forms-done.tsv'))[1:]]
# match done rows case-insensitively and by form URL: business-3 title-cased org names on 10-31
skip={x[1].lower() for x in dl if len(x)>1}|{x[2].strip().lower().rstrip('/') for x in dl if len(x)>2}
RK=os.environ.get('RETRY_KEYS',''); RT={k.strip().lower() for k in open(RK) if k.strip()} if RK and os.path.exists(RK) else set()  # RETRY_KEYS: org re-run after a fix
# Standing retry sets (unibrowse 12-09): an org in retry-cf.keys / retry-triage.keys is re-run by every run, cron included,
# until it has a done row dated on or after the set's date. A one-shot RETRY_KEYS run reached only the rows whose
# recipients' send window was open (12-09 08:37: 35 of 125), and cron runs carry no RETRY_KEYS.
LD='/mnt/nas/data/code/drover/drover/outreach/lanes/r40f'; since={}
for r in dl:
    if len(r)>3: since[r[1].lower()]=max(since.get(r[1].lower(),''), r[0])
for fn, d0 in (('retry-cf.keys','2026-12-09'), ('retry-triage.keys','2026-12-09')):
    if os.path.exists(f'{LD}/{fn}'): RT|={k.strip().lower() for k in open(f'{LD}/{fn}') if k.strip() and since.get(k.strip().lower(),'')<d0}
skip={k for k in skip if k not in RT and not any(k==x[2].strip().lower().rstrip('/') for x in dl if len(x)>2 and x[1].lower() in RT)}
left=500-sum(1 for x in dl if x[0]==time.strftime('%Y-%m-%d') and len(x)>3 and x[3]!='noform')  # 500/day so one run fits the evening window (11-08)
print('url\taddress\tfirst\tlast\tkey\ttown\tsubject\tmessage')
for j, r in enumerate(csv.DictReader(open(f'{sys.argv[1]}/r40-forms.tsv'), delimiter='\t')):
    u = r['form_url'].strip()
    if left<=0 and r['org'].lower() not in RT: continue
    if r['org'].lower() in skip or u.lower().rstrip('/') in skip: continue  # already in -done.tsv
    if WRONG.search(u) or BADTOWN.search(u):  # print/purchase/research/donation request etc., not a contact form (business-3 10-31)
        nf.write(f"{time.strftime('%Y-%m-%d')}\t{r['org']}\t{u}\tnoform\twrong-form(url)\n"); continue
    if re.search(r'including\s*,', r['message']): continue  # broken template, held for business-3
    left-=1
    print('\t'.join([u, 'hello@getourtownstore.com', 'Jamie', 'Our Town Store', f"r40|{r['org']}|{u}", r['org'], r['subject'], r['message']]))
PY
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/asciify.py "$D/rows.tsv"
python3 /mnt/nas/data/code/drover/drover/outreach/capskip.py drop "$D/rows.tsv"  # business-2 11-10: captcha-gated rows skipped while the solver cap holds
[ -n "${RETRY_KEYS:-}" ] && [ -z "${RETRY_BUY:-}" ] && python3 /mnt/nas/data/code/drover/drover/outreach/lanes/nobuy.py "$D/rows.tsv" "$RETRY_KEYS"  # business-2 11-23: retries never buy a solve; RETRY_BUY=1 lets a set buy (thread-business-2 12-09: the 99 CF-challenge rows never reached their form)
[ -f "$D/retry-triage.keys" ] && python3 /mnt/nas/data/code/drover/drover/outreach/lanes/nobuy.py "$D/rows.tsv" "$D/retry-triage.keys"  # standing triage retries never buy (thread-business-2 12-09); retry-cf.keys rows may buy
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/tzcol.py "$D/rows.tsv" || { echo "no send window open (recipient-local Mon-Fri 08:30-11:30/13:00-15:30)"; exit 0; }
echo "rows $(($(wc -l < "$D/rows.tsv") - 1))"
LEASE_HOLDER=thread-unibrowse-2 vpn-proxy lease us 90 > "$D/url" 2> "$D/err" || { echo "no lease"; exit 1; }
LID=$(grep -oE 'lease [0-9a-f]{8}' "$D/err" | grep -oE '[0-9a-f]{8}$' | tail -1)
$K delete job drover-r40 --ignore-not-found --wait=true >/dev/null; $K delete configmap drover-r40 --ignore-not-found >/dev/null; $K delete secret drover-proxy-r40 --ignore-not-found >/dev/null
$K create configmap drover-r40 --from-file=rows.tsv="$D/rows.tsv" --from-file=contact-config.json="$D/config.json" >/dev/null
EXIT=$(curl -s -m 20 -x "$(cat "$D/url")" https://api.ipify.org || echo unknown)
$K create secret generic drover-proxy-r40 --from-literal=DROVER_PROXY="$(cat "$D/url")" >/dev/null; rm -f "$D/url"
sed -e "s#name: drover-outreach#name: drover-r40#g; s#name: drover-proxy}#name: drover-proxy-r40}#" \
    -e "s#image: .*drover/worker:.*#image: 192.168.1.168:32000/drover/worker:2026-12-09d#" \
    -e "s#priorityClassName: idle-batch#priorityClassName: drover-batch#; s#memory: 2Gi}#memory: 1536Mi}#g" \
    -e "s#completions: 4#completions: 3#; s#parallelism: 4#parallelism: 1#; s#maxFailedIndexes: 4#maxFailedIndexes: 3#; s#DROVER_SHARDS, value: \"4\"#DROVER_SHARDS, value: \"3\"#" \
    -e "s#--config /lane/contact-config.json#--config /lane/contact-config.json --row-wall 1500#" \
    -e "s#^  completions:#  activeDeadlineSeconds: $(python3 /mnt/nas/data/code/drover/drover/outreach/lanes/winend.py America/New_York America/Los_Angeles)\n  completions:#" \
    /mnt/nas/data/code/drover/drover/k8s/outreach-job.yaml | $K apply -f - >/dev/null || exit 1
cap() { python3 /mnt/nas/data/code/drover/drover/outreach/joblogs.py drover-r40 2>/dev/null | grep '^ROW ' | cut -c5- | python3 /mnt/nas/data/code/drover/drover/outreach/capskip.py filter >> "$D/rows.all"; }
: > "$D/rows.all"; rm -f "$D/written"
# done rows are written every poll (business-3 10-30 13:27), so a killed shard loses nothing already submitted
post() { cap; python3 "$D/post.py" "$D/rows.all" "$LOG" "$D/written"; }
until $K get job drover-r40 -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do $K get pods -l job-name=drover-r40 --field-selector=status.phase=Failed -o name 2>/dev/null | while read p; do [ -s "$D/failed-${p##*/}.log" ] || $K logs ${p#pod/} --tail=80 > "$D/failed-${p##*/}.log" 2>&1; done; post; sleep 30; done
post; rm -f "$D/written"
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/exitledger.py "$D/rows.all" r40 "$EXIT"
$K logs -l job-name=drover-r40 --tail=40 --prefix --max-log-requests=10 > "$D/pods.log" 2>&1  # why a shard failed (11-09: six jobs died together at 08:50, cause unread)
$K delete job drover-r40 >/dev/null; $K delete secret drover-proxy-r40 >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true  # rc 3 = lease already reaped (run outlived its 90m lease), not a lane failure
