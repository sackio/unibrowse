#!/bin/bash
export PATH="/usr/local/bin:$PATH"   # 11-23 20:30: under cron kubectl (in /usr/local/bin) was not found, so every slot died before creating a pod
# Newsletter signups on Drover (Ben, #business-outreach 2026-10-25 19:08): the
# rows the business lane's scripts could not do (captcha or no parseable form),
# filled by hand in signup mode (contact.py DISCOVER_SIGNUP), house IP, real
# clicks on captchas; reCAPTCHA the click cannot clear is bought (ask a3s, $5 cap).
#
#   drover/outreach/run-signups.sh [N=320] [shards=16]     # one chunk; DRY=1 fills without sending
#
# Queue:   business/outreach/data/drover-signups.tsv  (brand domain address persona last_status [url])
# Lane:    business/outreach/data/drover-signups-lane.tsv  (lane.py's results; dedupes re-runs)
# Report:  business/outreach/data/drover-signups-done.tsv  (date brand domain address result)
# Trip at Hand (jf) rows go first. Exits 3 when the queue is empty.
set -u
N=${1:-320}; SHARDS=${2:-16}
HERE=$(cd "$(dirname "$0")" && pwd)
O=/mnt/nas/data/code/business/outreach/data
L=$O/drover-signups-lane.tsv; DONE=$O/drover-signups-done.tsv
K="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"
# server1 has no host kubectl (system ask qd 11-29: signups off office, which was CPU-saturated): run it in a container.
command -v kubectl >/dev/null || K="docker run --rm -i --memory 256m --network host -v /mnt/nas:/mnt/nas:ro -v /tmp:/tmp:ro --entrypoint kubectl alpine/k8s:1.31.4 --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"
W=$(mktemp -d)
# Concurrent runners (cluster fresh lane + spot lane, business-2 11-12) claim the keys they picked in
# INF under one lock, and pick past every claimed key, so no key goes out twice.
INF=$O/drover-signups-inflight.keys; LK=/tmp/drover-signups-pick.lock
VP=/mnt/nas/data/code/scripts/vpn-proxy
unclaim() { [ -n "${LID:-}" ] && $VP release "$LID" >/dev/null 2>&1; [ -s "$W/claimed" ] && ( flock 9; grep -vxF -f "$W/claimed" "$INF" > "$INF.new"; mv "$INF.new" "$INF" ) 9>"$LK"; rm -rf "$W"; }
trap unclaim EXIT
[ -f "$L" ] || printf 'key\taddress\tstatus\tnote\n' > "$L"
[ -f "$DONE" ] || printf 'datetime\tbrand\tdomain\taddress\tresult\tnote\n' > "$DONE"
# The queue in lane.py's row shape; key = brand|domain|address.
python3 - "$O/drover-signups.tsv" "$L" "${CAPRETRY:-$O/drover-signups-retry.keys}" "$W/skipnf" > "$W/queue.tsv" <<'EOF'
import csv, sys
rows = list(csv.DictReader(open(sys.argv[1]), delimiter="\t"))
# Round-robin across brands so no brand starves. The old jf-first-then-file-order
# sort serialised the queue -- jf drained first, then ots, pb, re, ink in file
# order -- so `re` sat at 0 done and ots/pb/ink showed 0 rate for hours while jf
# ran (business, 2026-10-26; Ben #business 10:27 "every pipeline actively worked
# and fed at the right rate"). Interleave one row per brand per round, each
# brand keeping its own order; jf still leads each round, so its head start is
# kept without blocking the rest.
# ⛔ STARVATION FIX (unibrowse, 2026-10-30). The jf-leads round-robin interleaved
# by FILE POSITION, and lane.py pick downstream takes the first N rows that are
# still PICKABLE (un-attempted). Fresh jf/ink rows keep arriving at the front, so
# every 120-row chunk was consumed by them, while the static un-attempted
# ots/pb/re rows (measured 2026-10-30: 4,404 / 1,474 / 466) sat at deep interleave
# positions the pick never reached -- ots/pb froze at 08:41 and re at 20:12 the day
# before, while jf/ink ran. A uniform shuffle spreads every brand's pickable rows
# evenly, so first-N-pickable is proportional to each brand's remaining work and no
# brand can be starved by another's fresh arrivals. (Replaces the round-robin, which
# itself replaced a jf-first sort; both tried to de-serialise, a shuffle does it
# without a position bias.)
import random
# Brand weights (Ben, #business-outreach 2026-11-04 10:46): full speed on pb, then jf,
# then ots; sh no longer outbounds (dropped); ink/re need less. A weighted shuffle
# (key = u**(1/w), Efraimidis-Spirakis) keeps the anti-starvation property above
# while giving each brand a share of the first-N picks in proportion to w.
# The weight is a brand's share of the PICKS, not a per-row weight: per-row, ink's 164 untried rows
# against pb's tens of thousands drew ~0 picks (business-2 11-06: ink 0 signups in 24h). Each row
# gets W[brand]/pickable_rows(brand), so a brand's rows together weigh W[brand]; rows lane.py has
# already done are dropped first so they do not dilute the count.
W = {"pb": 4.2, "jf": 0, "ots": 1.5, "re": 0.7, "ink": 0.1, "toy": 1.0, "ifta": 1.0}  # toy: Things of You (business-2 11-18); ifta: IFTA free beta newsletters (business-2 11-21, Ben #business-outreach 10:07)  # ink 0.5->0.1, share to pb/re (business 11-30 08:17: US ink near exhausted)
O = "/mnt/nas/data/code/business/outreach"
NL = {m["domain"]: m["newsletter_url"] for m in csv.DictReader(open(f"{O}/data/ots-newsletter-urls.tsv"), delimiter="\t") if m["newsletter_url"].startswith("http")}
NOFORM = set(open(f"{O}/leads/ots-civic-noform-2026-11-02.txt").read().split())
done = {l.split("\t", 1)[0] for l in open(sys.argv[2])}
# Keys queued for a re-run stay in the queue although results hold them (11-09: the noform retry
# keys were filtered out here, so pick --keys found 0 rows and the loop exited "queue empty").
try: done -= set(open(sys.argv[3]).read().split())
except OSError: pass
SUBD = {k.split("|")[1] for k, _, st in (l.split("\t")[:3] for l in open(sys.argv[2]) if l.count("\t") >= 2) if st == "submitted" and k.count("|") == 2}
OTSD = {r["domain"] for r in rows if r["brand"] == "ots"}
FC = {}
try:
    for f in csv.DictReader(open(f"{O}/data/drover-formcheck.tsv"), delimiter="\t"):
        if f["domain"] in OTSD: FC[f["domain"]] = "1" if f.get("has_form") == "1" else (f.get("evidence") or "")
