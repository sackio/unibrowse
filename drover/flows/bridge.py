"""bridge -- run a stored unibrowse macro in HUMAN MODE with its own control flow.

The macro's code runs in drover's isolated world (convert/bridge.mjs rewrote its
write primitives to awaited requests); this side serves each request with real
XTEST input through live.Live, so a branch, a loop or a computed value behaves
exactly as it does in the programmatic macro. Reads stay programmatic.

A write with no human equivalent (an API POST, a hook on the page's own fetch)
is REFUSED at run time and reported, never scripted.
"""
import json, os, re, shutil, time

HERE = os.path.dirname(os.path.abspath(__file__))
CONV = os.path.join(os.path.dirname(HERE), "convert")
SECRET_SEL = re.compile(r"password|passwd|otp|one-time|2fa|totp|cvv|cvc|card-?number|cc-number|secret|api.?key", re.I)
KEYS = {"Enter": "Return", " ": "space", "ArrowDown": "Down", "ArrowUp": "Up", "ArrowLeft": "Left",
        "ArrowRight": "Right", "Esc": "Escape", "Backspace": "BackSpace"}
POLL = """(() => { const h = window.__hb; if (!h) return {gone: 1};
  return {token: h.token, state: h.state, q: h.q, refused: h.refused, timerError: h.timerError,
          value: h.state === 'run' ? null : h.value, error: h.error}; })()"""


class Stopped(Exception):
    pass


def _serve(s, q, stop, log):
    """One request -> one human action. Returns (ok, detail)."""
    op, sel, rect = q["op"], q.get("sel"), q.get("rect")
    if stop and op in ("click", "type", "key", "select", "clear") and stop.search(q.get("label") or ""):
        raise Stopped(q.get("label"))
    if op == "nav":
        return None, s.nav(q["url"])
    mid = (rect[0] + rect[2] / 2, rect[1] + rect[3] / 2) if rect else None
    if op == "click":
        if sel:
            r = s.act("click", sel=sel)
        else:
            r = s.op("click_at", x=mid[0], y=mid[1])
            r.setdefault("ok", "error" not in r)
        # A click whose page effect is invisible to `act` (it opened a file dialog,
        # started a timer) still LANDED: the macro itself decides what it changed.
        landed = r.get("ok") or any("effect" in t for t in r.get("tries", []))
        return bool(landed), r
    if op == "type":
        secret = bool(SECRET_SEL.search(q.get("field") or ""))
        if sel:
            # A long non-secret block is pasted, the way a person would (p92).
            if len(q["value"]) > 300 and not secret:
                r = s.act("paste", sel=sel, value=q["value"])
            else:
                r = s.act("type", sel=sel, value=q["value"], clear=True, sensitive=secret)
        elif secret:
            return False, "a secret needs a field the page can confirm has focus (frame or shadow target)"
        else:
            s.op("click_at", x=mid[0], y=mid[1])
            s.op("key", key="ctrl+a")
            r = s.op("type", text=q["value"], timeout=120 + 1.2 * len(q["value"]))
        return bool(r.get("ok")), r if not secret else {"ok": r.get("ok")}
    if op == "clear":
        r = s.act("click", sel=sel) if sel else s.op("click_at", x=mid[0], y=mid[1])
        s.op("key", key="ctrl+a"); s.op("key", key="BackSpace")
        return True, r
    if op == "key":
        k = KEYS.get(q["key"], q["key"])
        if sel and not (s.sense(sel) or {}).get("target", {}).get("focused"):
            s.act("click", sel=sel)
        r = s.op("key", key=k)
        return "error" not in r, r
    if op == "select":
        r = s.act("select", sel=sel, value=q["value"], optvalue=q.get("optvalue")) if sel else {"ok": False, "error": "select outside the top document"}
        return bool(r.get("ok")), r
    if op == "wheel":
        dy, o = q["dy"], q.get("over")
        n = max(1, min(40, round(abs(dy) / 100)))
        kw = {"over": (o or {}).get("sel")} if o and o.get("sel") else {}
        r = s.op("scroll", notches=-n if dy > 0 else n, **kw)
        return "error" not in r, r
    return False, "unknown request " + op


