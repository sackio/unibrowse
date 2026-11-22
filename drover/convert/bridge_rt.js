// Runtime half of bridge.mjs. Runs in drover's ISOLATED world: the page cannot
// see any of it. Each write becomes a request in __hb.q and a promise the Python
// side settles after the real input. Nothing here clicks, types or navigates.
(() => {
  const hb = window.__hb = { q: null, n: 0, done: false, els: new Map(), timers: new Set(), state: "run" };
  const isEl = x => x && x.nodeType === 1 && x.ownerDocument;
  const protoSet = [];
  for (const C of [HTMLInputElement, HTMLTextAreaElement, HTMLSelectElement]) {
    for (const k of ["value", "checked"]) { const d = Object.getOwnPropertyDescriptor(C.prototype, k); if (d && d.set) protoSet.push([d.set, k]); }
  }
  const refuse = why => { const e = new Error("NO_HUMAN: " + why); e.noHuman = true; hb.refused = why; return e; };
  const path = el => {
    const root = el.getRootNode(); if (root !== document) return null;
    const uniq = s => { try { return document.querySelectorAll(s).length === 1; } catch (e) { return false; } };
    if (el.id && uniq("#" + CSS.escape(el.id))) return "#" + CSS.escape(el.id);
    const out = [];
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      if (e !== el && e.id && uniq("#" + CSS.escape(e.id))) { out.unshift("#" + CSS.escape(e.id)); break; }
      const sib = e.parentElement ? [...e.parentElement.children].filter(x => x.tagName === e.tagName) : [e];
      out.unshift(e.tagName.toLowerCase() + (sib.length > 1 ? `:nth-of-type(${sib.indexOf(e) + 1})` : ""));
    }
    const s = out.join(" > ");
    return document.querySelector(s) === el && uniq(s) ? s : null;
  };
  // client rect in TOP-document coordinates (same-origin iframes included)
  const rect = el => {
    const r = el.getBoundingClientRect(); let x = r.left, y = r.top;
    for (let w = el.ownerDocument.defaultView; w && w !== window && w.frameElement; w = w.parent) { const f = w.frameElement.getBoundingClientRect(); x += f.left + w.frameElement.clientLeft; y += f.top + w.frameElement.clientTop; }
    return [x, y, r.width, r.height];
  };
  const label = el => ((el.innerText || el.textContent || "") + " " + (el.value || "") + " " + (el.getAttribute("aria-label") || "")).replace(/\s+/g, " ").trim().slice(0, 200);
  const ask = async req => {
    while (hb.q) await new Promise(r => setTimeout(r, 20));         // one hand
    return await new Promise((res, rej) => { hb.q = { id: ++hb.n, ...req }; hb.settle = (ok, v) => { hb.q = null; ok ? res(v) : rej(new Error("INPUT: " + v)); }; });
  };
  const target = el => {
    if (!el.isConnected) throw refuse("element is not in the page");
    const p = path(el);
    if (!p && !el.getBoundingClientRect().width) throw refuse("element has no size and no path");
    return { sel: p, rect: p ? null : rect(el), label: label(el), tag: el.tagName, field: ((el.type || "") + " " + (el.name || "") + " " + (el.id || "") + " " + (el.autocomplete || "")) };
  };
  let last = null, buf = null;
  const flush = async () => { if (!buf) return; const b = buf; buf = null; await ask({ op: "type", ...target(b.el), value: b.text }); };
  // pointerdown + mousedown + mouseup + click on one element is ONE human click
  const oneClick = async el => {
    if (last && last.el === el && performance.now() - last.t < 1500) { last.t = performance.now(); return; }
    await ask({ op: "click", ...target(el) }); last = { el, t: performance.now() };
  };
  const nul = (el, opt, what) => { if (el == null) { if (opt) return true; throw new TypeError(`Cannot read properties of ${el} (reading '${what}')`); } return false; };
  const h = window.__h = {
    async click(el, opt, ...a) { if (nul(el, opt, "click")) return; if (!isEl(el)) return el.click(...a); await flush();
      // after synthetic pointer events, .click() is the tail of the same press; otherwise it is its own click
      if (last && last.el === el && performance.now() - last.t < 1500) { last = null; return; }
      await ask({ op: "click", ...target(el) }); },
    async focus(el, opt, m, ...a) { if (nul(el, opt, "focus")) return; if (!isEl(el)) return el.focus(...a); },
    async nop(el, opt, m, ...a) { if (nul(el, opt, m)) return; if (!isEl(el)) return el[m](...a); },
    async submit(el, opt) { if (nul(el, opt, "submit")) return; if (!isEl(el)) return el.submit(); await flush();
      const f = el.closest("form") || el; const b = f.querySelector('[type=submit],button:not([type])');
      if (b) return ask({ op: "click", ...target(b) });
      const i = [...f.querySelectorAll("input:not([type=hidden]),textarea")].pop(); if (!i) throw refuse("form has nothing to submit it with");
      return ask({ op: "key", key: "Return", ...target(i) }); },
    async dispatch(el, opt, ev) { if (nul(el, opt, "dispatchEvent")) return;
      const t = ev && ev.type;
      if (/^(input|change|blur|focus|focusin|focusout|mouseover|mouseenter|mousemove|pointerover|pointerenter|pointermove|keyup|keypress|textInput|compositionstart|compositionend|beforeinput)$/.test(t)) return true;
      if (!isEl(el)) throw refuse(`synthetic '${t}' on ${el === window ? "window" : el === document ? "document" : "a non-element"}`);
      await flush();
      if (/^(pointerdown|mousedown|click|touchstart)$/.test(t)) { await oneClick(el); return true; }
      if (/^(pointerup|mouseup|touchend)$/.test(t)) return true;
      if (t === "keydown") { await ask({ op: "key", key: ev.key || "Return", ...target(el) }); return true; }
      if (t === "submit") { await h.submit(el, 0); return true; }
      throw refuse(`synthetic '${t}'`); },
    async set(el, k, v, oper) {
      if (!isEl(el) || !el.isConnected) {
        if (isEl(el) && !el.isConnected) { return oper === "+=" ? (el[k] += v) : (el[k] = v); }   // a scratch node
        if (el === document.scrollingElement || el == null) throw new TypeError("cannot set " + k);
        return oper === "+=" ? (el[k] += v) : oper === "=" ? (el[k] = v) : (() => { throw refuse("assignment " + oper); })(); }
      if (k === "scrollTop" || k === "scrollLeft") { await flush(); if (k === "scrollLeft") throw refuse("horizontal scroll");
        const to = oper === "+=" ? el.scrollTop + v : oper === "-=" ? el.scrollTop - v : v;
        const dy = Math.max(0, Math.min(to, el.scrollHeight - el.clientHeight)) - el.scrollTop; if (Math.abs(dy) >= 40) await ask({ op: "wheel", dy, over: el === document.scrollingElement || el === document.body ? null : target(el) }); return v; }
      if (k === "selected") { const s = el.closest("select"); await flush(); if (v) await ask({ op: "select", ...target(s), value: el.text.replace(/\s+/g, " ").trim(), optvalue: el.value }); return v; }
      if (el.tagName === "SELECT" && (k === "value" || k === "selectedIndex")) { await flush();
        const o = k === "value" ? [...el.options].find(o => o.value === String(v)) : el.options[v]; if (!o) throw refuse("no such option " + v);
        if (el.options[el.selectedIndex] === o) return v; await ask({ op: "select", ...target(el), value: o.text.replace(/\s+/g, " ").trim(), optvalue: o.value }); return v; }
      if (k === "checked") { await flush(); if (!!el.checked !== !!v) await ask({ op: "click", ...target(el) }); return v; }
      if ((k === "textContent" || k === "innerText" || k === "innerHTML") && !el.isContentEditable) throw refuse(`script sets .${k} on the page`);
      v = String(v ?? "");
      if (oper === "+=") { if (buf && buf.el === el) buf.text += v; else { await flush(); buf = { el, text: (el.value ?? el.innerText ?? "") + v }; } return v; }
      if (buf && buf.el === el) buf = null; else await flush();
      if (v === "") { buf = null; if ((el.value ?? el.innerText) === "") return v; await ask({ op: "clear", ...target(el) }); return v; }
      await ask({ op: "type", ...target(el), value: v }); return v; },
    async call(f, self, ...a) { const p = protoSet.find(x => x[0] === f); if (p && isEl(self)) return h.set(self, p[1], a[0], "="); return f.call(self, ...a); },
    async exec(d, opt, cmd, ui, val) { const el = document.activeElement; if (/^(insertText)$/i.test(cmd) && isEl(el)) { await h.set(el, "value" in el ? "value" : "innerText", val, "="); return true; }
      if (/^(selectAll|delete|copy)$/i.test(cmd)) return true; throw refuse("execCommand " + cmd); },
    async nav(u) { await flush(); hb.nav = new URL(String(u), location.href).href; return ask({ op: "nav", url: hb.nav }); },
    async hist(m) { await flush(); return ask({ op: "key", key: m === "back" ? "alt+Left" : "alt+Right" }); },
    async scrollTo(w, opt, a, b) { if (nul(w, opt, "scrollTo")) return; const y = typeof a === "object" ? a?.top : b; if (isEl(w)) return h.set(w, "scrollTop", y ?? 0, "="); const dy = (y ?? 0) - scrollY; if (Math.abs(dy) >= 40) await ask({ op: "wheel", dy, over: null }); },
    async scrollBy(w, opt, a, b) { if (nul(w, opt, "scrollBy")) return; const dy = typeof a === "object" ? a?.top : b; if (isEl(w)) return h.set(w, "scrollTop", w.scrollTop + (dy || 0), "="); if (dy) await ask({ op: "wheel", dy, over: null }); },
    async arr(list, m, f, ...rest) {
      if (!Array.isArray(list)) list = Array.from(list);
      if (m === "reduce") { let acc = rest.length ? rest[0] : list[0]; for (let i = rest.length ? 0 : 1; i < list.length; i++) acc = await f(acc, list[i], i, list); return acc; }
      const out = [];
      for (let i = 0; i < list.length; i++) {
        const r = await f(list[i], i, list);
        if (m === "find" && r) return list[i]; if (m === "findIndex" && r) return i;
        if (m === "some" && r) return true; if (m === "every" && !r) return false;
        if (m === "map") out.push(r); else if (m === "flatMap") out.push(...[].concat(r)); else if (m === "filter" && r) out.push(list[i]);
      }
      return m === "forEach" || m === "find" ? undefined : m === "findIndex" ? -1 : m === "some" ? false : m === "every" ? true : out; },
    timer(f, ms, ...a) { const p = new Promise(r => setTimeout(r, ms || 0)).then(flush).then(() => f(...a)).catch(e => { hb.timerError = String(e && e.message || e); }); hb.timers.add(p); p.finally(() => hb.timers.delete(p)); return 0; },
    // one tick at a time: the next waits for the human action of the last
    interval(f, ms, ...a) { const k = { on: true, iv: 1 }; const p = (async () => { while (k.on) { await new Promise(r => setTimeout(r, ms || 0)); if (k.on) await f(...a); } })().catch(e => { hb.timerError = String(e && e.message || e); }); hb.timers.add(p); p.finally(() => hb.timers.delete(p)); return k; },
    clear(k) { if (k && k.iv) k.on = false; else clearTimeout(k); },
    val(el) { return buf && buf.el === el ? buf.text : el.value; },
    promise(f) { return new Promise((res, rej) => { Promise.resolve(f(res, rej)).catch(rej); }); },
    fetch(u, o) { const m = String((o && o.method) || (u && u.method) || "GET").toUpperCase();
      if (/(^|\.)amazon\./.test(location.hostname)) return Promise.reject(refuse("in-page fetch on Amazon"));
      if (m !== "GET" && m !== "HEAD" && !hb.readPost) return Promise.reject(refuse(`fetch ${m} ${String(u && u.url || u).slice(0, 120)}`));
      return fetch(u, o); },
  };
  hb.run = async (f, args, opts) => {
    hb.readPost = !!(opts && opts.readPost);
    try { hb.value = await f(...args); await flush(); while (hb.timers.size) await Promise.all([...hb.timers]); await flush(); hb.state = "done"; }
    catch (e) { hb.state = "error"; hb.error = String(e && e.message || e); hb.stack = String(e && e.stack || "").slice(0, 600); }
    if (hb.value !== undefined) try { hb.value = JSON.parse(JSON.stringify(hb.value)); } catch (e) { hb.value = String(hb.value); }
  };
  return 1;
})()