except OSError: OTSD = set(); SUBD = {r["domain"] for r in rows}  # no formcheck file: gate off rather than skip every ots row
SKIPNF = []
import re as _re
NLW = _re.compile(r"newsletter|subscri|e-?news|sign-?up|mailing|email-?list|notify", _re.I)
out = []
for r in rows:
    if W.get(r["brand"], 0) <= 0: continue
    first, _, last = r["persona"].partition(" ")
    if r["persona"].startswith("Our Town Store "):   # ots rows: brand + town, not a person
        first, last = "Our Town Store", r["persona"][15:]
    # OTS civic rows: open the crawler's exact newsletter_url, not the domain root (business-2 11-02:
    # 18 of 22 sampled "noform" civic rows had a working form there). The 760 civic domains that came
    # back noform on 11-02 retry under brand "ots-nl" so lane.py sees a new, pickable key.
    url, brand = f"https://{r['domain']}/", r["brand"]
    if brand == "ots" and r["domain"] in NL: url = NL[r["domain"]]
    if brand == "ots" and r["domain"] in NOFORM: brand = "ots-nl"
    # Optional 6th column `url` (business-2 11-22): the form's own page when it is not on the homepage.
    # A 6th field under a 5-column header lands in DictReader's restkey (None), so read it from there too.
    u6 = r.get("url") or (r.get(None) or [""])[0]
    if u6.startswith("http"): url = u6
    key = f"{brand}|{r['domain']}|{r['address']}"
    if key in done: continue
    # OTS FORM GATE (thread-business-2 12-02 09:01: ots noform 31% vs 20% cap). An ots row runs only when the crawl or an
    # earlier visit found a signup form: a crawler newsletter_url, a crawl-signup row, a 6th-column url that names a newsletter,
    # formcheck has_form=1 / email-form, or a submitted signup on that domain. Measured 12-01..02: crawl-contact-civic rows (a
    # contact/join page in col 6) went 518 noform / 11 submitted, ssl rows 95 / 0; crawl-signup-civic 8 / 17. The rest: skip-noform.
    fcv = FC.get(r["domain"])
    if r["brand"] == "ots" and not (r["last_status"].startswith(("crawl-signup", "captcha")) or r["domain"] in SUBD or fcv in ("1", "email-form")
                                    or (fcv != "no-email-form" and (r["domain"] in NL or NLW.search(u6)))):  # no-email-form overrides url/NL hints: 14 noform vs 1 submitted 12-02 09:40-10:00  # captcha rows: solver-cap question, not noform (capskip.py)
        SKIPNF.append(f"{key}\t{r['address']}\tskip-noform\tots form gate: no signup form on record\n"); continue
    out.append((r["brand"], [url, r["address"], first, last, key, ""]))
