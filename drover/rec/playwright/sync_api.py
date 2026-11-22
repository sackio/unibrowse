"""The slice of Playwright's sync API that the recording episodes use, on top of Drover.

Branded Chrome started by drover's own Browser (CDP over a pipe, no Runtime.enable, no webdriver flag). The mouse is
XTEST (real X input) whenever the page fills the screen; popups and typing use CDP input. Put this directory's parent
on PYTHONPATH and `from playwright.sync_api import sync_playwright` is drover: the episode scripts do not change.

Differences from Playwright: one browser context only (browser.new_context() returns the kept one);
page.on('console') never fires (it would need Runtime.enable); no routing, tracing, downloads API or file choosers.
"""
import base64, collections, ctypes, ctypes.util, json, os, re, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("DROVER_DISPLAY", os.environ.get("DISPLAY", ":99"))
for _p in ("/opt/drover/worker", os.path.join(HERE, "..", "..", "worker")):
    if os.path.exists(os.path.join(_p, "drover_worker.py")):
        sys.path.insert(0, os.path.abspath(_p)); break
import drover_worker as dw

ENGINE = open(os.path.join(HERE, "_engine.js")).read().split("\n", 1)[1].strip()
W, H = (int(v) for v in dw.SCREEN.split("x"))


class Error(Exception): pass
class TimeoutError(Error): pass


# ------------------------------------------------------------------ X input --
class XTest:
    def __init__(self):
        self.x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        self.t = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.d = ctypes.c_void_p(self.x.XOpenDisplay(dw.DISPLAY.encode()))
        if not self.d.value: raise Error("no X display " + dw.DISPLAY)
        self.pos = None

    def move(self, x, y):
        x, y = min(max(int(round(x)), 0), W - 1), min(max(int(round(y)), 0), H - 1)
        if (x, y) == self.pos: return
        self.t.XTestFakeMotionEvent(self.d, -1, x, y, ctypes.c_ulong(0)); self.x.XSync(self.d, 0); self.pos = (x, y)

    def button(self, n, down):
        self.t.XTestFakeButtonEvent(self.d, n, 1 if down else 0, ctypes.c_ulong(0)); self.x.XSync(self.d, 0)


# ------------------------------------------------------------------ browser --
class _Chrome(dw.Browser):
    ctx = None

    def _on_cdp_event(self, msg):
        if self.ctx: self.ctx._event(msg)


def _arg(a): return json.dumps(a, ensure_ascii=False)


def _m(v, exact=False):
    """A text matcher: str or compiled regex -> engine form."""
    if isinstance(v, re.Pattern):
        fl = "".join(c for f, c in ((re.I, "i"), (re.M, "m"), (re.S, "s")) if v.flags & f)
        return {"re": {"src": v.pattern, "flags": fl}}
    return {"v": v, "exact": bool(exact)}


class _Query:
    """Locator factories shared by Page, Frame and Locator."""
    def _mk(self, step): raise NotImplementedError
    def locator(self, sel, has_text=None, has=None, has_not_text=None, has_not=None):
        l = self._mk({"k": "loc", "c": sel._ch}) if isinstance(sel, Locator) else self._mk({"k": "sel", "v": sel})
        if any(x is not None for x in (has_text, has, has_not_text, has_not)):
            l = l.filter(has_text=has_text, has=has, has_not_text=has_not_text, has_not=has_not)
        return l
    def get_by_text(self, t, exact=False): return self._mk({"k": "text", **_m(t, exact)})
    def get_by_role(self, role, name=None, exact=False, **kw):
        st = {"k": "role", "role": role}
        if name is not None:
            m = _m(name, exact); st["exact"] = m.get("exact", False)
            st.update({"re": m["re"]} if "re" in m else {"name": m["v"]})
        return self._mk(st)
    def get_by_label(self, t, exact=False): return self._mk({"k": "label", **_m(t, exact)})
    def get_by_placeholder(self, t, exact=False): return self._mk({"k": "attr", "attr": "placeholder", **_m(t, exact)})
    def get_by_title(self, t, exact=False): return self._mk({"k": "attr", "attr": "title", **_m(t, exact)})
    def get_by_alt_text(self, t, exact=False): return self._mk({"k": "attr", "attr": "alt", **_m(t, exact)})
    def get_by_test_id(self, t): return self._mk({"k": "attr", "attr": "data-testid", **_m(t, True)})
    def frame_locator(self, sel): return FrameLocator(self, sel)


