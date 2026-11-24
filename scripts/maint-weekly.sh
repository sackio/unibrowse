#!/usr/bin/env bash
# maint-weekly.sh — weekly unibrowse hygiene report. Prints ONLY findings; silent = clean.
# Promise p43 (unibrowse ledger). Companion to maint-daily.sh. Built by the unibrowse seat 2026-11-24.
# ⛔ READ-ONLY: it never deletes, edits or restarts anything. Every line is a candidate for a human decision.
#   (1) macros: unused >= MACRO_DAYS (lastVerified, which every execution bumps), never run, duplicate site+name,
#       identical code under two ids
#   (2) recordings: count, oldest, events size (auto-capture is Ben's ask: report only, never propose opt-in)
#   (3) fetched files: mongo rows with no file on disk, files on disk with no row, bytes held
#   (4) drover: profiles.json standing profiles vs keepwarm cron (url/expect must match), and whether a vault
#       .env with a matching SITE_URL host exists so a re-sign can run unattended. Reads SITE_URL only.
#   (5) tools: socket-forwarded tools with zero `[Call]` log lines in TOOL_DAYS days (server-side tools are
#       not measurable from that log; see the note in section 5)
set -uo pipefail
REPO=/mnt/nas/data/code/unibrowse
S4=192.168.1.168
MACRO_DAYS=${MACRO_DAYS:-60}
TOOL_DAYS=${TOOL_DAYS:-7}
FETCHED=/mnt/nas/data/files/unibrowse-fetched
PROFILES=/mnt/nas/data/code/drover/drover/flows/profiles.json
VAULT=/mnt/nas/data/.secrets
s4() { timeout 120 ssh -n -o BatchMode=yes -o ConnectTimeout=10 -p 4999 ben@$S4 "$@" 2>/dev/null; }
mongo() { s4 "docker exec unibrowse-mongodb mongosh unibrowse --quiet --eval '$1'"; }

