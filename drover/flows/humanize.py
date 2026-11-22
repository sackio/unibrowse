#!/usr/bin/env python3
"""humanize -- the HUMAN-MODE twin of every stored unibrowse macro.

Ben, #unibrowse-v2 2026-11-01: convert "any old style programmatic macro from
unibrowse ... into a human usage script in drover", keep "human mode and
programmatic versions of the same macros", and do not lose stealth: reads stay
programmatic, writes become real input.

  humanize.py convert [--all | NAME ...]     macro store -> convert/human/<site>/<name>.json
  humanize.py show NAME                       the converted steps + flags
  humanize.py run NAME --profile P --seat S [--egress us-vpn] [--param k=v ...]
                       [--stop-before REGEX] [--force]

`run` drives a LIVE session (flows/live.py). Two ways to run, picked by itself:
  bridge  the macro's own code, control flow and all, with every write served as
          real input (flows/bridge.py). The default for every stored macro.
  steps   a linear step list: hand-written and recorded twins, and `--linear`.
It refuses a twin whose status is `partial`/`failed` (a write that has no human
equivalent) unless --force, and `--stop-before` refuses to act on any
target whose text matches -- the airtight "do not Submit" guard for tests on
live accounts.
"""
import argparse, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
CONV = os.path.join(os.path.dirname(HERE), "convert")
HUMAN = os.path.join(CONV, "human")
NODE = "node:22-alpine3.24"
MONGO = ("ssh", "-p", "4999", "ben@192.168.1.168",
         "docker exec unibrowse-mongodb mongoexport --quiet -d unibrowse -c macros --jsonArray")


def slug(s):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s or "none").strip("-")[:80] or "none"


def export_macros():
    p = subprocess.run(MONGO, capture_output=True, text=True, timeout=120)
    if p.returncode:
        raise SystemExit("macro export failed: " + p.stderr[-300:])
    return json.loads(p.stdout)