class Locator(_Query):
    def __init__(self, frame, chain): self._f, self._ch = frame, chain
    def _mk(self, step):
        if step["k"] == "loc": return Locator(self._f, self._ch + step["c"])
        return Locator(self._f, self._ch + [step])
    def __repr__(self): return "<Locator %s>" % json.dumps(self._ch)[:300]
    @property
    def page(self): return self._frame().page
    @property
    def first(self): return self.nth(0)
    @property
    def last(self): return self.nth(-1)
    def nth(self, i): return Locator(self._f, self._ch + [{"k": "nth", "i": i}])
    def filter(self, has_text=None, has=None, has_not_text=None, has_not=None, visible=None):
        s = {"k": "filter"}
        if has_text is not None: s["hasText"] = _m(has_text)
        if has_not_text is not None: s["hasNotText"] = _m(has_not_text)
        if has is not None: s["has"] = has._ch
        if has_not is not None: s["hasNot"] = has_not._ch
        if visible is not None: s["visible"] = visible
        return Locator(self._f, self._ch + [s])
    def or_(self, o): return Locator(self._f, self._ch + [{"k": "or", "o": o._ch}])

    def _frame(self): return self._f() if callable(self._f) else self._f
    def _q(self, body, *a):
        """Run `body` (a JS function (els, E, ...args)) over the matches, in the isolated world."""
        return self._frame()._iso("(()=>{const E=%s(%s);return (%s)(E.els,E,...%s)})()" % (ENGINE, _arg(self._ch), body, _arg(list(a))))
    def _one(self, body, *a, timeout=None, what="", strict=True):
        """Retry until exactly one element is attached and `body(el,E,...)` returns a non-null value."""
        dl = time.time() + self._to(timeout); last = None
        while True:
            try:
                n, v = self._q("async(els,E,...a)=>{if(!els.length||(els.length>1&&%s))return [els.length,null];return [els.length,await (%s)(els[0],E,...a)]}"
                               % ("true" if strict else "false", body), *a)
                if n > 1 and strict: raise Error("strict mode violation: %r resolved to %d elements" % (self, n))
                if v is not None: return v
                last = "%d match(es)" % n
            except _Gone as e: last = str(e)
            if time.time() >= dl: raise TimeoutError("Timeout %dms exceeded%s: %r (%s)" % (self._to(timeout) * 1000, " " + what if what else "", self, last))
            time.sleep(0.08)
    def _to(self, t): return (self._frame().page._dt if t is None else t) / 1000 or 86400

    # reads
    def count(self): return self._q("els=>els.length")
    def all(self): return [self.nth(i) for i in range(self.count())]
    def all_inner_texts(self): return self._q("els=>els.map(e=>e.innerText)")
    def all_text_contents(self): return self._q("els=>els.map(e=>e.textContent)")
    def _state(self, js):
        n, v = self._q("(els,E)=>[els.length,els.length?(%s)(els[0],E):false]" % js)
        if n > 1: raise Error("strict mode violation: %r resolved to %d elements" % (self, n))
        return v
    def is_visible(self, timeout=None): return bool(self._state("(e,E)=>E.visible(e)"))
    def is_hidden(self, timeout=None): return not self.is_visible()
    def is_enabled(self, timeout=None): return self._one("e=>!(e.disabled||e.closest('[aria-disabled=true]')||e.matches(':disabled'))", timeout=timeout)
    def is_disabled(self, timeout=None): return not self.is_enabled(timeout)
    def is_checked(self, timeout=None): return self._one("e=>'checked' in e?e.checked:e.getAttribute('aria-checked')==='true'", timeout=timeout)
    def inner_text(self, timeout=None): return self._one("e=>e.innerText??''", timeout=timeout)
    def text_content(self, timeout=None): return self._one("e=>e.textContent??''", timeout=timeout)
    def inner_html(self, timeout=None): return self._one("e=>e.innerHTML", timeout=timeout)
    def input_value(self, timeout=None): return self._one("e=>e.value??''", timeout=timeout)
    def get_attribute(self, n, timeout=None): return self._one("(e,E,n)=>[e.getAttribute(n)]", n, timeout=timeout)[0]
    def bounding_box(self, timeout=None):
        b = self._one("(e,E)=>{const b=e.getBoundingClientRect();return [E.visible(e)||b.width>0&&b.height>0,b.x,b.y,b.width,b.height]}", timeout=timeout)
        if not b[0]: return None
        ox, oy = self._frame()._offset()
        return {"x": b[1] + ox, "y": b[2] + oy, "width": b[3], "height": b[4]}
    def wait_for(self, state="visible", timeout=None):
        dl = time.time() + self._to(timeout)
        while True:
            try:
                n, v = self._q("(els,E)=>[els.length,els.length?E.visible(els[0]):false]")
                if n > 1 and state in ("visible", "attached"): raise Error("strict mode violation: %r resolved to %d elements" % (self, n))
                if {"visible": v, "hidden": not v, "attached": n > 0, "detached": n == 0}[state]: return
            except _Gone: pass
            if time.time() >= dl: raise TimeoutError("Timeout waiting for %r to be %s" % (self, state))
            time.sleep(0.1)
    def evaluate(self, js, arg=None, timeout=None):
        self._one("e=>1", timeout=timeout)
        return self._frame()._on_el(self._ch, js, arg)
    def evaluate_all(self, js, arg=None):
        return self._frame()._on_el(self._ch, js, arg, all_=True)

    # actions
    def scroll_into_view_if_needed(self, timeout=None):
        self._one("e=>{e.scrollIntoViewIfNeeded?e.scrollIntoViewIfNeeded(true):e.scrollIntoView({block:'center'});return 1}", timeout=timeout)
    def _point(self, timeout, force=False, position=None):
        """Wait until visible, enabled, still and not covered; scroll into view; return page coordinates."""
        self._frame().page._settle_front()
        p = self._one("""async(e,E,force,pos)=>{
          if(!E.visible(e))return null; if(!force&&(e.matches(':disabled')||e.closest('[aria-disabled=true]')))return null;
          const r0=e.getBoundingClientRect(); await new Promise(r=>setTimeout(r,40)); let r=e.getBoundingClientRect();
          if(!force&&(Math.abs(r.x-r0.x)>.5||Math.abs(r.y-r0.y)>.5))return null;
          const out=()=>{const x=r.x+(pos?pos.x:r.width/2),y=r.y+(pos?pos.y:r.height/2);return x<0||y<0||x>=innerWidth||y>=innerHeight};
          if(out()){e.scrollIntoViewIfNeeded?e.scrollIntoViewIfNeeded(true):e.scrollIntoView({block:'center'});await new Promise(f=>setTimeout(f,60));r=e.getBoundingClientRect()}
          if(!force&&out())return null;
          const rs=[...e.getClientRects()].filter(b=>b.width&&b.height); const q=(!pos&&rs.length)?rs[0]:r;
          const x=pos?r.x+pos.x:q.x+q.width/2,y=pos?r.y+pos.y:q.y+q.height/2;
          if(!force){let h=document.elementFromPoint(x,y);while(h&&h.shadowRoot){const k=h.shadowRoot.elementFromPoint(x,y);if(!k||k===h)break;h=k}
            let n=h,ok=false;while(n){if(n===e){ok=true;break}n=n.parentElement||(n.getRootNode&&n.getRootNode().host)}
            if(!ok&&h&&e.contains(h))ok=true; if(!ok&&h&&h.closest&&h.closest('label')&&h.closest('label').control===e)ok=true; if(!ok)return null}
          return [x,y]}""", force, position, timeout=timeout, what="(not clickable)")
        ox, oy = self._frame()._offset()
        return p[0] + ox, p[1] + oy
    def click(self, timeout=None, force=False, position=None, button="left", click_count=1, delay=0, modifiers=None, **kw):
        x, y = self._point(timeout, force, position); pg = self._frame().page
        for k in modifiers or []: pg.keyboard.down(k)
        pg.mouse.click(x, y, button=button, click_count=click_count, delay=delay)
        for k in modifiers or []: pg.keyboard.up(k)
    def dblclick(self, timeout=None, **kw): self.click(timeout=timeout, click_count=2)
    def hover(self, timeout=None, force=False, **kw):
        x, y = self._point(timeout, force); self._frame().page.mouse.move(x, y)
    def tap(self, **kw): self.click(**kw)
    def drag_to(self, target, timeout=None, **kw):
        m = self._frame().page.mouse; x, y = self._point(timeout); m.move(x, y); m.down()
        x, y = target._point(timeout, True); m.move(x, y, steps=12); m.up()
    def focus(self, timeout=None): self._one("e=>{e.focus();return 1}", timeout=timeout)
    def blur(self, timeout=None): self._one("e=>{e.blur();return 1}", timeout=timeout)
    def check(self, timeout=None, force=False, **kw):
        if not self.is_checked(timeout): self.click(timeout=timeout, force=force)
    def uncheck(self, timeout=None, force=False, **kw):
        if self.is_checked(timeout): self.click(timeout=timeout, force=force)
    def set_checked(self, v, **kw): (self.check if v else self.uncheck)(**kw)
    def fill(self, value, timeout=None, **kw):
        kind = self._one("""(e,E,v)=>{if(!E.visible(e)||e.disabled||e.readOnly)return null;
          if(e.tagName==='LABEL'&&e.control)e=e.control; e.focus();
          if(e.tagName==='INPUT'&&/^(date|time|datetime-local|month|week|color|range)$/.test(e.type)){const d=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');d.set.call(e,v);e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));return 'set'}
          if('select' in e&&/^(INPUT|TEXTAREA)$/.test(e.tagName)){e.select();return 'ins'}
          if(e.isContentEditable){const s=getSelection(),r=document.createRange();r.selectNodeContents(e);s.removeAllRanges();s.addRange(r);return 'ins'}
          return 'bad'}""", value, timeout=timeout, what="(not editable)")
        if kind == "bad": raise Error("Element is not an <input>, <textarea> or [contenteditable]: %r" % self)
        if kind == "ins":
            k = self._frame().page.keyboard
            k.insert_text(value) if value else k.press("Delete")
    def clear(self, timeout=None, **kw): self.fill("", timeout)
    def press(self, key, timeout=None, delay=0, **kw): self.focus(timeout); self._frame().page.keyboard.press(key, delay=delay)
    def type(self, text, delay=0, timeout=None, **kw): self.focus(timeout); self._frame().page.keyboard.type(text, delay=delay)
    press_sequentially = type
    def select_option(self, value=None, index=None, label=None, timeout=None, **kw):
        as_l = lambda v: None if v is None else (list(v) if isinstance(v, (list, tuple)) else [v])
        return self._one("""(e,E,vals,idx,labs)=>{if(e.tagName!=='SELECT')return null;const hit=[...e.options].filter((o,i)=>(vals&&(vals.includes(o.value)||vals.includes(E.norm(o.label))))||(idx&&idx.includes(i))||(labs&&labs.includes(E.norm(o.label))));
          if(!hit.length)return null;if(!e.multiple)e.value=hit[0].value,hit[0].selected=true;else[...e.options].forEach(o=>o.selected=hit.includes(o));
          e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));return hit.map(o=>o.value)}""",
                         as_l(value), as_l(index), as_l(label), timeout=timeout, what="(no such option)")
    def set_input_files(self, files, timeout=None, **kw):
        files = [files] if isinstance(files, (str, os.PathLike)) else list(files)
        self._one("e=>1", timeout=timeout); f = self._frame(); oid = f._handle(self._ch)
        f._send("DOM.setFileInputFiles", {"files": [os.path.abspath(str(x)) for x in files], "objectId": oid})
    def dispatch_event(self, type_, init=None, timeout=None):
        self._one("(e,E,t,i)=>{e.dispatchEvent(new Event(t,Object.assign({bubbles:true,cancelable:true},i||{})));return 1}", type_, init, timeout=timeout)
    def screenshot(self, path=None, timeout=None, **kw):
        self.scroll_into_view_if_needed(timeout); b = self.bounding_box(timeout)
        return self._frame().page.screenshot(path=path, clip=b)


