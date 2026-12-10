#!/bin/bash
# kl.sh: stands in for the few kubectl calls the outreach lane runners make, and runs the
# lane as local docker containers on office instead of a barn Indexed Job.
# Why: the cluster preempts idle-batch drover pods for tradedesk-book (cluster seat 11-06
# 09:37: no protected class, no reservation; office docker OK at --memory=3g --cpus=2 each).
# Supported: delete job|configmap|secret, create configmap|secret, apply -f -, logs -l job-name=X,
#            get job X -o jsonpath=... (prints Complete when every shard container has exited).
ST=/home/ben/.local/state/drover-kl
MAXSH=${KL_MAX_SHARDS:-3}
KC="kubectl --kubeconfig=/mnt/nas/data/code/server_admin/k8s-credentials/clusters/barn-cluster.yaml -n drover"
mkdir -p -m 700 "$ST"
ctrs() { docker ps -a --format '{{.Names}}' | grep -E "^$1-l[0-9]+$"; }
case "$1 $2" in
"delete job")
  for c in $(ctrs "$3"); do docker rm -f "$c" >/dev/null 2>&1; done; rm -rf "${ST:?}/$3" ;;
"delete configmap"|"delete secret") rm -rf "${ST:?}/cm-$3" "${ST:?}/sec-$3" ;;
"create configmap")
  d="$ST/cm-$3"; mkdir -p -m 700 "$d"
  for a in "$@"; do case "$a" in --from-file=*) kv=${a#--from-file=}; cp "${kv#*=}" "$d/${kv%%=*}";; esac; done ;;
"create secret")
  d="$ST/sec-$4"; mkdir -p -m 700 "$d"; umask 177; : > "$d/env"
  for a in "$@"; do case "$a" in --from-literal=*) echo "${a#--from-literal=}" >> "$d/env";; esac; done ;;
"apply -f")
  y=$(cat); name=$(grep -m1 -oE 'name: drover-[a-z0-9-]+' <<<"$y" | cut -d' ' -f2)
  img=$(grep -m1 -oE 'image: [^ ]+' <<<"$y" | cut -d' ' -f2)
  n=$(grep -m1 -oE 'DROVER_SHARDS, value: "[0-9]+"' <<<"$y" | grep -oE '[0-9]+'); [ "${n:-1}" -gt "$MAXSH" ] && n=$MAXSH
  cmd=$(grep -m1 -oE 'exec python3 [^"]+' <<<"$y" | sed 's/ \${DRY:+--dry}//')
  # unibrowse 11-20: since drover 87dd473 (11-14) the job command is a ledger-wrapped heredoc with no `exec python3`;
  # run lane.py directly on the shared rows, sharded by the env below (no NAS ledger on office)
  [ -z "$cmd" ] && cmd=$(grep -m1 -oE 'python3 -u /opt/drover/outreach/lane.py run [^|]+' <<<"$y" | sed -e 's/ \${DRY:+--dry}//' -e 's#/tmp/mine.tsv#/lane/rows.tsv#' -e 's/ *$//')
  [ -n "$cmd" ] || { echo "kl.sh: no lane command found in job yaml" >&2; exit 1; }
  cm=$(grep -m1 -oE 'configMap: \{name: drover-[a-z0-9-]+' <<<"$y" | grep -oE 'drover-[a-z0-9-]+')
  sec=$(grep -m1 -oE 'secretRef: \{name: drover-proxy[a-z0-9-]*' <<<"$y" | grep -oE 'drover-proxy[a-z0-9-]*')
  j="$ST/$name"; mkdir -p -m 700 "$j"; umask 177
  cat "$ST/sec-$sec/env" > "$j/env"
  $KC get secret drover-solver -o go-template='{{range $k,$v := .data}}{{$k}}={{$v|base64decode}}{{"\n"}}{{end}}' >> "$j/env" 2>/dev/null
  # office ufw drops container->host, so 192.168.1.199:18791 times out from a lane container (11-06: 53 rows
  # "solve broker unreachable"); reach the broker container directly on the default bridge instead
  # 11-23: the broker lives on server1 now; office's old container is exited and inspect printed "invalid IP",
  # giving a URL with a space (every office-fallback solve "unreachable"). Rewrite only for a RUNNING local broker.
  bip=$(docker inspect drover-solve-broker -f '{{if .State.Running}}{{.NetworkSettings.Networks.bridge.IPAddress}}{{end}}' 2>/dev/null)
  [[ "$bip" =~ ^[0-9]+(\.[0-9]+){3}$ ]] && sed -i "s#^DROVER_SOLVER_URL=.*#DROVER_SOLVER_URL=http://$bip:18791/solve#" "$j/env"
  # unibrowse 12-01: the job yaml's env is not carried here, so a lane's SOLVE_LANE (e.g. lcf's $0.50/day reserve, /solve/lcf) was lost on office
  sl=$(grep -m1 -oE 'SOLVE_LANE, value: [a-z0-9]+' <<<"$y" | awk '{print $NF}')
  [ -n "$sl" ] && { echo "SOLVE_LANE=$sl" >> "$j/env"; sed -i "s#^\(DROVER_SOLVER_URL=.*/solve\)/*\$#\1/$sl#" "$j/env"; }
  # unibrowse 12-10: the same ufw drop hits a vpn-proxy lease URL on office (192.168.1.199:<port>): every row ran
  # ~340s to "noform / no-email-input" with exitIp null. Point the proxy at the lease container's bridge IP instead.
  pp=$(grep -m1 -oE '^DROVER_PROXY=.*@(192\.168\.1\.199|172\.17\.0\.1|127\.0\.0\.1):[0-9]+' "$j/env" | grep -oE '[0-9]+$')
  if [ -n "$pp" ]; then
    for c in $(docker ps --filter "publish=$pp" --format '{{.Names}}'); do
      cip=$(docker inspect "$c" -f '{{if .NetworkSettings.Networks.bridge}}{{.NetworkSettings.Networks.bridge.IPAddress}}{{end}}' 2>/dev/null)
      [[ "$cip" =~ ^[0-9]+(\.[0-9]+){3}$ ]] && { sed -i -E "s#^(DROVER_PROXY=.*@)[0-9.]+:$pp#\1$cip:8888#" "$j/env"; break; }
    done
  fi
  for i in $(seq 0 $((n-1))); do
    docker run -d --init --name "$name-l$i" --memory=3g --cpus=2 --shm-size=512m --security-opt seccomp=unconfined \
      -v "$ST/cm-$cm:/lane:ro" -v /mnt/nas/data/code/business/outreach/bin:/gate:ro --env-file "$j/env" -e JOB_COMPLETION_INDEX=$i -e DROVER_SHARDS=$n \
      --entrypoint sh "$img" -c "$cmd" >/dev/null || exit 1
  done
  echo "job.batch/$name local x$n" ;;
"logs -l")
  for c in $(ctrs "${3#job-name=}"); do docker logs "$c" 2>&1; done ;;
"get job")
  cs=$(ctrs "$3"); [ -z "$cs" ] && exit 0
  live=$(for c in $cs; do docker inspect -f '{{.State.Running}}' "$c"; done | grep -c true)
  [ "$live" -eq 0 ] && echo Complete ;;
*) echo "kl.sh: unsupported: $*" >&2; exit 2 ;;
esac
