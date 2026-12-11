#!/usr/bin/env python3
"""Call one Pushbuild Connect MCP tool from the shell (human-mode lane: Connect drives a real
browser on Ben's MacBook with OS-level input).

  connect-call.py connect_start '{"org":"gOxJ7psahYWaGpN1","device":"YZAnaBVzFrCq-_He","mode":"drive","reason":"..."}'
  connect-call.py connect_click '{"session":"S","target":{"point":[x,y]}}'     # 2560x1600 screenshot px
  connect-call.py connect_type  '{"session":"S","text":"...","submit":true}'   # types at the cursor
  connect-call.py connect_screenshot '{"session":"S"}' --png /tmp/x.png        # saves the image
  connect-call.py connect_end '{"session":"S"}'

MacBook asleep -> "[asleep]": wait ~8 s and retry connect_start. Desktop-app sessions expose no web
DOM (connect_tabs/read are browser-only): read the page from the screenshot. Built by unibrowse
2026-11-15 for shopping's Amazon CS chat (Ben, #shopping + #unibrowse 17:42-17:44).
"""
import base64, json, os, sys, urllib.request

for line in open("/mnt/nas/data/.secrets/pushbuild-connect-agent.env"):
    if "=" in line and not line.lstrip().startswith("#"):
        k, v = line.rstrip("\n").split("=", 1)
        os.environ.setdefault(k, v)

name, args = sys.argv[1], json.loads(sys.argv[2])
# A string arg "@secret:<file in /mnt/nas/data/.secrets>:<KEY>" is replaced here, in-process, by that
# key's value, so a password reaches connect_type without passing through argv, a log or an agent.
def _sub(v):
    if isinstance(v, dict): return {k: _sub(x) for k, x in v.items()}
    if isinstance(v, list): return [_sub(x) for x in v]
    if isinstance(v, str) and v.startswith("@secret:"):
        f, key = v[8:].rsplit(":", 1)
        key, _, fmt = key.partition("|")   # "|mmyy": MM/YYYY -> MM/YY for card-expiry fields
        p = os.path.realpath(os.path.join("/mnt/nas/data/.secrets", f))
        if not p.startswith("/mnt/nas/data/.secrets/"): sys.exit("secret path outside .secrets")
        for line in open(p):
            if line.startswith(key + "="):
                val = line.rstrip("\n").split("=", 1)[1]
                if fmt == "mmyy":
                    m, y = val.split("/"); val = f"{int(m):02d}/{y[-2:]}"
                return val
        sys.exit(f"no {key} in {f}")
    return v
args = _sub(args)
png = sys.argv[sys.argv.index("--png") + 1] if "--png" in sys.argv else None
req = urllib.request.Request(os.environ["MCP"], json.dumps(
    {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}).encode(),
    {"Authorization": "Bearer " + os.environ["TOKEN"], "content-type": "application/json",
     "accept": "application/json, text/event-stream"})
t = urllib.request.urlopen(req, timeout=90).read().decode()
t = t if t.startswith("{") else next(x[6:] for x in t.splitlines() if x.startswith("data: "))
for c in json.loads(t).get("result", {}).get("content", []):
    if c.get("type") == "image":
        if png:
            open(png, "wb").write(base64.b64decode(c["data"]))
            print("saved", png)
        else:
            print("<image: pass --png PATH to save it>")
    else:
        print(c.get("text", ""))
