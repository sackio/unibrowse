#!/bin/bash
# rerq: Returned Equity public-records requests from re-records-portal.tsv (thread-business-2 11-30 ASSIGN, realty yes 16:02; text Ben-approved a91). status=queued, oldest queued first, 25/weekday; no-account web forms only, never sign up; fee/payment -> fee-declined (Ben #business 11-29 17:48); free captcha only (no solver secret).
set -u; D=$(cd "$(dirname "$0")" && pwd); umask 077
exec 9>"$D/.lock"; flock -n 9 || { echo "lane busy: a run is already in progress"; exit 0; }
O=/mnt/nas/data/code/business/outreach/data; LOG=$O/browser-log.tsv
K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"
[ "${LANE_K:-}" = office ] && K="/mnt/nas/data/code/drover/drover/outreach/lanes/kl.sh"
[ -e "$O/rerq-done.tsv" ] || printf 'date\tarea\tstatus\n' > "$O/rerq-done.tsv"
python3 - "$O" "$D/pre.all" <<'PY' > "$D/rows.tsv" || { echo "ROWS-BUILD-FAILED"; exit 1; }
import json, os, re, sys, time
O, pre = sys.argv[1], open(sys.argv[2], 'w'); today = time.strftime('%Y-%m-%d')
left = 25 - sum(1 for l in open(f'{O}/rerq-done.tsv') if l.startswith(today) and '\tno-form (rerq ' + today + ': portal is a document' not in l)
L = open(f'{O}/re-records-portal.tsv').read().split('\n'); h = L[0].split('\t'); R = [dict(zip(h, l.split('\t'))) for l in L[1:] if l.strip()]
Q = sorted((r for r in R if r.get('status') == 'queued'), key=lambda r: r.get('queued') or '9999')
print('url\taddress\tfirst\tlast\tkey\ttown\tsubject\tmessage\tcompany\tphone')
for r in Q:
    u = r['portal'].strip(); k = f"rerq|{r['area']}|{u}"
    if re.search(r'\.(pdf|docx?|rtf)(\?|$)|/DocumentCenter/View/', u, re.I):   # a fillable document, not a web form: no browser needed
        pre.write(json.dumps({"key": k, "status": "noform", "note": "portal is a document (PDF/DOCX), not a web form"}) + '\n'); continue
    if r.get('vault_env', '').strip(): continue   # account portal: needs a login flow this lane does not drive; stays queued
    if not u.startswith('http') or left <= 0: continue
    left -= 1
    print('\t'.join([u, 'hello@returnedequity.com', 'Returned', 'Equity', k, r['area'], r['subject'], r['message'], 'Returned Equity', '(616) 580-1451']))
PY
python3 "$D/post.py" "$D/pre.all" "$LOG" "$D/pre.written"; rm -f "$D/pre.all" "$D/pre.written"
python3 /mnt/nas/data/code/drover/drover/outreach/lanes/asciify.py "$D/rows.tsv"
echo "rows $(($(wc -l < "$D/rows.tsv") - 1))"
[ "$(wc -l < "$D/rows.tsv")" -le 1 ] && exit 0
sed -e "s#name: drover-outreach#name: drover-rerq#g; s#name: drover-proxy}#name: drover-proxy-rerq}#" \
    -e "s#, {secretRef: {name: drover-solver, optional: true}}##" \
    -e "s#image: .*drover/worker:.*#image: 192.168.1.168:32000/drover/worker:2026-11-30gd7#" \
    -e "s#priorityClassName: drover-batch#priorityClassName: business-outreach#" \
    -e "s#memory: 2Gi}#memory: 1536Mi}#g; s#completions: 4#completions: 2#; s#parallelism: 4#parallelism: 2#; s#maxFailedIndexes: 4#maxFailedIndexes: 2#; s#DROVER_SHARDS, value: \"4\"#DROVER_SHARDS, value: \"2\"#" \
    -e "s#--config /lane/contact-config.json#--config /lane/contact-config.json --row-wall 900#" \
    -e "s#^  completions:#  activeDeadlineSeconds: 7200\n  completions:#" \
    /mnt/nas/data/code/drover/drover/k8s/outreach-job.yaml > "$D/job.yaml"
grep -q 'name: drover-solver' "$D/job.yaml" && { echo "solver secret still referenced: refusing (free captcha only)"; exit 1; }
LEASE_HOLDER=thread-unibrowse-2 VPN_FRESH=1 vpn-proxy lease us 150 > "$D/url" 2> "$D/err" ||  # 12-03: office at local exit cap refuses FRESH -> share a live US exit
  LEASE_HOLDER=thread-unibrowse-2 vpn-proxy lease us 150 > "$D/url" 2>> "$D/err" || { echo "no lease"; exit 1; }
LID=$(grep -oE 'lease [0-9a-f]{8}' "$D/err" | grep -oE '[0-9a-f]{8}$' | tail -1)
$K delete job drover-rerq --ignore-not-found --wait=true >/dev/null; $K delete configmap drover-rerq --ignore-not-found >/dev/null; $K delete secret drover-proxy-rerq --ignore-not-found >/dev/null
$K create configmap drover-rerq --from-file=rows.tsv="$D/rows.tsv" --from-file=contact-config.json="$D/config.json" >/dev/null
EXIT=$(curl -s -m 20 -x "$(cat "$D/url")" https://api.ipify.org || echo unknown)
$K create secret generic drover-proxy-rerq --from-literal=DROVER_PROXY="$(cat "$D/url")" >/dev/null; rm -f "$D/url"
$K apply -f "$D/job.yaml" >/dev/null || exit 1
cap() { { if [ "${LANE_K:-}" = barn ]; then python3 /mnt/nas/data/code/drover/drover/outreach/joblogs.py drover-rerq; else $K logs -l job-name=drover-rerq; fi; } 2>/dev/null | grep '^ROW ' | cut -c5- >> "$D/rows.all"; }
: > "$D/rows.all"; rm -f "$D/written"
post() { cap; python3 "$D/post.py" "$D/rows.all" "$LOG" "$D/written"; }
n=0
until $K get job drover-rerq -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do post; sleep 30; n=$((n+1)); if [ "${LANE_K:-}" = barn ] && [ $n -eq 30 ] && ! $K get pods -l job-name=drover-rerq --no-headers 2>/dev/null | grep -qE 'Running|Completed|Error'; then $K delete job drover-rerq >/dev/null; $K delete secret drover-proxy-rerq >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true; echo "BARN-UNSCHEDULABLE: no pod scheduled in 15 min"; exit 3; fi; done
post; rm -f "$D/written"
{ $K get job drover-rerq -o jsonpath='{.status}'; echo; $K get pods -l job-name=drover-rerq -o wide; } > "$D/events.log" 2>&1
$K logs -l job-name=drover-rerq --tail=40 --prefix --max-log-requests=10 > "$D/pods.log" 2>&1
$K delete job drover-rerq >/dev/null; $K delete secret drover-proxy-rerq >/dev/null; vpn-proxy release "$LID" >/dev/null 2>&1 || true
