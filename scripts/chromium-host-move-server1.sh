#!/usr/bin/env bash
# One-shot cutover: unibrowse container Chromium hosts office -> server1 (2026-11-23,
# agents ASSIGN a4z). Run on office. Prints only state lines and failures.
# ⛔ Order matters: office's hosts are STOPPED before server1 starts, because both
# mount the same NAS profiles and two Chromes on one profile corrupt it.
set -u
S1=192.168.1.43; S4=192.168.1.168; SSH="ssh -p 4999 -o BatchMode=yes"
REPO=/mnt/nas/data/code/unibrowse

echo "== stop office hosts + their office forwarders"
docker update --restart=no unibrowse-chromium-host unibrowse-chromium-host-chrome unibrowse-chfwd unibrowse-chfwd-chrome >/dev/null
docker stop -t 20 unibrowse-chromium-host unibrowse-chromium-host-chrome unibrowse-chfwd unibrowse-chfwd-chrome
docker ps --format '{{.Names}}' | grep -E 'chromium-host|chfwd' && { echo "FAIL: office host still running"; exit 1; }

echo "== start on server1"
$SSH ben@$S1 "cd $REPO && docker compose -p unibrowse -f docker-compose.yml -f docker-compose.server1.yml \
  --profile chromium-host --profile chromium-host-chrome up -d chromium-host chromium-host-chrome mcp-fwd 2>&1 | tail -5"
for i in $(seq 1 30); do
  a=$(curl -s -m 3 http://$S1:9020/processes); b=$(curl -s -m 3 http://$S1:9021/processes)
  [ -n "$a" ] && [ -n "$b" ] && break; sleep 2
done
echo "server1 :9020 -> ${a:-NO ANSWER}"; echo "server1 :9021 -> ${b:-NO ANSWER}"
[ -n "$a" ] && [ -n "$b" ] || { echo "FAIL: server1 hosts not answering"; exit 1; }

echo "== repoint server4 forwarders"
$SSH ben@$S4 'set -e
for pair in "unibrowse-chfwd-net chromium-host 10.77.0.2 9020" "unibrowse-chfwd-chrome-net chromium-host-chrome 10.77.0.3 9021"; do
  set -- $pair
  docker rm -f $1 >/dev/null
  docker run -d --name $1 --restart unless-stopped --memory 64m --cpus 0.25 \
    --network unibrowse_unibrowse-network --ip $3 --network-alias $2 \
    alpine/socat:latest TCP-LISTEN:9020,fork,reuseaddr TCP:'$S1':$4 >/dev/null
done
docker exec unibrowse-mcp-server sh -c "wget -qO- -T 5 http://chromium-host:9020/processes | head -c 120; echo; wget -qO- -T 5 http://chromium-host-chrome:9020/processes | head -c 120; echo"'
echo "== done $(date +%H:%M:%S)"
