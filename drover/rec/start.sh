#!/bin/sh
# The YouTube recorder on drover: rig/srv.py unchanged, with drover/rec/playwright standing in for Playwright.
# Same door as rig/start.sh (POST Python to http://127.0.0.1:$PORT/). Runs on server4 (n8n is at localhost:5679 there).
#   OUT=dir PROF=profile-copy PORT=8798 DISP=118 ./start.sh
# Stop: POST 'ctx.close()', then docker rm -f ytrec-drover
D=$(cd "$(dirname "$0")/.." && pwd); Y=/mnt/nas/data/code/freelance/research/youtube; R=${RIG:-$Y/rig}
OUT=${OUT:-$PWD/out}; PROF=${PROF:?PROF is the Chrome profile directory (a copy, never rig-profile while ytrec runs)}; NAME=${NAME:-ytrec-drover}
mkdir -p "$OUT"; docker rm -f "$NAME" >/dev/null 2>&1
docker run -d --init --name "$NAME" --network host --ipc host --security-opt seccomp=unconfined --user 1000:1000 -e HOME=/tmp \
  -e PORT="${PORT:-8798}" -e DISPLAY=":${DISP:-118}" -e FONTJS="${FONTJS:-/w/font.js}" -e BYPASS_CSP="${BYPASS_CSP:-0}" -e PYTHONPATH=/d/rec -e PYTHONDONTWRITEBYTECODE=1 ${TZ_:+-e TZ=$TZ_} \
  -v "$R":/w:ro -v "$D":/d:ro -v "$D/worker/drover_worker.py":/opt/drover/worker/drover_worker.py:ro -v "$OUT":/out -v "$PROF":/prof -v "$Y":/eps:ro -v /mnt/nas/data/pushbuild-media/youtube:/media \
  -v /mnt/nas/data/code/scripts/google-apis/.google/workspace-service-account.json:/sa.json:ro \
  -v /mnt/nas/data/.secrets/google-workspace-ops-pushbuild.env:/sec/env:ro -v /mnt/nas/data/.secrets/microsoft365-pushbuild.env:/sec/ms:ro \
  --memory 6g --memory-swap 6g --cpus 8 --pids-limit 1024 --entrypoint sh "${IMG:-drover-rec:2026-11-22}" -c 'cd /w && exec python3 -u srv.py'
echo "waiting for: curl -s -X POST --data-binary 'print(1)' http://127.0.0.1:${PORT:-8798}/"