_n = [0]


def run_page(s, js, args, read_post=False, stop=None, timeout=300, log=print):
    """Run bridged page code `js` (a function expression) with `args`."""
    rt = open(os.path.join(CONV, "bridge_rt.js")).read()
    _n[0] += 1
    token = "%d-%d" % (os.getpid(), _n[0])
    # One evaluation; a retry after a lost context must not start the macro twice.
    start = "(() => { %s;\n window.__hb.token = %s; window.__hb.run(%s, %s, {readPost: %s}); return 1; })()" % (
        rt.strip().rstrip(";"), json.dumps(token), js, json.dumps(args), "true" if read_post else "false")
    r = s.op("eval", expr=start)
    if "error" in r:
        return {"status": "error", "error": r["error"], "actions": 0}
    acts, t0, done_id = 0, time.time(), 0
    while time.time() - t0 < timeout:
        r = s.op("eval", expr=POLL)
        st = r.get("value") or {}
        if "error" in r and not st:
            time.sleep(0.3); continue
        if st.get("gone") or st.get("token") != token:
            return {"status": "navigated", "actions": acts, "url": s.read("location.href")}
        q = st.get("q")
        if q and q["id"] != done_id:
            done_id = q["id"]
            try:
                ok, detail = _serve(s, q, stop, log)
            except Stopped as e:
                return {"status": "stopped", "target": str(e), "actions": acts}
            acts += 1
            log(json.dumps({"act": q["op"], "on": q.get("sel") or q.get("rect") or q.get("url"), "ok": ok}))
            if ok is None:
                return {"status": "navigated", "actions": acts, "url": q["url"]}
            msg = "" if ok else json.dumps(detail)[:300]
            s.op("eval", expr="(() => { const h = window.__hb; if (h && h.token === %s && h.q && h.q.id === %d) h.settle(%s, %s); return 1; })()"
                 % (json.dumps(token), done_id, "true" if ok else "false", json.dumps(msg)))
            t0 = max(t0, time.time() - timeout / 2)       # a macro that keeps acting is not hung
            continue
        if st.get("state") != "run":
            out = {"status": "refused" if st.get("refused") else st["state"], "actions": acts, "value": st.get("value")}
            for k in ("error", "refused", "timerError"):
                if st.get(k):
                    out[k] = st[k]
            return out
        time.sleep(0.15)
    return {"status": "timeout", "actions": acts}