class FrameLocator(_Query):
    def __init__(self, parent, sel): self._p, self._sel = parent, sel
    def _resolve(self):
        loc = self._p.locator(self._sel) if not isinstance(self._p, FrameLocator) else self._p.locator(self._sel)
        dl = time.time() + loc._to(None)
        while True:
            try:
                f = loc._frame(); oid = f._handle(loc.first._ch)
                if oid:
                    fid = f._send("DOM.describeNode", {"objectId": oid})["node"].get("frameId")
                    if fid: return f.page._frame_by_id(fid)
            except (_Gone, RuntimeError): pass
            if time.time() >= dl: raise TimeoutError("no frame at " + str(self._sel))
            time.sleep(0.1)
    def _mk(self, step): return Locator(self._resolve, step["c"] if step["k"] == "loc" else [step])
    @property
    def first(self): return self


class _Gone(Error): pass        # the document went away mid-call: retry


class Frame(_Query):
    def __init__(self, page, fid): self.page, self._id = page, fid
    def _mk(self, step): return Locator(self, step["c"] if step["k"] == "loc" else [step])
    def __eq__(self, o): return isinstance(o, Frame) and o._id == self._id
    def __hash__(self): return hash(self._id)
    @property
    def _sid(self): return self.page._frame_session(self._id)
    def _send(self, m, p=None, timeout=30): return self.page.ctx._call(m, p, self._sid, timeout)
    def _info(self):
        for f in self.page._tree():
            if f["id"] == self._id: return f
        return {}
    @property
    def url(self): i = self._info(); return i.get("url", "") + i.get("urlFragment", "")
    @property
    def name(self): return self._info().get("name", "")
    @property
    def is_main(self): return self._id == self.page._tid
    @property
    def parent_frame(self):
        i = self._info().get("parent"); return Frame(self.page, i) if i else None
    @property
    def child_frames(self): return [Frame(self.page, f["id"]) for f in self.page._tree() if f.get("parent") == self._id]

    def _world(self):
        c = self.page._worlds.get(self._id)
        if c is None:
            c = self._send("Page.createIsolatedWorld", {"frameId": self._id, "worldName": "", "grantUniveralAccess": False})["executionContextId"]
            self.page._worlds[self._id] = c
        return c
    def _iso(self, expr, timeout=40, by_value=True):
        for k in range(2):
            try:
                r = self._send("Runtime.evaluate", {"expression": expr, "contextId": self._world(), "returnByValue": by_value, "awaitPromise": True}, timeout)
                return _result(r, by_value)
            except RuntimeError as e:
                self.page._worlds.pop(self._id, None)
                s = str(e)
                if "went away" in s or self.page._closed: raise Error("Target page has been closed")
                if k or not re.search(r"context|Cannot find|frame|session|navigat|destroyed", s, re.I): raise _Gone(s[:200])
        raise _Gone("frame reloaded")
    def _handle(self, chain):
        r = self._iso("(()=>{const E=%s(%s);return E.els[0]})()" % (ENGINE, _arg(chain)), by_value=False)
        return r
    def _main_arr(self, chain):
        """The matches as handles in the page's own (main) world."""
        n = self._iso("(()=>{const E=%s(%s);return E.els.length})()" % (ENGINE, _arg(chain)))
        out = []
        for i in range(n):
            oid = self._handle(chain + [{"k": "nth", "i": i}])
            b = self._send("DOM.describeNode", {"objectId": oid})["node"]["backendNodeId"]
            out.append(self._send("DOM.resolveNode", {"backendNodeId": b})["object"]["objectId"])
        return out
    def _on_el(self, chain, js, arg, all_=False):
        hs = self._main_arr(chain if all_ else chain + [{"k": "nth", "i": 0}])
        fn = "function(%s...a){const f=(%s);return %s}" % ("arg,", js, "typeof f==='function'?f(a,arg):f" if all_ else "typeof f==='function'?f(this,arg):f")
        p = {"functionDeclaration": fn, "objectId": hs[0] if hs else None, "returnByValue": True, "awaitPromise": True, "userGesture": True,
             "arguments": [{"value": arg}] + ([{"objectId": h} for h in hs] if all_ else [])}
        if not hs: return self.evaluate("a=>{const f=(%s);return f([],a)}" % js, arg)
        return _result(self._send("Runtime.callFunctionOn", p), True)

    def _main_ctx_call(self, fn, args):
        """Call fn in this frame's main world. The main frame of a session is Runtime.evaluate's default context."""
        own = self.page.ctx._sess.get(self._sid, {}).get("root")
        if own == self._id or self.is_main:
            return self._send("Runtime.evaluate", {"expression": "(%s)(%s)" % (fn, ",".join(_arg(a) for a in args)), "returnByValue": True,
                                                   "awaitPromise": True, "userGesture": True, "allowUnsafeEvalBlockedByCSP": True}, 120)
        doc = self._iso("document", by_value=False)                       # same-process child frame: reach its main world through its document
        b = self._send("DOM.describeNode", {"objectId": doc})["node"]["backendNodeId"]
        oid = self._send("DOM.resolveNode", {"backendNodeId": b})["object"]["objectId"]
        return self._send("Runtime.callFunctionOn", {"functionDeclaration": fn, "objectId": oid, "returnByValue": True, "awaitPromise": True,
                                                     "userGesture": True, "arguments": [{"value": a} for a in args]}, 120)
    def evaluate(self, js, arg=None):
        for k in range(3):
            try:
                s = js.strip().rstrip(";")
                r = self._main_ctx_call("async arg=>{const f=(%s\n);return typeof f==='function'?f(arg):f}" % s, [arg])
                if "SyntaxError" in json.dumps(r.get("exceptionDetails", {}))[:2000]:
                    r = self._send("Runtime.evaluate", {"expression": js, "returnByValue": True, "awaitPromise": True, "userGesture": True}, 120)
                return _result(r, True)
            except RuntimeError as e:
                if k == 2 or not re.search(r"context|navigat|destroyed|Promise was collected", str(e), re.I): raise Error(str(e)[:300])
                time.sleep(0.3)
    def content(self): return self._iso("document.documentElement.outerHTML")
    def title(self): return self._iso("document.title")
    def wait_for_load_state(self, state="load", timeout=None): self.page._wait_state(state, timeout, self)
    def wait_for_selector(self, sel, state="visible", timeout=None):
        l = self.locator(sel).first; l.wait_for(state, timeout); return l
    def wait_for_function(self, js, arg=None, timeout=None, **kw):
        dl = time.time() + (self.page._dt if timeout is None else timeout) / 1000
        while not self.evaluate(js, arg):
            if time.time() > dl: raise TimeoutError("wait_for_function")
            time.sleep(0.1)
    def _offset(self):
        """This frame's top-left in the page's viewport."""
        if self.is_main: return 0, 0
        par = self.parent_frame
        if par is None: return 0, 0
        n = par._send("DOM.getFrameOwner", {"frameId": self._id})
        q = par._send("DOM.getContentQuads", {"backendNodeId": n["backendNodeId"]})["quads"]
        bm = par._send("DOM.getBoxModel", {"backendNodeId": n["backendNodeId"]})["model"]["content"]
        ox, oy = par._offset()
        # a session's box model is relative to its own local root's viewport; a same-process parent frame is already included
        if par._sid == self.page._sid: return bm[0], bm[1]
        root = Frame(self.page, self.page.ctx._sess[par._sid]["root"])
        rx, ry = root._offset(); return bm[0] + rx, bm[1] + ry

    # page-level selector shortcuts
    def click(self, s, **k): self.locator(s).first.click(**k)
    def dblclick(self, s, **k): self.locator(s).first.dblclick(**k)
    def fill(self, s, v, **k): self.locator(s).first.fill(v, **k)
    def type(self, s, t, **k): self.locator(s).first.type(t, **k)
    def press(self, s, key, **k): self.locator(s).first.press(key, **k)
    def hover(self, s, **k): self.locator(s).first.hover(**k)
    def focus(self, s, **k): self.locator(s).first.focus(**k)
    def check(self, s, **k): self.locator(s).first.check(**k)
    def select_option(self, s, *a, **k): return self.locator(s).first.select_option(*a, **k)
    def set_input_files(self, s, f, **k): self.locator(s).first.set_input_files(f, **k)
    def inner_text(self, s, **k): return self.locator(s).first.inner_text(**k)
    def text_content(self, s, **k): return self.locator(s).first.text_content(**k)
    def input_value(self, s, **k): return self.locator(s).first.input_value(**k)
    def get_attribute(self, s, n, **k): return self.locator(s).first.get_attribute(n, **k)
    def is_visible(self, s, **k): return self.locator(s).first.is_visible()
    def add_style_tag(self, content=None, url=None, path=None):
        if path: content = open(path).read()
        self.evaluate("([c,u])=>{const e=document.createElement(u?'link':'style');if(u){e.rel='stylesheet';e.href=u}else e.appendChild(document.createTextNode(c));(document.head||document.documentElement).appendChild(e)}", [content, url])
    def add_script_tag(self, content=None, url=None, path=None):
        if path: content = open(path).read()
        self.evaluate("([c,u])=>new Promise(r=>{const e=document.createElement('script');if(u){e.src=u;e.onload=r;e.onerror=r}else e.text=c;document.head.appendChild(e);if(!u)r()})", [content, url])


