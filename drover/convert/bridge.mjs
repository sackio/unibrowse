// bridge: rewrite a stored unibrowse page macro so it runs UNCHANGED in logic
// (branches, loops, closures, computed values) while every WRITE pauses the
// code and is done by drover's real input.
//
// Ben, #unibrowse 2026-11-22 15:22: "full cross compatibility of macros into
// drover human mode". macro2drover.mjs converts statically to a linear step
// list, which cannot express control flow; this one keeps the code and swaps
// its write primitives for awaited calls on `__h` (bridge_rt.js), which queue a
// request the Python side (flows/bridge.py) serves with Live.act.
//
//   el.click()            -> (await __h.click(el))
//   el.value = v          -> (await __h.set(el, "value", v))
//   el.dispatchEvent(ev)  -> (await __h.dispatch(el, ev))
//   location.href = u     -> (await __h.nav(u))
//   fetch(u, o)           -> __h.fetch(u, o)           (writes are refused there)
// The receiver is checked AT RUN TIME, so `row.value = 3` on a plain object is
// still an ordinary assignment.
import * as acorn from "acorn";

const isFn = n => n && /^(FunctionExpression|ArrowFunctionExpression|FunctionDeclaration)$/.test(n.type);
const ARR = new Set(["forEach", "map", "filter", "find", "some", "every", "findIndex", "flatMap", "reduce"]);
const OPT = { ecmaVersion: "latest", sourceType: "script", locations: true, allowAwaitOutsideFunction: true };

export function parseMacro(code) {
  const c = code.trim().replace(/;+\s*$/, "");
  const ast = acorn.parse(`(${c})`, OPT);
  let e = ast.body[0].expression, iife = false;
  if (e.type === "CallExpression" && isFn(e.callee)) { e = e.callee; iife = true; }
  else if (!isFn(e)) throw Object.assign(new Error("macro code is not a function"), { kind: "not-a-function" });
  return { ast, fn: e, iife, text: `(${c})` };
}