n = {}
for b, _ in out: n[b] = n.get(b, 0) + 1
# WEIGHTED MIX (business-2 11-21 18:01, replaces the strict order: 11-21 signups were all toy, 6,490, because
# strict order never reached the others). A smooth weighted round-robin over each brand's rows in file order,
# so every first-N pick is ~toy 50%, ink/pb/ots/jf/re 10% each. ifta (8 rows) still goes first. A brand
# that runs dry drops out and the rest share its slots.
MIX = {"toy": 5, "ink": 1, "pb": 1, "ots": 0, "re": 1}  # jf out 12-01: Trip at Hand parked (Ben #journeyfolio 09:10)  # ots 0 (business-2 12-03 09:01: ots 594/660 noform 12-02); 0 = never queued
# Captcha-held keys leave BEFORE the interleave: capskip.py drop runs after this and removed 5,346 toy keys
# sitting at the head of toy's rows, which emptied toy (and ink) out of the first picks (11-21 18:05-20:05).
import os as _os  # CAPRETRY=<keys file>: one unpaid retry pass over captcha-held keys (business 12-08 23:26); the held keys must reach the queue
try: HELD = set() if _os.environ.get("CAPRETRY") else {l.split("\t", 1)[0] for l in open(f"{O}/data/captcha-skipped.keys") if l.strip()}
except OSError: HELD = set()
# Same for rows other running jobs have claimed (the awk filter below runs after the interleave too).
try: HELD |= {l.strip() for l in open(f"{O}/data/drover-signups-inflight.keys") if l.strip()}
except OSError: pass
# Platform cap (business-2 11-21 20:11, option c): lane.py mix_cap holds Squarespace/Duda to 10% of each batch
# and dropped them wholesale, so brands whose next rows were Squarespace (ots, pb) got ~0 picks. Each brand
# now takes a capped-platform row only while those stay under 9% of the order so far; otherwise its next
# row on another platform fills the slot, so the brand keeps its share.
import collections, re, urllib.parse
CAPPED = set()
try:
    for f in csv.DictReader(open(f"{O}/data/drover-formcheck.tsv"), delimiter="\t"):
        if (f.get("platform") or "").lower() in ("squarespace", "duda"): CAPPED.add(f["domain"].lower())
except OSError: pass
dom = lambda u: re.sub(r"^www\.", "", urllib.parse.urlsplit(u).netloc.lower())
by = {}
for x in out:
    if x[1][4] not in HELD: by.setdefault(x[0], ([], []))[dom(x[1][0]) in CAPPED].append(x)
head = [x for l in by.pop("ifta", ([], [])) for x in l]
# OTS DAILY QUOTA (business-2 12-07 09:04): ots stays out of the weighted mix (weight 0 since 12-03, noform), but
# takes a fixed OTS_QUOTA rows each weekday at the head of the queue, inside the rate cap. Used today = ots rows in
# the done report dated today + ots keys in flight. Only form-gated ots rows reach here (gate above).
import datetime, os
OTSQ = int(os.environ.get("OTS_QUOTA", "300")); today = datetime.date.today().isoformat()
if datetime.date.today().weekday() < 5 and OTSQ > 0:
    used = 0
    try: used += sum(1 for l in open(f"{O}/data/drover-signups-done.tsv") if l.startswith(today) and l.split("\t")[1].startswith("ots"))
    except (OSError, IndexError): pass
    try: used += sum(1 for l in open(f"{O}/data/drover-signups-inflight.keys") if l.startswith("ots"))
    except OSError: pass
    ol = by.get("ots", ([], []))
    head += (ol[0] + ol[1])[:max(0, OTSQ - used)]