def _result(r, by_value):
    if "exceptionDetails" in r:
        d = r["exceptionDetails"]; ex = d.get("exception", {})
        raise Error(ex.get("description") or str(ex.get("value")) or d.get("text", "evaluate failed"))
    o = r.get("result", {})
    return o.get("value") if by_value else o.get("objectId")


# ------------------------------------------------------------------- input ---
_KEYS = {"Enter": ("Enter", 13, "\r"), "Tab": ("Tab", 9, ""), "Escape": ("Escape", 27, ""), "Backspace": ("Backspace", 8, ""), "Delete": ("Delete", 46, ""),
         "ArrowLeft": ("ArrowLeft", 37, ""), "ArrowUp": ("ArrowUp", 38, ""), "ArrowRight": ("ArrowRight", 39, ""), "ArrowDown": ("ArrowDown", 40, ""),
         "Home": ("Home", 36, ""), "End": ("End", 35, ""), "PageUp": ("PageUp", 33, ""), "PageDown": ("PageDown", 34, ""), "Insert": ("Insert", 45, ""),
         "Space": ("Space", 32, " "), " ": ("Space", 32, " "), "Control": ("ControlLeft", 17, ""), "Shift": ("ShiftLeft", 16, ""),
         "Alt": ("AltLeft", 18, ""), "Meta": ("MetaLeft", 91, ""), "\n": ("Enter", 13, "\r"), "\r": ("Enter", 13, "\r"),
         **{"F%d" % i: ("F%d" % i, 111 + i, "") for i in range(1, 13)}}