def convert(names, everything):
    macros = export_macros()
    if not everything:
        want = set(names)
        macros = [m for m in macros if m.get("name") in want or m.get("id") in want]
        missing = want - {m.get("name") for m in macros} - {m.get("id") for m in macros}
        if missing:
            print("not in the store:", ", ".join(sorted(missing)), file=sys.stderr)
    tmp = os.path.join(CONV, ".batch-in.json")
    with open(tmp, "w") as fh:
        json.dump(macros, fh)
    js = ("import fs from 'node:fs'; import {convert} from '/c/macro2drover.mjs'; import {twin} from '/c/twin.mjs';"
          "const a=JSON.parse(fs.readFileSync('/c/.batch-in.json','utf8'));"
          "process.stdout.write(JSON.stringify(a.map(m=>{const x={...m,id:m.id||(m._id&&m._id.$oid)};"
          "let r;try{r=convert(x)}catch(e){r={macro:{name:m.name,site:m.site,id:x.id,version:m.version,kind:m.kind||'page'},status:'crash',flags:[{kind:'crash',note:String(e)}],steps:[],params:{}}}"
          "return twin(x,r)})))")
    p = subprocess.run(["docker", "run", "--rm", "-v", f"{CONV}:/c", NODE, "node", "--input-type=module", "-e", js],
                       capture_output=True, text=True, timeout=300)
    os.unlink(tmp)
    if p.returncode:
        raise SystemExit("converter failed: " + p.stderr[-400:])
    out = json.loads(p.stdout)
    tally = {}
    for r in out:
        m = r["macro"]
        d = os.path.join(HUMAN, slug(m.get("site")))
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, slug(m.get("name")) + ".json")
        tally[r["status"]] = tally.get(r["status"], 0) + 1
        # skip the write when only converted_at would change (Ben, #code ask a2w)
        try:
            with open(path) as fh:
                old = json.load(fh)
            old.pop("converted_at", None)
            # A hand-written twin ("hand": true) replaces a conversion that could
            # not express the flow; a re-convert must not clobber it. Its macro
            # version still feeds the staleness guard in `run`.
            if old.get("hand"):
                tally["hand-kept"] = tally.get("hand-kept", 0) + 1
                continue
            if old == r:
                tally["unchanged"] = tally.get("unchanged", 0) + 1
                continue
        except (OSError, ValueError):
            pass
        r["converted_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        with open(path, "w") as fh:
            json.dump(r, fh, indent=1)
    print(json.dumps({"converted": len(out), **tally}))


def current_version(mid):
    q = 'db.macros.findOne({id: %s}, {version: 1, _id: 0})' % json.dumps(mid)
    p = subprocess.run(("ssh", "-p", "4999", "ben@192.168.1.168",
                        "docker exec unibrowse-mongodb mongosh --quiet unibrowse --eval " + json.dumps("JSON.stringify(" + q + ")")),
                       capture_output=True, text=True, timeout=30)
    try:
        return json.loads(p.stdout.strip() or "null")["version"]
    except Exception:
        return None


SECRET_SEL = re.compile(r"password|passwd|otp|one-time|2fa|totp|cvv|cvc|card-?number|cc-number|secret|api.?key", re.I)


def find(name):
    """A macro's name, "site/name" when two sites share one (list-orders), or its id."""
    site, _, base = name.rpartition("/")
    hits = []
    for root, _, files in os.walk(HUMAN):
        for f in files:
            if f == slug(base) + ".json" and (not site or os.path.basename(root) == slug(site)):
                hits.append(os.path.join(root, f))
    if len(hits) > 1:
        raise SystemExit(f"{name!r} is on more than one site: " + ", ".join(os.path.basename(os.path.dirname(p)) + "/" + base for p in hits))
    if hits:
        return json.load(open(hits[0]))
    if re.fullmatch(r"[0-9a-f-]{36}", name):
        return find_id(name)
    raise SystemExit(f"no human version of {name!r} -- run: humanize.py convert {name}")


def find_id(mid):
    for root, _, files in os.walk(HUMAN):
        for f in files:
            if f.endswith(".json"):
                h = json.load(open(os.path.join(root, f)))
                if mid in (h["macro"].get("id"), h["macro"].get("name")) and h.get("bridge"):
                    if h["status"] in BAD:
                        raise RuntimeError(f"macro {mid} is {h['status']}")
                    return h
    raise RuntimeError(f"no human version of macro {mid!r}")


BAD = ("partial", "failed", "crash")


def fill(v, params):
    if isinstance(v, str):
        if v == "{{params}}":
            return json.dumps(params)
        return re.sub(r"\{\{(\w+)\}\}", lambda m: str(params.get(m.group(1), m.group(0))), v.replace("{{params}}", json.dumps(params)))
    if isinstance(v, dict):
        return {k: fill(x, params) for k, x in v.items()}
    if isinstance(v, list):
        return [fill(x, params) for x in v]
    return v


def run(a):
    sys.path.insert(0, HERE)
    from live import Live
    h = find(a.name)
    if h["status"] in ("partial", "failed", "crash") and not a.force:
        raise SystemExit(f"{a.name} is {h['status']}: " + "; ".join(f"{f['kind']} line {f.get('line')}" for f in h["flags"] if f["kind"].startswith(("write-", "parse", "not-", "crash"))))
    # ⛔ STALENESS GUARD (agreed with unibrowse 2026-11-01): a converted copy
    # older than the macro in the store is a drifted WRITE flow -- refuse it.
    cur = current_version(h["macro"]["id"]) if h["macro"].get("id") else None
    if cur and cur != h["macro"].get("version") and not a.force:
        raise SystemExit(f"{a.name}: human copy is v{h['macro'].get('version')}, store has v{cur} -- "
                         f"re-run: humanize.py convert {a.name}")
    params = dict(kv.split("=", 1) for kv in a.param)
    env_names = [v["env"] for v in h.get("params", {}).values() if isinstance(v, dict) and v.get("env")]
    for kv in a.param_env:                      # a secret: the value comes from the environment, never argv
        k, e = kv.split("=", 1)
        if not os.environ.get(e):
            raise SystemExit(f"--param-env {k}: ${e} is not set")
        params[k] = os.environ[e]
    if a.params_json:
        params = {**json.loads(a.params_json), **params}
    stop = re.compile(a.stop_before, re.I) if a.stop_before else None
    if h.get("bridge") and not a.linear:
        import bridge
        with Live(a.profile, a.seat, a.egress) as s:
            if a.url:
                s.nav(a.url)
            if h["bridge"]["kind"] == "read":
                r = s.op("eval_main" if h["bridge"].get("world") == "main" else "eval",
                         expr="(%s)(%s)" % (h["bridge"]["js"], json.dumps(params)))
                res = {"status": "error" if "error" in r else "done", "actions": 0, **r}
            else:
                res = bridge.run_twin(s, h, params, find_id, stop, log=lambda m: print(m, flush=True))
        print(json.dumps(res)[:20000])
        raise SystemExit(0 if res["status"] in ("done", "navigated", "stopped") else 1)
    results = {}
    with Live(a.profile, a.seat, a.egress, env=env_names) as s:
        if a.url:                       # a page macro runs on the page it was written for
            s.nav(a.url)
        for i, st in enumerate(fill(h["steps"], params)):
            do = st["do"]
            if do in ("click", "type", "press", "focus") and stop:
                t = (s.sense(st.get("sel"), st.get("text")) or {}).get("target") or {}
                if stop.search((t.get("text") or "") + " " + (st.get("text") or "")):
                    print(json.dumps({"step": i, "stopped": "matches --stop-before", "target": t.get("text")}))
                    break
            if do == "nav":
                r = s.nav(st["url"])
            elif do == "click" or do == "focus":
                r = s.act("click", sel=st.get("sel"), text=st.get("text"))
            elif do == "type":
                # Anything that looks like a credential takes the focus-asserting secret path.
                secret = bool(st.get("env")) or bool(SECRET_SEL.search(st.get("sel") or ""))
                kw = {"value": os.environ.get(st["env"], "") if st.get("env") else st.get("text", ""), "sensitive": secret}
                r = s.act("type", sel=st.get("sel"), clear=True, **kw)
            elif do == "paste":
                r = s.act("paste", sel=st.get("sel"), value=st.get("text", ""))
            elif do == "press":
                r = s.act("key", sel=st.get("sel"), key=st["key"])
            elif do == "wait":
                time.sleep(float(st.get("seconds", 1))); r = {"ok": True}
            elif do == "waitfor":
                r = {"ok": bool(s.wait_for(st.get("sel"), text=st.get("text")))}
            elif do == "eval":
                r = {"value": s.read(st["js"])}
                results[st.get("as", f"read{i}")] = r["value"]
            elif do == "select":
                r = s.act("select", sel=st.get("sel"), text=st.get("text"), value=st.get("value"))
            elif do == "scroll":
                r = s.op("scroll", notches=st.get("notches", -3))
            elif do == "shot":
                r = {"shot": s.shot()}
            else:
                r = {"ok": False, "error": f"step {do} not supported in live runs"}
            ok = r.get("ok", "error" not in r)
            print(json.dumps({"step": i, "do": do, "ok": ok, **({} if ok else {"detail": r})})[:600], flush=True)
            if not ok:
                break
    print(json.dumps({"results": results})[:4000])


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("convert"); c.add_argument("names", nargs="*"); c.add_argument("--all", action="store_true")
    s = sp.add_parser("show"); s.add_argument("name")
    r = sp.add_parser("run"); r.add_argument("name"); r.add_argument("--profile", required=True)
    r.add_argument("--seat", required=True); r.add_argument("--egress", default="house", choices=["house", "us-vpn"])
    r.add_argument("--param", action="append", default=[]); r.add_argument("--stop-before")
    r.add_argument("--param-env", action="append", default=[], metavar="NAME=ENVVAR", help="a secret param, read from the environment")
    r.add_argument("--params-json", help="params that are not strings (lists, numbers)")
    r.add_argument("--linear", action="store_true", help="run the linear step list, not the bridge")
    r.add_argument("--force", action="store_true"); r.add_argument("--url", help="open this page first")
    a = ap.parse_args()
    if a.cmd == "convert":
        if not a.all and not a.names:
            raise SystemExit("name macros or pass --all")
        convert(a.names, a.all)
    elif a.cmd == "show":
        print(json.dumps(find(a.name), indent=1))
    else:
        run(a)


if __name__ == "__main__":
    main()