for b in [b for b in by if MIX.get(b) == 0]: by.pop(b)  # weight 0 = off; else the tail below would still queue it
q = {b: (collections.deque(by[b][0]), collections.deque(by[b][1])) for b in by if b in MIX}
cur = {b: 0.0 for b in q}
mixed, ncap = [], 0
while cur:
    tot = sum(MIX[b] for b in cur)
    for b in cur: cur[b] += MIX[b]
    b = max(cur, key=cur.get); cur[b] -= tot
    plain, cap = q[b]
    if cap and (not plain or ncap + 1 <= 0.09 * (len(mixed) + 1)):
        mixed.append(cap.popleft()); ncap += 1
    else:
        mixed.append(plain.popleft())
    if not plain and not cap: del cur[b]
out = head + mixed + [x for b, l in by.items() if b not in MIX for x in l[0] + l[1]]
print("url\taddress\tfirst\tlast\tkey\ttown")
for _, f in out: print("\t".join(f))
open(sys.argv[4], "w").writelines(SKIPNF)
EOF
[ -s "$W/skipnf" ] && [ -z "${DRY:-}" ] && ( flock 9; cat "$W/skipnf" >> "$L" ) 9>"$LK"  # skip-noform keys join the results so no run re-picks them
[ -z "${CAPRETRY:-}" ] && python3 "$HERE/capskip.py" drop "$W/queue.tsv"  # business-2 11-10: captcha-gated rows skipped while the solver cap holds
# Requeue (business-2 11-09, noform fix): keys listed in $RQ run before fresh picks, and the
# results file takes them once more; a key leaves $RQ when its chunk is launched.
exec 9>"$LK"; flock 9; touch "$INF"
# RATE CAP (business-2 11-25 09:01, approved by business): at most RATE rows claimed per rolling hour across
# every runner (barn slots + spot), ~10.8k/day spread over 24h. 11-24 ran 650-900/h by day and the blocked share
# rose to 45-73% (24-36% at the ~400/h night pace). Claims log: epoch<TAB>rows, one line per launched chunk.
SIGNUP_PAID=${SIGNUP_PAID-1}
RATE=${SIGNUP_RATE:-450}; CL=$O/drover-signups-claims.log; now=$(date +%s); touch "$CL"
used=$(awk -F'\t' -v t=$((now-3600)) '$1>t{s+=$2}END{print s+0}' "$CL")
[ "$used" -ge "$RATE" ] && { echo "$(date '+%F %T') rate cap: $used/$RATE rows claimed in the last hour"; exit 0; }
[ "$N" -gt $((RATE-used)) ] && N=$((RATE-used))
[ -s "$INF" ] && { awk -F'\t' 'NR==FNR{c[$0]=1;next} FNR==1||!($5 in c)' "$INF" "$W/queue.tsv" > "$W/q2" && mv "$W/q2" "$W/queue.tsv"; }
RQ=${CAPRETRY:-$O/drover-signups-retry.keys}; RK=
[ -n "${CAPRETRY:-}" ] && [ ! -s "$RQ" ] && { echo "capretry: $RQ empty"; exit 0; }  # never fall through to fresh picks unpaid-by-accident or paid-by-accident
# FRESH_ONLY=1 skips $RQ and runs under its own job name, so a fresh-row loop runs alongside the retry loop.
J=drover-signups${FRESH_ONLY:+-fresh}; [ -n "${SPOT:-}" ] && J=drover-signups-spot${HOSTFILE:+-${HOSTFILE#current-host-}}
# SLOT=n (business-2 11-17): independent 1-pod jobs per cron slot, so a placed pod never waits on Pending siblings.
[ -n "${QF:-}" ] && J=$J-qf   # QF=1: cluster's qf-shard night slot, 16:30-03:30 ET (qfshard.py; business 11-18 09:47)
[ -n "${NODE:-}" ] && J=$J-$NODE   # NODE=<host>: pinned to that qf-shard node (nodeplace.py; cluster 11-20 10:31)
[ -n "${SLOT:-}" ] && J=$J-s$SLOT
[ -n "${CAPRETRY:-}" ] && J=$J-cr
# SPOT never reads $RQ (11-23): spot has no solver, and its own blocked rows re-entered $RQ every 15 min (same key x7/day).
if [ -z "${FRESH_ONLY:-}" ] && [ -z "${SPOT:-}" ] && [ -s "$RQ" ]; then
  head -n "$N" "$RQ" > "$W/rk"; RK="$W/rk"; tail -n +"$((N+1))" "$RQ" > "$RQ.new"; mv "$RQ.new" "$RQ"
  python3 "$HERE/lane.py" pick --queue "$W/queue.tsv" --results "$L" --keys "@$RK" > "$W/rows.tsv" || exit 1
else
python3 "$HERE/lane.py" pick --queue "$W/queue.tsv" --results "$L" --limit "$N" > "$W/rows.tsv" || exit 1
fi
k=$(head -1 "$W/rows.tsv" | tr '\t' '\n' | grep -nx key | cut -d: -f1)
tail -n +2 "$W/rows.tsv" | cut -f"$k" > "$W/claimed"; cat "$W/claimed" >> "$INF"; printf "%s\t%s\n" "$now" "$(wc -l < "$W/claimed")" >> "$CL"; flock -u 9; exec 9>&-
[ "$(wc -l < "$W/rows.tsv")" -le 1 ] && { echo "queue empty"; exit 3; }
python3 "$HERE/extract_config.py" | python3 -c 'import json,sys;d=json.load(sys.stdin);d["MODE"]="signup";json.dump(d,sys.stdout)' > "$W/config.json" || exit 1
if [ -n "${SPOT:-}" ]; then
# AWS spot box (Ben, #business-outreach 11-12 08:54; cloud seat runs it): the same image and
# lane.py, SHARDS containers side by side, house-IP-free egress. The LAN solve broker is not
# reachable from AWS, so a captcha the hand cannot clear ends blocked. Rows stream back into
# the NAS ledger as they finish, so a reclaimed box loses only its in-flight rows.
SD=/mnt/nas/data/code/projects/cloud/aws-runs/2026-11-12-drover-outreach-spot
SSH="ssh -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30 -i /mnt/nas/data/.secrets/aws-drover-outreach-spot $(awk '{print $1}' $SD/${HOSTFILE:-current-host})"   # cloud 11-17: 2 boxes, current-host and current-host-1
IMG=$(grep -oE 'image: \S+' "$HERE/../k8s/outreach-job.yaml" | head -1 | cut -d' ' -f2)
$SSH "docker image inspect $IMG >/dev/null 2>&1" || docker save "$IMG" | gzip -1 | $SSH 'gunzip | docker load' >/dev/null || exit 1
R=/tmp/$J-$(date +%s); LG=$O/drover-ledger/$J-spot-$(date +%s)
$SSH "mkdir -p $R && cat > $R/rows.tsv" < "$W/rows.tsv" && $SSH "cat > $R/contact-config.json" < "$W/config.json" || exit 1
t0=$(date +%s)
for i in $(seq 0 $((SHARDS-1))); do
  ( $SSH "docker run --rm --security-opt seccomp=unconfined --shm-size=1g -m 2g -e JOB_COMPLETION_INDEX=$i -e DROVER_SHARDS=$SHARDS -e DRY=${DRY:-} -v $R:/lane:ro --entrypoint python3 $IMG -u /opt/drover/outreach/lane.py run --rows /lane/rows.tsv --config /lane/contact-config.json ${DRY:+--dry}" > "$LG-$i.rows" 2> "$LG-$i.err"
    echo $? $(( $(date +%s) - t0 )) > "$W/end-$i" ) &
done; wait
# A shard that stopped short leaves its unreported keys unharvested, so the unclaim trap
# requeues them -- except the row that was in flight when it died, which may have sent:
# record it failed:may-have-sent. A shard that never ran a row (<60s, no output) requeues all.
python3 - "$W/rows.tsv" "$LG" "$SHARDS" "$W" "${DRY:-}" <<'PY'
import csv, json, sys
rows, lg, n, w, dry = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5]
allr = list(csv.DictReader(open(rows, newline=""), delimiter="\t"))
for i in range(n):
    f = f"{lg}-{i}.rows"
    done = {json.loads(l[4:])["key"] for l in open(f) if l.startswith("ROW ")}
    left = [r for r in allr[i::n] if r["key"] not in done]
    rc, secs = (open(f"{w}/end-{i}").read().split() + ["?", "0"])[:2]
    if not left: continue
    print(f"shard {i}: rc={rc} {secs}s, {len(done)} reported, {len(left)} requeued", file=sys.stderr)
    if dry or (not done and int(secs) < 60): continue
    r = left[0]
    with open(f, "a") as o:
        o.write("ROW " + json.dumps({"key": r["key"], "address": r.get("address", ""), "status": "failed:may-have-sent",
                                     "seconds": 0, "note": f"in flight when the spot container exited rc={rc}"}) + "\n")
PY
cat "$LG"-*.rows > "$W/logs"
else
$K delete job $J --ignore-not-found --wait=true >/dev/null
$K delete configmap $J --ignore-not-found >/dev/null
$K delete secret $J-proxy --ignore-not-found >/dev/null
$K create configmap $J --from-file=rows.tsv="$W/rows.tsv" --from-file=contact-config.json="$W/config.json" >/dev/null
# 11-30 business-2 (msg 47e1a764): us-vpn egress. GoDaddy's edge (76.223.105.230, 13.248.243.5) drops TCP from the
# house IP 74.104.230.49 on and off (08:25: 000 from house, 200 via VPN), which was the "GoDaddy outage" and the
# navigate timeouts. vpn-proxy shares one live us exit across the 7 slots; if GoDaddy refuses through it, report
# it blocked and take a fresh exit. NOVPN=1 restores the house IP.
LID=; PX=
if [ -z "${NOVPN:-}" ]; then
  for try in 1 2 3; do
    PX=$(env ${FRESH:+VPN_FRESH=1} LEASE_HOLDER=thread-unibrowse-2 $VP lease us 180 2>"$W/lease.err") || { echo "no lease rc=$?: $(tail -1 "$W/lease.err")"; exit 4; }
    LID=$(grep -oE 'lease [0-9a-f]{8}' "$W/lease.err" | grep -oE '[0-9a-f]{8}$' | tail -1)
    [ "$(timeout 15 curl -s -o /dev/null -m 12 -x "$PX" -w '%{http_code}' https://${GD_PROBE:-curranfence.com}/)" != 000 ] && break
    $VP report "$LID" blocked --site godaddy >/dev/null 2>&1; $VP release "$LID" >/dev/null 2>&1; LID=; PX=; FRESH=1
  done
  [ -n "$PX" ] || { echo "no us exit reaches GoDaddy after 3 tries"; exit 4; }
fi
( umask 077; printf %s "$PX" > "$W/px" ); PX=   # by file, never argv: the URL carries the proxy password
$K create secret generic $J-proxy --from-file=DROVER_PROXY="$W/px" >/dev/null; rm -f "$W/px"
# outreach-job.yaml, renamed. PriorityClass business-outreach (410, preemptionPolicy Never; cluster
# for Ben #business 11-17 18:01): signup pods take the next free slot ahead of the tradedesk replays. The solve broker buys reCAPTCHA + hCaptcha tokens
# (Ben, ask a5d 2026-10-26; was reCAPTCHA-only a3s), inside the lane's one ledger,
# cap $20 (a5d). A widget the paid solver cannot handle still ends the row blocked.
# PAID SOLVES OFF for signups (business-2 11-25 11:47): the broker paused at 49/100; jf+ink went 33/66, 25 of
# their failures "net:no-request" after a bought invisible-reCAPTCHA callback fired and sent nothing. Pods get no
# drover-solver secret, so contact.py never calls the broker. SIGNUP_PAID=1 restores it once the post-solve submit is fixed.
# 11-26 (business 09:31): ON again for every brand but jf. SIGNUP_PAID defaults to 1 and the job's NOPAID_BRANDS=jf
# keeps jf rows from buying; SIGNUP_PAID= (empty) turns paid solves off for every brand.
sed -e "s#name: drover-outreach#name: $J#g; s#name: drover-proxy}#name: $J-proxy}#" \
    -e "s#completions: 4#completions: $SHARDS#; s#parallelism: 4#parallelism: $SHARDS#; s#maxFailedIndexes: 4#maxFailedIndexes: $SHARDS#" \
    -e "/limits:/s#memory: 1536Mi#memory: ${POD_MEM_LIMIT:-${POD_MEM:-1536Mi}}#; s#memory: 1536Mi#memory: ${POD_MEM:-1536Mi}#g" \
    -e "s#priorityClassName: drover-batch#priorityClassName: ${PRIO:-business-outreach}#" \
    -e "${SIGNUP_PAID:+#}s#, {secretRef: {name: drover-solver, optional: true}}##" \
    -e "s#DROVER_SHARDS, value: \"4\"#DROVER_SHARDS, value: \"$SHARDS\"#; s#DRY, value: \"\"#DRY, value: \"${DRY:-}\"#" \
    "$HERE/../k8s/outreach-job.yaml" | { if [ -n "${QF:-}" ]; then python3 "$HERE/qfshard.py"; elif [ -n "${NODE:-}" ]; then python3 "$HERE/nodeplace.py"; else cat; fi; } | $K apply -f - >/dev/null || exit 1
t0=$(date +%s)
# Stop waiting at JOB_DEADLINE (default 150 min, under the cron's 3h timeout). Pods Pending for want of
# cluster room otherwise ran the script into `timeout`, which killed it before harvest, so finished
# shards' rows were never recorded and went back in the queue (11-16 06:37 chunk). Read the logs FIRST,
# then delete the job, so a late-scheduling pod cannot send rows the unclaim trap has requeued.
until $K get job $J -o jsonpath='{.status.conditions[*].type}' | grep -qE 'Complete|Failed'; do
  [ $(( $(date +%s) - t0 )) -ge ${JOB_DEADLINE:-9000} ] && { echo "deadline: harvesting what finished"; break; }
  $K get job $J >/dev/null 2>&1 || { echo "job deleted outside this script: harvesting what finished"; break; }  # 11-20 19:xx: server7 jobs vanished and this loop polled NotFound to the deadline
  sleep 30; done
K="$K" python3 /mnt/nas/data/code/drover/drover/outreach/joblogs.py $J > "$W/logs"
$K delete job $J --ignore-not-found --wait=false >/dev/null
fi
python3 "$HERE/capskip.py" filter < "$W/logs" > "$W/logs.f" && mv "$W/logs.f" "$W/logs"  # cap-refused rows are skipped, not results
grep '^ROW ' "$W/logs" | cut -c5- > "$W/rows.jsonl"
if [ -z "${DRY:-}" ]; then
  ( flock 9; python3 "$HERE/lane.py" harvest --results "$L" ${RK:+--keys "@$RK"} < "$W/logs" ) 9>"$LK"
  # Spot has no solver. Its blocked keys go to the retry queue ($RQ), which the barn pods (which have
  # the solver) run before fresh rows (business 11-17 18:05: "captcha rows stay on barn pods").
  # They used to go on captcha-skipped.keys, which drops them from every lane.
  [ -n "${SPOT:-}" ] && ( flock 9; python3 - "$W/rows.jsonl" "$RQ" <<'PY'
import json, os, sys
rq = sys.argv[2]
have = set(open(rq).read().split()) if os.path.exists(rq) else set()
rs = [json.loads(l) for l in open(sys.argv[1])]
new = list(dict.fromkeys(r["key"] for r in rs if r["status"] == "blocked" and r["key"] not in have))  # one retry only: SPOT rows are fresh picks
with open(rq, "a") as o: o.writelines(k + "\n" for k in new)
PY
  ) 9>"$LK"
  python3 - "$W/rows.jsonl" >> "$DONE" <<'EOF'
import json, sys, time
for l in open(sys.argv[1]):
    r = json.loads(l)
    brand, domain, addr = r["key"].split("|")
    res = r["status"] if r["status"] in ("submitted", "noform") else "blocked"
    note = (r["status"] + ": " + (r.get("note") or ""))[:160].replace("\t", " ").replace("\n", " ")  # business 11-23: diagnose blocked signups
    print("\t".join([time.strftime("%Y-%m-%d %H:%M"), brand, domain, addr, res, note]))
EOF
fi
python3 -c '
import sys, json, collections
rs = [json.loads(l) for l in open(sys.argv[1])]
print("rows", len(rs), dict(collections.Counter(r["status"] for r in rs)))
for r in rs[:int(sys.argv[2])]: print(" ", r["key"][:50], r["status"], r["seconds"], r["note"][:90])' "$W/rows.jsonl" "${SHOW:-0}"
echo "wall $(( $(date +%s) - t0 ))s for $(( $(wc -l < "$W/rows.tsv") - 1 )) rows on $SHARDS pods"