_MOD = {"Alt": 1, "Control": 2, "Meta": 4, "Shift": 8}
_PUNCT = {";": ("Semicolon", 186), "=": ("Equal", 187), ",": ("Comma", 188), "-": ("Minus", 189), ".": ("Period", 190), "/": ("Slash", 191),
          "`": ("Backquote", 192), "[": ("BracketLeft", 219), "\\": ("Backslash", 220), "]": ("BracketRight", 221), "'": ("Quote", 222)}
_SHIFT = dict(zip('~!@#$%^&*()_+{}|:"<>?', "`1234567890-=[]\\;',./"))


def _keydef(k):
    """key name -> (key, code, vk, text, shifted)"""
    if k in _KEYS:
        c, vk, t = _KEYS[k]; key = {"Space": " ", " ": " ", "\n": "Enter", "\r": "Enter"}.get(k, k)
        return key, c, vk, t, False
    if len(k) != 1: raise Error('Unknown key: "%s"' % k)
    b = _SHIFT.get(k, k); sh = k in _SHIFT or (k.isascii() and k.isupper())
    if b.isascii() and b.isalpha(): return k, "Key" + b.upper(), ord(b.upper()), k, sh
    if b.isascii() and b.isdigit(): return k, "Digit" + b, ord(b), k, sh
    if b in _PUNCT: return k, _PUNCT[b][0], _PUNCT[b][1], k, sh
    return None


class Keyboard:
    def __init__(self, page): self._p, self._mods = page, 0
    def _ev(self, t, kd):
        key, code, vk, text, _ = kd
        p = {"type": t, "modifiers": self._mods, "key": key, "code": code, "windowsVirtualKeyCode": vk,
             "location": 1 if code.endswith("Left") and key in _MOD else 0}
        if t == "keyDown":
            if self._mods & 7 or not text: p["type"] = "rawKeyDown"
            else: p["text"] = p["unmodifiedText"] = text
        self._p._send("Input.dispatchKeyEvent", p)
    def down(self, key):
        kd = _keydef(key)
        if kd is None: raise Error('Unknown key: "%s"' % key)
        if key in _MOD: self._mods |= _MOD[key]
        if self._mods & 8 and len(key) == 1 and key.isalpha(): kd = (key.upper(), kd[1], kd[2], key.upper(), True)
        self._ev("keyDown", kd)
    def up(self, key):
        if key in _MOD: self._mods &= ~_MOD[key]
        self._ev("keyUp", _keydef(key))
    def press(self, key, delay=0):
        self._p._settle_front()
        ks, cur = [], ""
        for ch in key:
            if ch == "+" and cur: ks.append(cur); cur = ""
            else: cur += ch
        ks.append(cur)
        ks = ["Control" if k == "ControlOrMeta" else k for k in ks]
        for k in ks: self.down(k)
        if delay: time.sleep(delay / 1000)
        for k in reversed(ks): self.up(k)
    def type(self, text, delay=0):
        self._p._settle_front()
        for ch in text:
            kd = _keydef(ch)
            if kd: self._ev("keyDown", kd); self._ev("keyUp", kd)
            else: self.insert_text(ch)
            if delay: time.sleep(delay / 1000)
    def insert_text(self, text): self._p._send("Input.insertText", {"text": text})


_BTN = {"left": (1, 1), "middle": (2, 4), "right": (3, 2)}


