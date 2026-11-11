#!/bin/bash
# One live outreach chunk on Drover: pick N unrun rows, lease a VPN exit, run
# the Indexed Job, harvest verdicts into the lane's results file, clean up.
#
#   drover/outreach/run-chunk.sh [N=8] [shards=4]
#
# ⛔ Live: every `submitted` row is a real message to a town. Rows already in
# the results file are never picked (lane.py pick), and harvest appends only
# keys the file does not hold. Keep v1's lane off while this runs.
set -u
N=${1:-8}; SHARDS=${2:-4}
HERE=$(cd "$(dirname "$0")" && pwd)
O=/mnt/nas/data/code/business/outreach
Q=$O/captcha-svc-ordered.tsv; R=$O/captcha-svc-results-ord.tsv
K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; umask 077
python3 "$HERE/lane.py" pick --queue "$Q" --results "$R" --limit "$N" ${RETRY:+--retry} ${KEYS:+--keys "$KEYS"} > "$W/rows.tsv" || exit 1
[ "$(wc -l < "$W/rows.tsv")" -le 1 ] && { echo "nothing to run"; exit 0; }
python3 "$HERE/extract_config.py" > "$W/config.json" || exit 1
LID=
if [ -n "${PROXY_URL:-}" ]; then
  # PROXY_URL=<full proxy url>: use this exit verbatim, no VPN lease. For a
  # residential exit (IPRoyal SOCKS5) whose creds already carry targeting flags.
  # ⛔ Pass socks5:// so contact.py routes the 2Captcha solve through it too.
  printf '%s\n' "$PROXY_URL" > "$W/url"
elif [ -n "${NORD:-}" ]; then
  # NORD=<host>: a Nord SOCKS5 server (e.g. new-york.us.socks.nordhold.net), the
  # one kind of exit 2Captcha can reach too, so the token is solved from the
  # browser's own exit (Ben, ask unibrowse/a4s). Service creds from the vpn .env.
  ( set -a; . /mnt/nas/data/code/scripts/vpn/.env; python3 -c 'import os,sys,urllib.parse as u;q=lambda k:u.quote(os.environ[k],safe="");print(f"socks5://{q("NORDVPN_OPENVPN_USER")}:{q("NORDVPN_OPENVPN_PASSWORD")}@{sys.argv[1]}:1080")' "$NORD" ) > "$W/url" || exit 1
else
  ssh -p 4999 ben@192.168.1.42 'LEASE_HOLDER=thread-unibrowse-2 vpn-proxy lease us 90' > "$W/url" 2> "$W/err" || { echo "no lease"; cat "$W/err" | tail -1; exit 1; }
  LID=$(grep -oE 'vpn-proxy: lease [0-9a-f]{8}' "$W/err" | grep -oE '[0-9a-f]{8}$' | tail -1)
fi
$K delete job drover-outreach --ignore-not-found --wait=true >/dev/null
$K delete configmap drover-outreach --ignore-not-found >/dev/null
$K delete secret drover-proxy --ignore-not-found >/dev/null
$K create configmap drover-outreach --from-file=rows.tsv="$W/rows.tsv" --from-file=contact-config.json="$W/config.json" >/dev/null
$K create secret generic drover-proxy --from-literal=DROVER_PROXY="$(cat "$W/url")" >/dev/null; rm -f "$W/url"
# ⛔ DRY MUST reach the pods. The Job template hardcodes {name: DRY, value: ""}
# (live), so without this substitution a caller's DRY=1 is dropped and the run
# SENDS -- it only looked safe on 2026-10-25 because the test rows were
# unsolvable v3. Sub DRY="1" into the Job env when the caller set it.
sed -e "s#completions: 4#completions: $SHARDS#; s#parallelism: 4#parallelism: $SHARDS#; s#maxFailedIndexes: 4#maxFailedIndexes: $SHARDS#; s#DROVER_SHARDS, value: \"4\"#DROVER_SHARDS, value: \"$SHARDS\"#; s#name: DRY, value: \"\"#name: DRY, value: \"${DRY:+1}\"#" \
  "$HERE/../k8s/outreach-job.yaml" | $K apply -f - >/dev/null
t0=$(date +%s)
until $K get job drover-outreach -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do sleep 20; done
python3 /mnt/nas/data/code/drover/drover/outreach/joblogs.py drover-outreach > "$W/logs"
python3 "$HERE/lane.py" harvest --results "$R" ${KEYS:+--keys "$KEYS"} < "$W/logs"
grep '^ROW ' "$W/logs" | cut -c5- | python3 -c '
import sys, json, collections
rs = [json.loads(l) for l in sys.stdin]
print("rows", len(rs), dict(collections.Counter(r["status"] for r in rs)))
for r in rs: print(" ", r["key"][:16], r["status"], r["seconds"], r["note"][:80])'
echo "wall $(( $(date +%s) - t0 ))s for $(( $(wc -l < "$W/rows.tsv") - 1 )) rows on $SHARDS pods"
$K delete secret drover-proxy >/dev/null
[ -n "$LID" ] && ssh -p 4999 ben@192.168.1.42 "vpn-proxy release $LID >/dev/null 2>&1"
docker logs --since 2h drover-solve-broker 2>&1 | tail -3