export function bridge(code) {
  const { fn, text } = parseMacro(code);
  const flags = [];
  const flag = (n, kind, note) => flags.push({ line: n?.loc?.start?.line ?? 0, kind, note });

  // ---- parents, names ----
  const parent = new Map(); const all = [];
  (function visit(n, p) {
    if (!n || typeof n.type !== "string") return;
    parent.set(n, p); all.push(n);
    for (const k of Object.keys(n)) {
      const v = n[k];
      if (Array.isArray(v)) v.forEach(x => x && typeof x.type === "string" && visit(x, n));
      else if (v && typeof v.type === "string") visit(v, n);
    }
  })(fn, null);
  const ownerFn = n => { let p = parent.get(n); while (p && !isFn(p)) p = parent.get(p); return p; };
  const prop = n => n?.type === "MemberExpression" && !n.computed ? n.property.name : null;
  const isLoc = n => {
    const t = text.slice(n.start, n.end).replace(/\s/g, "");
    return /^((window|document|top|self|globalThis)\.)?location(\.href)?$/.test(t) && !(t === "location" && isShadowed("location"));
  };
  const isShadowed = name => all.some(x => x.type === "VariableDeclarator" && x.id.name === name);
  const isWin = (n, f) => n.type === "Identifier" && n.name === f || (prop(n) === f && /^(window|self|globalThis)$/.test(n.object.name || ""));

  // ---- which nodes are write operations ----
  const op = new Map();          // node -> (render) => string
  for (const n of all) {
    if (n.type === "CallExpression") {
      const c = n.callee, m = prop(c);
      const args = r => n.arguments.map(r).join(", ");
      if (m && c.object.type !== "Super") {
        const opt = c.optional ? "1" : "0";
        const on = (name, extra = r => n.arguments.length ? ", " + args(r) : "") =>
          op.set(n, r => `(await __h.${name}(${r(c.object)}, ${opt}${extra(r)}))`);
        if (m === "click") on("click");
        else if (m === "submit" || m === "requestSubmit") on("submit");
        else if (m === "dispatchEvent") on("dispatch");
        else if (m === "focus" || m === "select" || m === "blur" || m === "scrollIntoView") {
          if (n.arguments.length <= 1) on(m === "focus" ? "focus" : "nop", r => `, ${JSON.stringify(m)}${n.arguments.length ? ", " + args(r) : ""}`);
        }
        else if (m === "scrollTo" || m === "scrollBy") on(m);
        else if (m === "call" && n.arguments.length >= 2) op.set(n, r => `(await __h.call(${r(c.object)}, ${args(r)}))`);
        else if ((m === "assign" || m === "replace") && isLoc(c.object)) op.set(n, r => `(await __h.nav(${args(r)}))`);
        else if (m === "reload" && isLoc(c.object)) op.set(n, () => `(await __h.nav(location.href))`);
        else if (/^(back|forward)$/.test(m) && /^(window\.)?history$/.test(text.slice(c.object.start, c.object.end))) op.set(n, () => `(await __h.hist(${JSON.stringify(m)}))`);
        else if (m === "open" && /^(window|self)$/.test(c.object.name || "")) op.set(n, r => `(await __h.nav(${args(r)}))`);
        else if (m === "sendBeacon") { flag(n, "write-network", "navigator.sendBeacon has no human equivalent"); }
        else if (m === "execCommand") on("exec");
      }
      if (isWin(c, "clearInterval") || isWin(c, "clearTimeout")) op.set(n, r => `__h.clear(${args(r)})`);
      if (isWin(c, "fetch")) op.set(n, r => `__h.fetch(${args(r)})`);
    } else if (n.type === "AssignmentExpression") {
      const L = n.left;
      if (isLoc(L)) op.set(n, r => `(await __h.nav(${r(n.right)}))`);
      else if (L.type === "MemberExpression") {
        const k = prop(L);
        if (/^(value|checked|selectedIndex|selected|textContent|innerText|innerHTML|scrollTop|scrollLeft)$/.test(k || ""))
          op.set(n, r => `(await __h.set(${r(L.object)}, ${JSON.stringify(k)}, ${r(n.right)}, ${JSON.stringify(n.operator)}))`);
        if (k === "cookie" && L.object.name === "document") flag(n, "write-storage", "document.cookie written by script");
        const full = text.slice(L.start, L.end).replace(/\s/g, "");
        if (/^(window\.fetch|XMLHttpRequest\.prototype\.\w+|window\.XMLHttpRequest)$/.test(full))
          flag(n, "needs-page-world", `hooks ${full}: the page's own calls cannot be seen from the isolated world`);
      }
    } else if (n.type === "NewExpression" && n.callee.name === "XMLHttpRequest") {
      const methods = [...text.matchAll(/\.open\(\s*['"](\w+)['"]/g)].map(x => x[1].toUpperCase());
      if (!methods.length || methods.some(x => x !== "GET" && x !== "HEAD")) flag(n, "write-network", `XMLHttpRequest ${methods.join("/") || "?"}`);
    }
    if (n.type === "CallExpression" && /^(setItem|removeItem|clear)$/.test(prop(n.callee) || "") && /Storage$/.test(text.slice(n.callee.object.start, n.callee.object.end)))
      flag(n, "write-storage", "page storage written by script");
  }
  // `el.value += ch` is buffered into one human type; a read of .value must see the buffer
  if (/\.value\s*\+=/.test(text)) for (const n of all) if (n.type === "MemberExpression" && prop(n) === "value" && !n.optional) {
    const p = parent.get(n);
    const lhs = (p.type === "AssignmentExpression" && p.left === n) || (p.type === "CallExpression" && p.callee === n) || p.type === "UpdateExpression" || p.type === "ChainExpression" || (p.type === "UnaryExpression" && p.operator === "delete");
    if (!lhs) op.set(n, r => `__h.val(${r(n.object)})`);
  }
  const awaits = n => /^\(await/.test(op.get(n)?.(() => "x") || "");

  // ---- functions that must become async: fixpoint over direct ops + calls ----
  const asyncFns = new Set();
  const nameOf = f => {
    if (f.type === "FunctionDeclaration") return f.id?.name;
    const p = parent.get(f);
    return p?.type === "VariableDeclarator" && p.init === f ? p.id.name
      : p?.type === "AssignmentExpression" && p.right === f && p.left.type === "Identifier" ? p.left.name : null;
  };
  for (const n of op.keys()) if (awaits(n)) { const f = ownerFn(n); if (f) asyncFns.add(f); }
  const callbackAwait = new Map();     // call node -> kind handled
  for (let changed = true; changed;) {
    changed = false;
    const names = new Set([...asyncFns].map(nameOf).filter(Boolean));
    const add = f => { if (f && !asyncFns.has(f)) { asyncFns.add(f); changed = true; } };
    for (const n of all) {
      if (n.type !== "CallExpression") continue;
      const c = n.callee;
      const hit = (c.type === "Identifier" && names.has(c.name)) || (isFn(c) && asyncFns.has(c));
      if (hit && !callbackAwait.has(n)) { callbackAwait.set(n, "call"); changed = true; }
      const cb = n.arguments.find(a => (isFn(a) && asyncFns.has(a)) || (a.type === "Identifier" && names.has(a.name)));
      if (cb && !callbackAwait.has(n)) {
        if (c.type === "MemberExpression" && ARR.has(prop(c))) { callbackAwait.set(n, "arr"); changed = true; }
        else if (isWin(c, "setInterval")) { callbackAwait.set(n, "interval"); changed = true; }
        else if (isWin(c, "setTimeout")) { callbackAwait.set(n, "timer"); changed = true; }
        else if (prop(c) === "then" || prop(c) === "catch" || prop(c) === "finally") { callbackAwait.set(n, "then"); changed = true; }
      }
      const k = callbackAwait.get(n);
      if (k === "call" || k === "arr") add(ownerFn(n));
    }
  }
  // the rest: an async function nobody waits for
  for (const f of asyncFns) {
    if (f === fn) continue;
    const p = parent.get(f);
    const ok = nameOf(f) || (p?.type === "CallExpression" && (callbackAwait.has(p) || (p.callee === f))) ||
      (p?.type === "NewExpression" && p.callee.name === "Promise") || f.async;
    if (!ok) flag(f, "async-escape", "a callback that acts is handed to code that will not wait for it");
    if (f.generator) flag(f, "async-escape", "generator that acts");
  }
  const anyWrite = [...op.keys()].some(n => awaits(n));

  // ---- render ----
  const render = n => {
    const o = op.get(n);
    let s;
    if (o) s = o(render);
    else if (n.type === "CallExpression" && callbackAwait.has(n)) {
      const k = callbackAwait.get(n), a = n.arguments.map(render).join(", ");
      if (k === "arr") s = `(await __h.arr(${render(n.callee.object)}, ${JSON.stringify(prop(n.callee))}, ${a}))`;
      else if (k === "interval") s = `__h.interval(${a})`;
      else if (k === "timer") s = `__h.timer(${a})`;
      else if (k === "call") s = `(await ${raw(n)})`;
      else s = raw(n);
    }
    else if (n.type === "NewExpression" && n.callee.name === "Promise" && asyncFns.has(n.arguments[0])) s = `__h.promise(${render(n.arguments[0])})`;
    else s = raw(n);
    if (isFn(n) && asyncFns.has(n) && !n.async) {
      const p = parent.get(n);
      s = p?.type === "Property" && p.method ? s : "async " + s;
    }
    return s;
  };
  const raw = n => {
    const kids = [];
    for (const k of Object.keys(n)) {
      const v = n[k];
      if (Array.isArray(v)) v.forEach(x => x && typeof x.type === "string" && kids.push(x));
      else if (v && typeof v.type === "string") kids.push(v);
    }
    kids.sort((a, b) => a.start - b.start);
    let s = "", at = n.start;
    for (const k of kids) { if (k.start < at) continue; s += text.slice(at, k.start) + render(k); at = k.end; }
    return s + text.slice(at, n.end);
  };
  // A POST is refused at run time. It only makes the macro unusable when the POST IS the macro.
  if (all.some(n => n.type === "Property" && (n.key.name ?? n.key.value) === "method" && /^(POST|PUT|PATCH|DELETE)$/i.test(n.value.value ?? "")) && all.some(n => n.type === "CallExpression" && isWin(n.callee, "fetch")))
    flag(fn, anyWrite ? "post-refused" : "write-network", "an API write (fetch POST) is refused in human mode");
  const js = render(fn);
  acorn.parse(`(${js})`, OPT);           // a rewrite that does not parse must not ship
  return { js, flags, writes: anyWrite, async: asyncFns.size };
}