class Mouse:
    """XTEST while the page fills the screen, CDP input in a popup window."""
    def __init__(self, page): self._p, self.x, self.y, self._held, self._cc = page, 0, 0, 0, 1; self._last = (0, 0, 0)
    def _x(self):
        # the choice is fixed while a button is held: a press and its release must not come from different devices
        if self._held: return self._via
        self._via = self._p._geom(); return self._via
    def _cdp(self, t, **k):
        self._p._send("Input.dispatchMouseEvent", {"type": t, "x": self.x, "y": self.y, "buttons": self._held, "modifiers": self._p.keyboard._mods, **k})
    def move(self, x, y, steps=1):
        x0, y0 = self.x, self.y; g = self._x()
        for i in range(1, steps + 1):
            self.x, self.y = x0 + (x - x0) * i / steps, y0 + (y - y0) * i / steps
            if g: self._p.ctx._xt.move(self.x * g, self.y * g)
            else: self._cdp("mouseMoved", button="none")
            if steps > 1: time.sleep(0.008)
    def down(self, button="left", click_count=1):
        g = self._x(); self._cc = click_count
        t, lx, ly = self._last           # real input has no click_count: a second press here within 500 ms IS a double-click
        if g and click_count == 1 and abs(self.x - lx) < 6 and abs(self.y - ly) < 6: time.sleep(max(0, 0.55 - (time.time() - t)))
        self._last = (time.time(), self.x, self.y); self._held |= _BTN[button][1]
        if g: self._p.ctx._xt.button(_BTN[button][0], True)
        else: self._cdp("mousePressed", button=button, clickCount=click_count)
    def up(self, button="left", click_count=None):
        g = self._via if self._held else self._x(); self._held &= ~_BTN[button][1]
        if g: self._p.ctx._xt.button(_BTN[button][0], False); time.sleep(0.08)   # X delivers later; Playwright returns after the page has it
        else: self._cdp("mouseReleased", button=button, clickCount=click_count or self._cc)
    def click(self, x, y, button="left", click_count=1, delay=0):
        self._p._settle_front(); self.move(x, y); time.sleep(0.03)
        for i in range(1, click_count + 1):
            self.down(button, i); time.sleep(max(delay, 25) / 1000); self.up(button, i)
            if i < click_count: time.sleep(0.05)
    def dblclick(self, x, y, button="left", delay=0): self.click(x, y, button, 2, delay)
    def wheel(self, dx, dy): self._cdp("mouseWheel", deltaX=dx, deltaY=dy)


class Touchscreen:
    def __init__(self, page): self._p = page
    def tap(self, x, y): self._p.mouse.click(x, y)


class Page(Frame):
    def __init__(self, ctx, tid, sid):
        self.ctx, self._tid, self._psid, self._dt, self._worlds, self._closed = ctx, tid, sid, 30000, {}, False
        Frame.__init__(self, self, tid)
        self.keyboard, self.mouse, self.touchscreen = Keyboard(self), Mouse(self), Touchscreen(self)
        self._born = time.time()
    @property
    def _sid(self): return self._psid
    @property
    def context(self): return self.ctx
    @property
    def main_frame(self): return self
    def _send(self, m, p=None, timeout=30):
        if self._closed: raise Error("Target page has been closed")
        return self.ctx._call(m, p, self._psid, timeout)
    def is_closed(self): return self._closed
    def set_default_timeout(self, ms): self._dt = ms
    def set_default_navigation_timeout(self, ms): pass
    def on(self, ev, fn): self.ctx._handlers.append((self._tid, ev, fn))
    def once(self, ev, fn): self.on(ev, fn)
    def remove_listener(self, ev, fn): pass

    # frames
    def _tree(self):
        out = []
        def walk(t, parent):
            f = dict(t["frame"]); f["parent"] = f.get("parentId") or parent; out.append(f)
            for c in t.get("childFrames", []): walk(c, f["id"])
        walk(self.ctx._call("Page.getFrameTree", None, self._psid)["frameTree"], None)
        for sid, s in list(self.ctx._sess.items()):              # out-of-process iframes: one session each
            if s.get("page") == self._tid and s["type"] == "iframe":
                try:
                    n = len(out); walk(self.ctx._call("Page.getFrameTree", None, sid, 5)["frameTree"], None)
                    if not out[n]["parent"]: out[n]["parent"] = s.get("parent_root")
                except (RuntimeError, OSError): pass
                except Exception as e:
                    if "gave no answer" not in str(e): raise
        seen, res = set(), []
        for f in reversed(out):                                  # an OOPIF also shows as an empty child of its parent: keep the live one
            if f["id"] not in seen: seen.add(f["id"]); res.append(f)
        res.reverse(); par = {f["id"]: f["parent"] for f in out if f["parent"]}
        for f in res: f["parent"] = f["parent"] or par.get(f["id"])
        return res
    @property
    def frames(self): return [self if f["id"] == self._tid else Frame(self, f["id"]) for f in self._tree()]
    def frame(self, name=None, url=None):
        for f in self.frames:
            if (name and f.name == name) or (url and (url.search(f.url) if hasattr(url, "search") else url in f.url)): return f
    def _frame_by_id(self, fid): return self if fid == self._tid else Frame(self, fid)
    def _frame_session(self, fid):
        if fid == self._tid: return self._psid
        for sid, s in list(self.ctx._sess.items()):
            if s.get("root") == fid and s["type"] == "iframe": return sid
        for sid, s in list(self.ctx._sess.items()):
            if s.get("page") == self._tid and s["type"] == "iframe":
                try:
                    t = json.dumps(self.ctx._call("Page.getFrameTree", None, sid, 5))
                    if '"%s"' % fid in t: return sid
                except Exception: pass
        return self._psid

    # state
    @property
    def url(self):
        if self._closed: return self._url_last
        f = self.ctx._call("Page.getFrameTree", None, self._psid)["frameTree"]["frame"]
        self._url_last = f.get("url", "") + f.get("urlFragment", ""); return self._url_last
    _url_last = ""
    @property
    def viewport_size(self): w, h = self._iso("[innerWidth,innerHeight]"); return {"width": w, "height": h}
    def set_viewport_size(self, s): pass
    def _geom(self):
        """Device pixels per CSS px when this page covers the whole screen, else 0 (a popup: use CDP input)."""
        try: w, h, d, vis = self._iso("[innerWidth,innerHeight,devicePixelRatio,document.visibilityState]")
        except Error: return 0
        return d if vis == "visible" and abs(w * d - W) < 3 and abs(h * d - H) < 3 and self.ctx._front == self._tid else 0
    def _settle_front(self):
        """Trusted X input lands in whatever window is showing, so acting on a page brings it to the front first."""
        if self.ctx._front != self._tid: self.bring_to_front()
    def bring_to_front(self):
        self._send("Page.bringToFront"); self.ctx._front = self._tid; time.sleep(0.12)

    # navigation
    def _wait_state(self, state="load", timeout=None, frame=None, loader=None):
        want = ("interactive", "complete") if state in ("domcontentloaded", "commit") else ("complete",)
        dl = time.time() + (30000 if timeout is None else (timeout or 1e9)) / 1000; f = frame or self
        while True:
            try:
                cur = self.ctx._call("Page.getFrameTree", None, self._psid)["frameTree"]["frame"].get("loaderId") if loader else None
                if (not loader or cur == loader) and (state == "commit" or f._iso("document.readyState") in want):
                    if state == "networkidle": time.sleep(1.2)
                    return
            except (_Gone, RuntimeError): pass
            if self._closed: raise Error("Target page has been closed")
            if time.time() > dl: raise TimeoutError("Timeout waiting for " + state)
            time.sleep(0.1)
    def goto(self, url, wait_until="load", timeout=None, referer=None):
        to = (30000 if timeout is None else timeout) / 1000 or 600
        try: r = self._send("Page.navigate", {"url": url, **({"referrer": referer} if referer else {})}, to)
        except RuntimeError as e: raise Error(str(e)[:300])
        except Exception as e:
            if "gave no answer" in str(e): raise TimeoutError("Timeout %dms exceeded: goto %s" % (to * 1000, url))
            raise
        if r.get("errorText"): raise Error("Page.goto: %s at %s" % (r["errorText"], url))
        self._worlds.clear()
        if r.get("loaderId"): self._wait_state(wait_until, to * 1000, None, r["loaderId"])
    def reload(self, wait_until="load", timeout=None):
        old = self.ctx._call("Page.getFrameTree", None, self._psid)["frameTree"]["frame"].get("loaderId")
        self._send("Page.reload"); dl = time.time() + 10
        while time.time() < dl and self.ctx._call("Page.getFrameTree", None, self._psid)["frameTree"]["frame"].get("loaderId") == old: time.sleep(0.05)
        self._worlds.clear(); self._wait_state(wait_until, timeout)
    def _hist(self, d):
        h = self._send("Page.getNavigationHistory"); i = h["currentIndex"] + d
        if 0 <= i < len(h["entries"]):
            self._send("Page.navigateToHistoryEntry", {"entryId": h["entries"][i]["id"]}); time.sleep(0.4); self._worlds.clear(); self._wait_state()
    def go_back(self, **k): self._hist(-1)
    def go_forward(self, **k): self._hist(1)
    def set_content(self, html, wait_until="load", timeout=None):
        if self.url in ("", "about:blank") or self.url.startswith("data:"): pass
        self._send("Page.setDocumentContent", {"frameId": self._tid, "html": html}); self._worlds.clear()
        self.ctx._run_inits(self); self._wait_state(wait_until, timeout)
    def wait_for_timeout(self, ms): time.sleep(ms / 1000)
    def wait_for_url(self, url, timeout=None, **k):
        dl = time.time() + (self._dt if timeout is None else timeout) / 1000
        import fnmatch
        ok = (lambda u: url.search(u)) if hasattr(url, "search") else url if callable(url) else (lambda u: fnmatch.fnmatch(u, url))
        while not ok(self.url):
            if time.time() > dl: raise TimeoutError("wait_for_url %s" % url)
            time.sleep(0.1)
    def add_init_script(self, script=None, path=None):
        self._send("Page.addScriptToEvaluateOnNewDocument", {"source": open(path).read() if path else script})
    def screenshot(self, path=None, clip=None, full_page=False, timeout=None, type="png", quality=None, **kw):
        p = {"format": type, **({"quality": quality} if quality else {})}
        if clip: p["clip"] = {**clip, "scale": 1}
        if full_page: p["captureBeyondViewport"] = True; m = self._send("Page.getLayoutMetrics")["cssContentSize"]; p["clip"] = {**{k: m[k] for k in ("x", "y", "width", "height")}, "scale": 1}
        d = base64.b64decode(self._send("Page.captureScreenshot", p, (timeout or 30000) / 1000)["data"])
        if path: open(path, "wb").write(d)
        return d
    def expect_popup(self, timeout=None): return self.ctx.expect_page(timeout)
    def close(self, **k):
        if not self._closed:
            try: self.ctx._call("Target.closeTarget", {"targetId": self._tid})
            except RuntimeError: pass
            dl = time.time() + 5
            while not self._closed and time.time() < dl: time.sleep(0.05)
            self._closed = True