# (1) macros
out=$(mongo "
const cut = new Date(Date.now() - $MACRO_DAYS*86400e3), r = [], per = {}, detail = \"${MACRO_DETAIL:-}\" !== \"\";
db.macros.find({}, {id:1, site:1, name:1, usageCount:1, lastVerified:1, createdAt:1}).forEach(m => {
  const last = m.lastVerified || m.createdAt, never = !m.usageCount && m.createdAt < cut, idle = m.usageCount && last < cut;
  if (!never && !idle) return;
  const s = (per[m.site] = per[m.site] || {never: 0, idle: 0});
  never ? s.never++ : s.idle++;
  if (detail) r.push(\"(1) \" + (never ? \"never run\" : \"idle since \" + last.toISOString().slice(0,10)) + \": \" + m.site + \"/\" + m.name + \" \" + m.id);
});
Object.entries(per).sort((a, b) => (b[1].never + b[1].idle) - (a[1].never + a[1].idle))
  .forEach(([k, v]) => r.push(\"(1) \" + k + \": \" + v.idle + \" idle >= $MACRO_DAYS d, \" + v.never + \" never run\"));
if (Object.keys(per).length && !detail) r.push(\"(1) per-macro ids: MACRO_DETAIL=1 scripts/maint-weekly.sh\");
db.macros.aggregate([{\$group: {_id: {s: \"\$site\", n: \"\$name\"}, ids: {\$push: \"\$id\"}, c: {\$sum: 1}}}, {\$match: {c: {\$gt: 1}}}])
  .forEach(g => r.push(\"(1) duplicate name \" + g._id.s + \"/\" + g._id.n + \": \" + g.ids.join(\" \")));
const byCode = {};
db.macros.find({}, {id:1, site:1, name:1, code:1}).forEach(m => {
  const k = (m.code || \"\").replace(/\\s+/g, \"\"); if (!k) return;
  (byCode[k] = byCode[k] || []).push(m.site + \"/\" + m.name + \" \" + m.id);
});
Object.values(byCode).filter(v => v.length > 1).forEach(v => r.push(\"(1) identical code: \" + v.join(\" | \")));
print(r.join(\"\\n\"));
")
[ $? -ne 0 ] && echo "(1) could not query macros on server4" || { [ -n "$out" ] && echo "$out"; }

# (2) recordings
mongo '
const a = db.recordings.aggregate([{$group: {_id: null, n: {$sum: 1}, oldest: {$min: "$startTime"}}}]).toArray()[0] || {n: 0};
const ev = db.recording_events.stats(1048576).size, rec = db.recordings.stats(1048576).size;
print("(2) recordings: " + a.n + ", oldest " + (a.oldest ? new Date(a.oldest).toISOString().slice(0,10) : "-") +
      ", events " + Math.round(ev) + " MB, metadata " + Math.round(rec) + " MB");
' || echo "(2) could not query recordings on server4"

# (3) fetched files: compare mongo rows to one directory listing (no NAS walk)
rows=$(mongo 'db.fetched_files.find({}, {_id: 0, storedName: 1, bytes: 1}).forEach(f => print((f.storedName || "") + "\t" + (f.bytes || 0)))')
if [ -z "$rows" ]; then echo "(3) could not query fetched_files on server4"; else
  ROWS="$rows" python3 - "$FETCHED" <<'PY'
import os, sys
d = sys.argv[1]
rows = dict(l.split("\t") for l in os.environ["ROWS"].splitlines() if "\t" in l)
# regular files only: per-seat subdirectories (bids/, health/...) hold their own fetches and have no top-level row
disk = {n for n in os.listdir(d) if os.path.isfile(os.path.join(d, n))} if os.path.isdir(d) else set()
gone = [n for n in rows if n and n not in disk]
stray = sorted(disk - set(rows))
held = sum(int(rows[n]) for n in rows if n in disk)
print(f"(3) fetched: {len(rows)} rows, {len(disk)} files, {held/1e6:.0f} MB held")
if gone: print(f"(3) {len(gone)} rows have no file in {d} (fetched by a browser that ships to its own machine, or deleted)")
if stray: print(f"(3) {len(stray)} files have no row, e.g. {', '.join(stray[:3])}")
PY
fi

# (4) drover catalog vs keepwarm cron vs vault
CRON="$(crontab -l 2>/dev/null)" python3 - "$PROFILES" "$VAULT" <<'PY'
import json, os, re, shlex, sys, urllib.parse
prof = {k: v for k, v in json.load(open(sys.argv[1])).items() if isinstance(v, dict)}
cron = {}
for line in os.environ["CRON"].splitlines():
    if "keepwarm.py" not in line or line.lstrip().startswith("#"):
        continue
    try: a = shlex.split(line.split("keepwarm.py", 1)[1])
    except ValueError: continue
    o = {a[i]: a[i + 1] for i in range(len(a) - 1) if a[i].startswith("--")}
    name = os.path.basename(o.get("--profile", ""))
    cron[name] = o
host = lambda u: re.sub(r"^www\.", "", urllib.parse.urlsplit(u or "").netloc.lower())
reg = lambda h: ".".join(h.split(".")[-2:])       # registrable domain, close enough for .com/.ai/.io
sites, loose, nokeys = {}, [], []
for f in sorted(os.listdir(sys.argv[2])):
    if not f.endswith(".env"): continue
    path = os.path.join(sys.argv[2], f)
    try:
        if os.stat(path).st_mode & 0o077: loose.append(f)
        keys = set()
        for l in open(path):
            k = l.split("=", 1)[0].strip()
            if "=" in l and not l.lstrip().startswith("#"): keys.add(k)   # key NAMES only
            if l.startswith("SITE_URL="):            # the only VALUE read
                sites.setdefault(reg(host(l.split("=", 1)[1].strip())), []).append(f)
        # an account login file (has a PASSWORD) should say where it signs in and as whom
        if "PASSWORD" in keys and not ({"SITE_URL"} <= keys and keys & {"LOGIN", "EMAIL"}): nokeys.append(f)
    except OSError: pass
if loose: print(f"(4) {len(loose)} vault .env not mode 600: {' '.join(loose)}")
if nokeys: print(f"(4) {len(nokeys)} vault login .env missing SITE_URL or LOGIN/EMAIL (mostly pre-convention), "
                 f"e.g. {' '.join(nokeys[:5])}" + ("" if os.environ.get("MACRO_DETAIL") else "; all: MACRO_DETAIL=1")
                 + (f"\n(4)   {' '.join(nokeys)}" if os.environ.get("MACRO_DETAIL") else ""))
for n, p in prof.items():
    if p.get("kind") != "standing": continue
    c = cron.get(n)
    if not c: print(f"(4) standing profile {n} has no active keepwarm cron"); continue
    if c.get("--url") != p.get("url"): print(f"(4) {n}: cron url {c.get('--url')} != profiles.json {p.get('url')}")
    if c.get("--expect") != p.get("expect"): print(f"(4) {n}: cron --expect differs from profiles.json")
for n in cron:
    if n not in prof: print(f"(4) keepwarm cron for {n} is not in profiles.json")
for n, p in prof.items():
    u = p.get("url") or (cron.get(n) or {}).get("--url")
    if u and reg(host(u)) not in sites:
        print(f"(4) {n}: no vault .env with SITE_URL on {host(u)} (a logout needs a human re-sign)")
PY

# (5) tools never called
used=$(s4 "docker logs --since $((TOOL_DAYS*24))h unibrowse-mcp-server 2>&1 | grep -oE '\[Call\] browser_[a-z_]+' | sort -u")
if [ -z "$used" ]; then echo "(5) could not read mcp-server call log on server4"; else
  # `[Call]` is logged in sendSocketMessage (src/context.ts), so it names SOCKET commands, not MCP tools.
  # Only a tool that forwards a socket message of its own name is measurable; server-side tools
  # (execute_macro, captcha, fetch_to_server...) never appear and are left out rather than reported idle.
  idle=$(cd "$REPO" && grep -ohE 'sendSocketMessage\("browser_[a-z_]+"' -r src/tools | grep -oE 'browser_[a-z_]+' | sort -u \
         | comm -12 - <(grep -oE 'z\.literal\("browser_[a-z_]+"\)' src/types/tool-schemas.ts | grep -oE 'browser_[a-z_]+' | sort -u) \
         | comm -23 - <(sed 's/\[Call\] //' <<<"$used" | sort -u))
  [ -n "$idle" ] && echo "(5) $(wc -l <<<"$idle") tools with no call in ${TOOL_DAYS}d: $(tr '\n' ' ' <<<"$idle")"
fi
exit 0