# ------------------------------------------------------------- ctx routines --
def run_routine(s, name, code, params, lookup, stop=None, timeout=900, log=print):
    """Run a routine (ctx.*) macro. Its code runs in a throwaway node container
    with no network; every ctx call comes back here as one JSON line."""
    import subprocess
    p = subprocess.Popen(["docker", "run", "-i", "--rm", "--network", "none", "--memory", "512m", "--cpus", "1",
                          "-v", f"{CONV}:/c:ro", "node:22-alpine3.24", "node", "/c/ctx_runner.mjs"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    p.stdin.write(json.dumps({"code": code, "params": params}) + "\n"); p.stdin.flush()
    end, acts, res = time.time() + timeout, 0, {"status": "error", "error": "runner ended without a result"}
    try:
        for line in p.stdout:
            if time.time() > end:
                res = {"status": "timeout"}; break
            m = json.loads(line)
            if m["op"] == "result":
                res = {"status": "refused" if "NO_HUMAN" in (m.get("error") or "") else "error" if m.get("error") else "done",
                       **{k: m[k] for k in ("value", "error") if k in m}}
                break
            try:
                v, acted = _ctx(s, m, lookup, stop, log)
                acts += acted
                out = {"ok": True, "value": v}
            except Stopped as e:
                res = {"status": "stopped", "target": str(e)}; break
            except Exception as e:
                out = {"ok": False, "error": str(e)[:400]}
            p.stdin.write(json.dumps(out) + "\n"); p.stdin.flush()
    finally:
        p.kill()
    res["actions"] = acts
    return res


def _ok(r, what):
    if isinstance(r, dict) and "error" in r:
        raise RuntimeError("%s: %s" % (what, r["error"]))
    return r


def _ctx(s, m, lookup, stop, log):
    op = m["op"]
    if op == "navigate":
        return _ok(s.nav(m["url"]), op), 1
    if op == "evaluate":
        r = run_page(s, m["js"], m.get("args") or [], stop=stop, log=log)
        if r["status"] == "stopped":
            raise Stopped(r.get("target"))
        if r["status"] in ("refused", "error", "timeout"):
            raise RuntimeError(("NO_HUMAN: " if r["status"] == "refused" else "") + (r.get("error") or r["status"]))
        return r.get("value"), r["actions"]
    if op == "expr":
        return _ok(s.op("eval", expr=m["js"]), op).get("value"), 0
    if op == "click":
        at = s.read("(e => e ? ((e.closest('a,button,[role=button],label,input') || e).innerText || e.value || '').slice(0, 200) : '')(document.elementFromPoint(%f, %f))" % (m["x"], m["y"]))
        if stop and stop.search(at or ""):
            raise Stopped(at)
        _ok(s.op("click_at", x=m["x"], y=m["y"]), op)
        return True, 1
    if op == "type":
        f = s.read("(e => e ? [e.type, e.name, e.id, e.autocomplete].join(' ') : '')(document.activeElement)") or ""
        editable = s.read("(e => !!e && document.hasFocus() && (e.isContentEditable || /^(INPUT|TEXTAREA)$/.test(e.tagName)))(document.activeElement)")
        # ⛔ never type blind: the omnibox swallows it (memo 1166f986)
        if not editable:
            raise RuntimeError("type refused: no field holds focus")
        _ok(s.op("type", text=m["text"], sensitive=bool(SECRET_SEL.search(f)), timeout=120 + 1.2 * len(m["text"])), op)
        if m.get("enter"):
            s.op("key", key="Return")
        return True, 1
    if op == "key":
        _ok(s.op("key", key=KEYS.get(m["key"], m["key"])), op); return True, 1
    if op == "scroll":
        n = max(1, min(40, round(abs(m["y"]) / 100)))
        _ok(s.op("scroll", notches=-n if m["y"] > 0 else n), op); return True, 1
    if op == "url":
        return s.read("location.href"), 0
    if op == "text":
        return s.read("((document.querySelector(%s) || document.body).innerText || '')" % json.dumps(m.get("sel") or "body")), 0
    if op == "shot":
        return {"path": s.shot()}, 0
    if op == "file":
        out = []
        for src in m["paths"]:
            if not os.path.isfile(src):
                raise RuntimeError("no such file on this host: " + src)
            dst = os.path.join(s.path + "-shots", os.path.basename(src))
            shutil.copyfile(src, dst); out.append("/out/" + os.path.basename(src))
        _ok(s.op("upload", sel=m["sel"], paths=out), op); return True, 1
    if op == "macro":
        h = lookup(m["id"])
        r = run_twin(s, h, m.get("params") or {}, lookup, stop, log)
        if r["status"] not in ("done", "navigated"):
            raise RuntimeError("macro %s: %s %s" % (m["id"], r["status"], r.get("error") or r.get("refused") or ""))
        return {"result": r.get("value")}, r["actions"]
    raise RuntimeError("NO_HUMAN: ctx.%s" % op)


def run_twin(s, h, params, lookup, stop=None, log=print):
    br = h["bridge"]
    if br["kind"] == "routine":
        return run_routine(s, h["macro"]["name"], br["code"], params, lookup, stop, timeout=br.get("timeout", 900), log=log)
    return run_page(s, br["js"], [params], read_post=bool(br.get("readPost")), stop=stop, log=log)