class _Expect:
    def __init__(self, ctx, timeout): self.c, self.t, self._v = ctx, (30000 if timeout is None else timeout) / 1000, None
    def __enter__(self): self.n = {p._tid for p in self.c.pages}; return self
    def __exit__(self, et, *a):
        if et: return False
        dl = time.time() + self.t
        while time.time() < dl:
            new = [p for p in self.c.pages if p._tid not in self.n]
            if new: self._v = new[0]; self.c._front = self._v._tid; return False
            time.sleep(0.05)
        raise TimeoutError("Timeout %dms exceeded while waiting for event \"page\"" % (self.t * 1000))
    @property
    def value(self): return self._v


class CDPSession:
    def __init__(self, ctx, page): self.c, self.p = ctx, page
    def send(self, m, p=None): return self.p._send(m, p)
    def detach(self): pass
    def on(self, *a): pass


class _B:
    """ctx.browser: the recorder has one context, so a 'new' context is the kept one."""
    def __init__(self, ctx): self.c = ctx
    def new_context(self, **kw): return self.c
    def new_page(self, **kw): return self.c.new_page()
    @property
    def contexts(self): return [self.c]
    @property
    def version(self): return self.c._call("Browser.getVersion")["product"].split("/")[-1]
    def is_connected(self): return not self.c._dead
    def close(self): self.c.close()


_PERM = {"clipboard-read": "clipboardReadWrite", "clipboard-write": "clipboardSanitizedWrite", "geolocation": "geolocation", "notifications": "notifications",
         "camera": "videoCapture", "microphone": "audioCapture"}


class BrowserContext:
    def __init__(self, user_data_dir, args=(), bypass_csp=False, permissions=(), viewport=None, **kw):
        self._sess, self._pages, self._inits, self._handlers = {}, collections.OrderedDict(), [], []
        self._csp, self._front, self._dead, self._kw = bypass_csp, None, False, kw
        self._tmp = None if user_data_dir else tempfile.mkdtemp(prefix="drover-rec-")
        os.environ["DROVER_PROFILE"] = str(user_data_dir or self._tmp)
        self._xvfb = dw.start_display()
        extra = [a for a in args if not a.startswith(("--disable-blink-features", "--enable-automation"))]
        b = _Chrome.__new__(_Chrome); b.ctx = self; self._b = b
        _Chrome.__init__(b, extra=tuple(extra)); self._xt = XTest()
        f = [{"type": "page"}, {"type": "iframe"}]
        self._call("Target.setDiscoverTargets", {"discover": True, "filter": [{"type": "page"}]})
        self._call("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True, "filter": f})
        if permissions: self.grant_permissions(permissions)
        dl = time.time() + 20
        while not self.pages and time.time() < dl: time.sleep(0.05)
        p = self.pages[0]; p.bring_to_front()
        if p.url == "data:,": p.goto("about:blank")

    @property
    def browser(self): return _B(self)
    @property
    def pages(self): return [p for p in list(self._pages.values()) if not p._closed]
    def _call(self, m, p=None, sid=None, timeout=30): return self._b.cdp.call(m, p, sid, timeout)

    # Runs on the pipe's read thread: fire() only, never call().
    def _event(self, msg):
        m, p = msg.get("method", ""), msg.get("params") or {}
        fire = self._b.cdp.fire
        if m == "Target.attachedToTarget":
            t, sid = p["targetInfo"], p["sessionId"]
            if t["type"] == "page" and not t["url"].startswith(("chrome-extension:", "devtools:")):
                self._sess[sid] = {"type": "page", "root": t["targetId"], "page": t["targetId"]}
            elif t["type"] == "iframe":
                up = self._sess.get(msg.get("sessionId"), {})
                self._sess[sid] = {"type": "iframe", "root": t["targetId"], "page": up.get("page"), "parent_root": up.get("root")}
            else:
                fire("Runtime.runIfWaitingForDebugger", {}, sid); return
            fire("Page.enable", {}, sid)
            if t["type"] == "page":
                fire("Emulation.setFocusEmulationEnabled", {"enabled": True}, sid)
                for s in self._inits: fire("Page.addScriptToEvaluateOnNewDocument", {"source": s}, sid)
            if self._csp: fire("Page.setBypassCSP", {"enabled": True}, sid)
            fire("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True, "filter": [{"type": "iframe"}]}, sid)
            fire("Runtime.runIfWaitingForDebugger", {}, sid)
            if t["type"] == "page" and t["targetId"] not in self._pages: self._pages[t["targetId"]] = Page(self, t["targetId"], sid)
        elif m == "Target.detachedFromTarget": self._sess.pop(p.get("sessionId"), None)
        elif m == "Target.targetDestroyed":
            pg = self._pages.get(p.get("targetId"))
            if pg:
                pg._closed = True
                if self._front == pg._tid: self._front = None
        elif m == "Page.frameNavigated":
            s = self._sess.get(msg.get("sessionId"))
            pg = s and self._pages.get(s.get("page"))
            if pg: pg._worlds.pop(p["frame"]["id"], None)
        elif m == "Page.javascriptDialogOpening":                # Playwright's default: dismiss, except beforeunload
            fire("Page.handleJavaScriptDialog", {"accept": p.get("type") == "beforeunload"}, msg.get("sessionId"))

    def add_init_script(self, script=None, path=None):
        s = open(path).read() if path else script
        self._inits.append(s)
        for p in self.pages: p._send("Page.addScriptToEvaluateOnNewDocument", {"source": s, "runImmediately": True})
    def _run_inits(self, page):
        for s in self._inits:
            try: page._send("Runtime.evaluate", {"expression": s})
            except RuntimeError: pass
    def new_page(self):
        tid = self._call("Target.createTarget", {"url": "about:blank"})["targetId"]; dl = time.time() + 20
        while tid not in self._pages and time.time() < dl: time.sleep(0.02)
        p = self._pages[tid]; p.bring_to_front(); return p
    def expect_page(self, timeout=None): return _Expect(self, timeout)
    expect_popup = expect_page
    def new_cdp_session(self, page): return CDPSession(self, page)
    def grant_permissions(self, perms, origin=None):
        self._call("Browser.grantPermissions", {"permissions": [_PERM.get(x, x) for x in perms], **({"origin": origin} if origin else {})})
    def cookies(self, urls=None): return self._call("Storage.getCookies")["cookies"]
    def add_cookies(self, cs): self._call("Storage.setCookies", {"cookies": cs})
    def clear_cookies(self, **k): self._call("Storage.clearCookies")
    def storage_state(self, path=None, **k): return {"cookies": self.cookies(), "origins": []}
    def set_default_timeout(self, ms):
        for p in self.pages: p._dt = ms
    def set_default_navigation_timeout(self, ms): pass
    def on(self, ev, fn): pass
    def close(self):
        if self._dead: return
        self._dead = True
        try: self._call("Browser.close", timeout=10)
        except Exception: pass
        try: self._b.proc.wait(15)
        except Exception: self._b.close()
        for p in self._pages.values(): p._closed = True


class _Chromium:
    name = "chromium"
    def launch_persistent_context(self, user_data_dir, args=(), viewport="unset", no_viewport=False, device_scale_factor=None, **kw):
        a = list(args or [])
        if isinstance(viewport, dict) and not any(x.startswith("--window-size") for x in a): a += ["--window-size=%d,%d" % (viewport["width"], viewport["height"])]
        if device_scale_factor and not any("device-scale-factor" in x for x in a): a += ["--force-device-scale-factor=%s" % device_scale_factor]
        for k in ("headless", "channel", "ignore_default_args", "slow_mo"): kw.pop(k, None)
        return BrowserContext(user_data_dir, a, **kw)
    def launch(self, args=(), **kw): return _Launched(list(args or []))


class _Launched:
    def __init__(self, args): self._a, self._c = args, []
    def new_context(self, viewport=None, device_scale_factor=None, storage_state=None, **kw):
        c = _Chromium().launch_persistent_context("", self._a, viewport=viewport or {"width": 1280, "height": 720}, device_scale_factor=device_scale_factor,
                                                  bypass_csp=kw.get("bypass_csp", False))
        if isinstance(storage_state, dict): c.add_cookies(storage_state.get("cookies", []))
        self._c.append(c); return c
    def new_page(self, **kw): return self.new_context(**kw).pages[0]
    @property
    def contexts(self): return self._c
    def close(self): [c.close() for c in self._c]


class _PW:
    chromium = _Chromium()
    def stop(self): pass


class sync_playwright:
    def __enter__(self): return _PW()
    def __exit__(self, *a): return False
    def start(self): return _PW()


ViewportSize = dict
def expect(*a, **k): raise Error("expect() is not part of the drover layer")
