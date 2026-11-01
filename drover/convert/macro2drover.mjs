// macro2drover: convert a stored unibrowse macro into a drover HUMAN-MODE step list.
//
// Ben, #unibrowse-v2 2026-11-01: "a conversion language tool where you can take any
// old style programmatic macro from unibrowse and convert it into a human usage
// script in drover" ... "a combination of programmatic reading and human mode for
// any writing" ... "we need to make sure that our macros don't lose our
// stealthiness" ... "human mode and programmatic versions of the same macros".
//
// THE RULE THE CONVERSION ENFORCES:
//   · a WRITE (click, value set, check, key, submit, navigation) becomes a drover
//     step, so it happens as real XTEST input at human pace;
//   · a READ stays programmatic: a read-only `eval` that returns data;
//   · a write that has no human equivalent (fetch/XHR POST, sendBeacon, storage
//     or cookie writes) is NEVER silently dropped and never kept as script: it is
//     reported as a flag with its source line, and the output is marked partial.
//
// Control flow is not modelled: a step list is linear. A branch or loop is
// converted along its body ONCE and flagged, so a reviewer knows exactly where a
// human-mode version may diverge from the programmatic one.
//
//   node macro2drover.mjs <macro.json>     (a browser_get_macro record) -> JSON on stdout
import * as acorn from "acorn";
import * as walk from "acorn-walk";
import fs from "node:fs";

const SECRET = /pass|secret|token|card|cvv|cvc|otp|code|pin|bearer|key/i;
const CLICKISH = new Set(["click"]);

export function convert(macro) {
  const src = macro.code || "";
  const out = { steps: [], flags: [], params: {}, reads: 0, writes: 0 };
  let ast;
  try {
    ast = acorn.parse(`(${src})`, { ecmaVersion: "latest", sourceType: "script", locations: true, allowAwaitOutsideFunction: true });
  } catch (e) {
    out.flags.push({ line: e.loc?.line ?? 0, kind: "parse-error", note: String(e.message) });
    return finish(macro, out);
  }
  const fn = ast.body[0]?.expression;
  if (!fn || !/Function/.test(fn.type)) {
    out.flags.push({ line: 1, kind: "not-a-function", note: "macro code is not a function expression" });
    return finish(macro, out);
  }
  const [pParam, ctxParam] = fn.params;
  const scope = {
    src, out, root: fn,
    paramNames: new Set(),            // identifiers that hold the params object
    paramVars: new Map(),             // local name -> param key (destructured / aliased)
    elems: new Map(),                 // local name -> drover locator
    ctx: ctxParam?.type === "Identifier" ? ctxParam.name : null,
    helpers: new Map(),               // local function name -> its node (inlined once)
    inlined: new Set(),
  };
  bindParams(pParam, scope);
  const body = fn.body.type === "BlockStatement" ? fn.body.body : [{ type: "ReturnStatement", argument: fn.body, loc: fn.body.loc }];
  walkBlock(body, scope, 0);
  if (!out.steps.some(isAct) && !out.flags.some(f => f.kind.startsWith("write-") || f.kind === "nested-macro")) {
    // A macro that never acts is a pure READ: keep it whole and programmatic.
    // Its return expression alone would lose the locals it reads from.
    if (WRITE_RE.test(src)) {
      out.flags.push({ line: 0, kind: "write-unrecognized", note: "the code writes in a way the converter does not map -- review by hand" });
    } else {
      out.steps = [{ do: "eval", js: `(${src})({{params}})`, as: "result" }];
      out.reads = 1;
      out.flags = [];
    }
  }
  return finish(macro, out);
}
const WRITE_RE = /\.click\s*\(|\.value\s*=[^=]|\.checked\s*=[^=]|dispatchEvent|\.submit\s*\(|requestSubmit|location(\.href)?\s*=[^=]|location\.(assign|replace)|method\s*:\s*['"](POST|PUT|PATCH|DELETE)|sendBeacon|\.send\s*\(/i;

function tidy(steps) {
  // A scripted sequence often focuses, clears and re-clicks one field; a hand clicks it once.
  const same = (a, b) => a && b && a.sel === b.sel && (a.text || "") === (b.text || "");
  const out = [];
  for (const st of steps) {
    const prev = out[out.length - 1];
    if ((st.do === "click" || st.do === "focus") && prev && (prev.do === "click" || prev.do === "focus") && same(prev, st)) { out[out.length - 1] = { ...st, do: "click" }; continue; }
    if (st.do === "wait" && prev?.do === "wait") { prev.seconds = +(prev.seconds + st.seconds).toFixed(2); continue; }
    out.push(st);
  }
  return out;
}
function finish(macro, out) {
  out.steps = tidy(out.steps);
  const unconvertible = out.flags.filter(f => f.kind.startsWith("write-")).length;
  return {
    macro: { id: macro.id, name: macro.name, site: macro.site, version: macro.version, kind: macro.kind || "page" },
    converter: "macro2drover 1",
    status: out.flags.some(f => f.kind === "parse-error" || f.kind === "not-a-function") ? "failed"
      : unconvertible ? "partial" : out.flags.length ? "review" : "clean",
    params: out.params,
    steps: out.steps,
    flags: out.flags,
    stats: { humanWrites: out.writes, programmaticReads: out.reads, unconvertibleWrites: unconvertible },
  };
}

// ---------------------------------------------------------------- params ---
function bindParams(p, sc) {
  if (!p) return;
  if (p.type === "Identifier") sc.paramNames.add(p.name);
  else if (p.type === "ObjectPattern") for (const prop of p.properties) bindPattern(prop, sc);
  else if (p.type === "AssignmentPattern") bindParams(p.left, sc);
}
function bindPattern(prop, sc) {
  if (prop.type !== "Property") return;
  const key = prop.key.name ?? prop.key.value;
  const v = prop.value.type === "AssignmentPattern" ? prop.value.left : prop.value;
  if (v.type === "Identifier") { sc.paramVars.set(v.name, key); noteParam(sc, key); }
}
function noteParam(sc, key) {
  if (!sc.out.params[key]) sc.out.params[key] = SECRET.test(key) ? { env: "P_" + key.toUpperCase() } : { text: `{{${key}}}` };
}
// Is `node` a reference to a macro parameter? Returns the param key or null.
function paramOf(node, sc) {
  if (!node) return null;
  if (node.type === "Identifier" && sc.paramVars.has(node.name)) return sc.paramVars.get(node.name);
  if (node.type === "MemberExpression" && !node.computed && node.object.type === "Identifier" && sc.paramNames.has(node.object.name))
    return node.property.name;
  if (node.type === "LogicalExpression") return paramOf(node.left, sc);   // p.x || 'default'
  if (node.type === "ChainExpression") return paramOf(node.expression, sc);
  return null;
}

// --------------------------------------------------------------- walking ---
function walkBlock(stmts, sc, depth) {
  for (const s of stmts) walkStmt(s, sc, depth);
}

function walkStmt(s, sc, depth) {
  if (!s) return;
  switch (s.type) {
    case "VariableDeclaration":
      for (const d of s.declarations) declare(d, sc, depth);
      return;
    case "ExpressionStatement":
      return expr(s.expression, sc, depth);
    case "ReturnStatement":
      if (s.argument) readTail(s.argument, sc, depth);
      return;
    case "BlockStatement":
      return walkBlock(s.body, sc, depth);
    case "IfStatement": {
      if (isGuard(s.consequent)) { if (s.alternate) walkStmt(s.alternate, sc, depth + 1); return; }
      // A guard (`if (!el) return {error}`) needs nothing: in a live run the
      // act/sense of the next step reports the same condition. Only a branch
      // that itself ACTS is flagged, because only there can the human run
      // diverge from the programmatic one.
      const n = sc.out.steps.length;
      walkStmt(s.consequent, sc, depth + 1);
      if (sc.out.steps.slice(n).some(isAct))
        flag(sc, s, "branch", "if: these steps run only when the condition holds -- check it with sense before acting");
      if (s.alternate && containsAct(s.alternate, sc))
        flag(sc, s.alternate, "branch-else", "else branch acts too and is NOT converted -- drive it live if it matters");
      return;
    }
    case "ForStatement": case "ForOfStatement": case "ForInStatement": case "WhileStatement": case "DoWhileStatement": {
      if (isPollLoop(s, sc)) return;
      const n = sc.out.steps.length;
      walkStmt(s.body, sc, depth + 1);
      if (sc.out.steps.slice(n).some(isAct))
        flag(sc, s, "loop", "loop body converted ONCE; repeat it per item in a live session");
      return;
    }
    case "TryStatement":
      walkStmt(s.block, sc, depth);
      return;
    case "FunctionDeclaration":
      sc.helpers.set(s.id.name, s);
      return;
    case "SwitchStatement":
      flag(sc, s, "branch", "switch: first case converted only");
      if (s.cases[0]) walkBlock(s.cases[0].consequent, sc, depth + 1);
      return;
    default:
      return;
  }
}

function declare(d, sc, depth) {
  if (d.id.type === "ObjectPattern" && d.init && (sc.paramNames.has(d.init.name) || (d.init.type === "LogicalExpression" && sc.paramNames.has(d.init.left?.name)))) {
    for (const prop of d.id.properties) bindPattern(prop, sc);
    return;
  }
  if (d.id.type !== "Identifier" || !d.init) { if (d.init) expr(d.init, sc, depth); return; }
  const name = d.id.name;
  const init = unwrap(d.init);
  // const p = params || {}  /  const p = params
  if ((init.type === "Identifier" && sc.paramNames.has(init.name)) ||
      (init.type === "LogicalExpression" && init.left.type === "Identifier" && sc.paramNames.has(init.left.name))) {
    sc.paramNames.add(name); return;
  }
  const pk = paramOf(init, sc);
  if (pk) { sc.paramVars.set(name, pk); noteParam(sc, pk); return; }
  const loc = locatorOf(init, sc);
  if (loc) { sc.elems.set(name, loc); return; }
  if (/Function/.test(init.type)) { sc.helpers.set(name, init); return; }
  expr(init, sc, depth);
}

// A drover locator for an element-producing expression, or null.
function locatorOf(n, sc) {
  n = unwrap(n);
  if (n.type === "Identifier" && sc.elems.has(n.name)) return sc.elems.get(n.name);
  if (n.type === "CallExpression" && n.callee.type === "MemberExpression") {
    const m = n.callee.property.name;
    const a0 = n.arguments[0];
    if ((m === "querySelector" || m === "closest") && isStr(a0)) {
      const base = n.callee.object.type === "Identifier" && sc.elems.has(n.callee.object.name) ? sc.elems.get(n.callee.object.name) : null;
      if (base && m === "querySelector") return { sel: descend(base.sel, a0.value), ...(base.text ? { text: base.text } : {}) };
      return { sel: a0.value };
    }
    if (m === "getElementById" && isStr(a0)) return { sel: "#" + cssId(a0.value) };
    if (m === "getElementsByName" && isStr(a0)) return { sel: `[name="${a0.value}"]` };
    // [...document.querySelectorAll(sel)].find(e => /re/.test(e.textContent) | e.textContent.includes('x') | e.textContent.trim() === 'x')
    if (m === "find" || m === "filter") {
      const sel = qsaSel(n.callee.object);
      const text = textPred(a0);
      if (sel && text) return { sel, text };
      if (sel) return { sel };
    }
  }
  if (n.type === "MemberExpression" && n.computed && n.property.type === "Literal") {   // querySelectorAll(sel)[0]
    const sel = qsaSel(n.object);
    if (sel) return { sel, nth: n.property.value };
  }
  return null;
}
// "a, b" inside "c, d" is every pairing -- a plain concatenation would bind only the last
function descend(parent, child) {
  const split = x => x.split(/,(?![^\[\(]*[\]\)])/).map(t => t.trim()).filter(Boolean);
  return split(parent).flatMap(p => split(child).map(c => `${p} ${c}`)).join(", ");
}
function qsaSel(n) {
  n = unwrap(n);
  if (n.type === "ArrayExpression" && n.elements[0]?.type === "SpreadElement") n = n.elements[0].argument;
  if (n.type === "CallExpression" && n.callee.type === "MemberExpression" && n.callee.object?.name === "Array" && n.callee.property.name === "from") n = n.arguments[0];
  if (n?.type === "CallExpression" && n.callee.type === "MemberExpression" && n.callee.property.name === "querySelectorAll" && isStr(n.arguments[0]))
    return n.arguments[0].value;
  return null;
}
function textPred(f) {
  if (!f || !/Function/.test(f.type)) return null;
  let text = null;
  walk.simple(f.body.type === "BlockStatement" ? f.body : { type: "ExpressionStatement", expression: f.body }, {
    Literal(l) { if (!text && l.regex) text = l.regex.pattern; },
    CallExpression(c) {
      if (!text && c.callee.type === "MemberExpression" && /^(includes|startsWith|endsWith)$/.test(c.callee.property.name) && isStr(c.arguments[0])) text = escapeRe(c.arguments[0].value);
    },
    BinaryExpression(b) { if (!text && /^===?$/.test(b.operator) && isStr(b.right)) text = "^" + escapeRe(b.right.value) + "$"; },
  });
  return text;
}

// ----------------------------------------------------------- expressions ---
function expr(e, sc, depth) {
  e = unwrap(e);
  if (!e) return;
  if (e.type === "SequenceExpression") return e.expressions.forEach(x => expr(x, sc, depth));
  if (e.type === "AssignmentExpression") return assign(e, sc);
  if (e.type === "CallExpression") return call(e, sc, depth);
  if (e.type === "LogicalExpression" || e.type === "ConditionalExpression") {
    const n = sc.out.steps.length;
    expr(e.type === "ConditionalExpression" ? e.consequent : e.right, sc, depth);
    if (sc.out.steps.slice(n).some(isAct)) flag(sc, e, "branch", "short-circuit/ternary: converted along the true side");
    return;
  }
  // return new Promise((resolve) => { ...the real body... })
  if (e.type === "NewExpression" && e.callee.name === "Promise" && /Function/.test(e.arguments[0]?.type)) {
    const f = e.arguments[0];
    if (f.body.type === "BlockStatement") walkBlock(f.body.body, sc, depth + 1); else expr(f.body, sc, depth + 1);
  }
}

function assign(e, sc) {
  const L = e.left;
  if (L.type === "Identifier") {
    const loc = locatorOf(e.right, sc);
    if (loc) { sc.elems.set(L.name, loc); return; }
    return expr(e.right, sc, 0);
  }
  // location.href = url / window.location = url / location = url
  if (isLocation(L)) return nav(e.right, sc, e);
  if (L.type === "MemberExpression") {
    const prop = L.property.name ?? L.property.value;
    const loc = locatorOf(L.object, sc);
    if (loc && (prop === "value" || prop === "textContent" || prop === "innerText")) {
      // `el.value += text[i]` one char at a time (a scripted "typing" loop) is one human type of the whole text
      if (e.operator === "+=") { if (sc.typed?.has(JSON.stringify(loc))) return; (sc.typed ??= new Set()).add(JSON.stringify(loc)); }
      return typeInto(loc, e.right, sc, e);
    }
    if (loc && prop === "checked") { push(sc, { do: "click", ...loc }, e, "check"); return; }
    if (loc && prop === "selectedIndex") return flag(sc, e, "write-select-index", "selectedIndex set by script: pick the option by its text instead");
    if (/^(cookie)$/.test(prop) || (L.object.type === "Identifier" && /Storage$/.test(L.object.name)))
      return flag(sc, e, "write-storage", "cookie/storage written by script -- no human equivalent");
    if (loc) return flag(sc, e, "write-dom", `script sets .${prop} on an element -- no human equivalent`);
  }
}

function call(c, sc, depth) {
  const cal = c.callee;
  // ---- routine ctx.* ----
  if (sc.ctx && cal.type === "MemberExpression" && cal.object.type === "Identifier" && cal.object.name === sc.ctx) return ctxCall(cal.property.name, c, sc, depth);
  // ---- waits ----
  const ms = sleepMs(c);
  if (cal.type === "Identifier" && cal.name === "setTimeout" && c.arguments[0] && c.arguments[0].type !== "Identifier" || (cal.name === "setTimeout" && sc.helpers.has(c.arguments[0]?.name))) {
    if (ms) push(sc, { do: "wait", seconds: +(ms / 1000).toFixed(2) }, c);
    const cb = c.arguments[0];
    if (cb.type === "Identifier") return call({ ...c, callee: cb, arguments: [] }, sc, depth);
    if (/Function/.test(cb.type)) { if (cb.body.type === "BlockStatement") walkBlock(cb.body.body, sc, depth + 1); else expr(cb.body, sc, depth + 1); }
    return;
  }
  if (ms != null) { push(sc, { do: "wait", seconds: +(ms / 1000).toFixed(2) }, c); return; }
  // ---- network writes ----
  if (cal.type === "Identifier" && cal.name === "fetch") return fetchCall(c, sc);
  if (cal.type === "MemberExpression") {
    const m = cal.property.name;
    const obj = cal.object;
    if (m === "sendBeacon") return flag(sc, c, "write-network", "navigator.sendBeacon -- no human equivalent");
    if (m === "send" && /xhr|request/i.test(src(sc, obj))) return flag(sc, c, "write-network", "XMLHttpRequest.send -- review: a POST has no human equivalent");
    if (isLocation(obj) && /^(assign|replace)$/.test(m)) return nav(c.arguments[0], sc, c);
    if (obj.type === "Identifier" && obj.name === "history" && m === "back") { push(sc, { do: "press", key: "alt+Left" }, c); return; }
    if (/^(setItem|removeItem|clear)$/.test(m) && /Storage/.test(src(sc, obj))) return flag(sc, c, "write-storage", "storage written by script -- no human equivalent");
    // native setter: Object.getOwnPropertyDescriptor(...,'value').set.call(el, v)
    if (m === "call" && obj.type === "MemberExpression" && obj.property.name === "set") {
      const loc = locatorOf(c.arguments[0], sc);
      if (loc) return typeInto(loc, c.arguments[1], sc, c);
    }
    const loc = locatorOf(obj, sc);
    if (loc) {
      if (CLICKISH.has(m)) { push(sc, { do: "click", ...loc }, c, "click"); return; }
      if (m === "focus") { push(sc, { do: "focus", ...loc }, c, "focus"); return; }
      if (m === "submit" || m === "requestSubmit") { push(sc, { do: "press", key: "Return", ...loc }, c, "submit"); flag(sc, c, "submit", "form.submit() mapped to Return in the form -- confirm the page submits on Enter"); return; }
      if (m === "scrollIntoView") return;       // drover reaches by human scroll on its own
      if (m === "dispatchEvent") return dispatch(loc, c.arguments[0], sc, c);
      if (/^(blur|select)$/.test(m)) return;
    }
    // [..].forEach(e => e.click()) and friends: convert the callback body once
    if (/^(forEach|map)$/.test(m) && /Function/.test(c.arguments[0]?.type)) {
      const sel = qsaSel(obj);
      if (sel) {
        flag(sc, c, "loop", `${m} over "${sel}": converted for ONE element`);
        const f = c.arguments[0];
        const inner = { ...sc, elems: new Map(sc.elems) };
        if (f.params[0]?.type === "Identifier") inner.elems.set(f.params[0].name, { sel });
        if (f.body.type === "BlockStatement") walkBlock(f.body.body, inner, depth + 1); else expr(f.body, inner, depth + 1);
        return;
      }
    }
  }
  // ---- local helper functions: inline once ----
  if (cal.type === "Identifier" && sc.helpers.has(cal.name)) {
    const h = sc.helpers.get(cal.name);
    const wait = waitHelper(cal.name, c, sc);
    if (wait) { push(sc, wait, c); return; }
    if (!sc.inlined.has(cal.name) && depth < 6) {
      sc.inlined.add(cal.name);
      const inner = { ...sc, elems: new Map(sc.elems) };
      h.params.forEach((p, i) => {
        const loc = c.arguments[i] && locatorOf(c.arguments[i], sc);
        if (p.type === "Identifier" && loc) inner.elems.set(p.name, loc);
        if (p.type === "Identifier" && isStr(c.arguments[i])) inner.elems.set(p.name + "$sel", { sel: c.arguments[i].value });
      });
      if (h.body.type === "BlockStatement") walkBlock(h.body.body, inner, depth + 1); else expr(h.body, inner, depth + 1);
      sc.inlined.delete(cal.name);
    }
    return;
  }
  if (cal.type === "Identifier") {
    const wait = waitHelper(cal.name, c, sc);
    if (wait) { push(sc, wait, c); return; }
  }
  // await/then chains and arguments may hide calls: descend into function args
  for (const a of c.arguments) if (/Function/.test(a.type)) {
    if (a.body.type === "BlockStatement") walkBlock(a.body.body, sc, depth + 1); else expr(a.body, sc, depth + 1);
  }
}

function ctxCall(m, c, sc, depth) {
  const a = c.arguments;
  switch (m) {
    case "navigate": return nav(a[0], sc, c);
    case "wait": { const ms = num(a[0]); push(sc, { do: "wait", seconds: ms != null ? ms / 1000 : 1 }, c); return; }
    case "waitForUrl": push(sc, { do: "waiturl", ...(isStr(a[0]) ? { contains: a[0].value } : a[0]?.regex ? { match: a[0].regex.pattern } : {}) }, c); return;
    case "realisticClick":
      push(sc, { do: "clickxy", rectjs: "[0,0,innerWidth,innerHeight,devicePixelRatio]", ox: num(a[0]) ?? `{{x}}`, oyf: num(a[1]) != null ? `${num(a[1])}/innerHeight` : `{{y}}` }, c, "click");
      flag(sc, c, "coords", "realisticClick(x,y) uses viewport coordinates measured in the old browser -- re-aim at a selector when you can");
      return;
    case "realisticMouseMove": return;
    case "realisticType": return typeFocused(a[0], sc, c);
    case "pressKey": push(sc, { do: "press", key: isStr(a[0]) ? keyName(a[0].value) : "{{key}}" }, c, "key"); return;
    case "scroll": { const y = num(a[0]); push(sc, { do: "scroll", notches: y != null ? -Math.max(1, Math.round(Math.abs(y) / 100)) * Math.sign(y || 1) : -3 }, c); return; }
    case "screenshot": push(sc, { do: "shot", path: "/out/step.png" }, c); return;
    case "evaluate": {
      const f = a[0];
      if (f && /Function/.test(f.type)) {
        const inner = { ...sc, ctx: null, elems: new Map(sc.elems), paramNames: new Set(sc.paramNames) };
        // evaluate(fn, [args]) -- bind array args to the fn's params
        if (a[1]?.type === "ArrayExpression") f.params.forEach((p, i) => {
          const pk = paramOf(a[1].elements[i], sc);
          if (p.type === "Identifier" && pk) { inner.paramVars = new Map(sc.paramVars); inner.paramVars.set(p.name, pk); }
        });
        const before = sc.out.steps.length;
        if (f.body.type === "BlockStatement") walkBlock(f.body.body, inner, depth + 1); else readTail(f.body, inner, depth + 1);
        if (sc.out.steps.length === before) readStep(f, sc, c);   // a pure read: keep it programmatic
      } else if (isStr(f)) readStep(f, sc, c);
      return;
    }
    case "getVisibleText": push(sc, { do: "read", sel: isStr(a[0]?.properties?.find?.(p => p.key.name === "selector")?.value) ? a[0].properties.find(p => p.key.name === "selector").value.value : "body", as: "text" }, c, "read"); return;
    case "executeMacro": flag(sc, c, "nested-macro", `calls macro ${isStr(a[0]) ? a[0].value : "?"} -- convert it separately and splice its steps here`); return;
    case "setFileInput": flag(sc, c, "write-file", "file upload has no drover step yet"); return;
    case "bringToFront": case "observeNavigations": case "searchHistory": case "captureNewTab": return;
    default: flag(sc, c, "unknown-ctx", `ctx.${m} has no drover mapping`);
  }
}

function dispatch(loc, ev, sc, node) {
  ev = unwrap(ev);
  if (ev?.type === "NewExpression") {
    const type = isStr(ev.arguments[0]) ? ev.arguments[0].value : "";
    const ctor = ev.callee.name || "";
    if (/^(click|mousedown|mouseup|pointerdown|pointerup)$/.test(type)) {
      if (!/^(mouseup|pointerup|pointerdown)$/.test(type)) push(sc, { do: "click", ...loc }, node, "click");
      return;
    }
    if (/^key(down|press|up)$/.test(type)) {
      const keyProp = ev.arguments[1]?.properties?.find(p => p.key.name === "key");
      if (type === "keydown") push(sc, { do: "press", key: isStr(keyProp?.value) ? keyName(keyProp.value.value) : "Return", ...loc }, node, "key");
      return;
    }
    if (/^(input|change|blur|focus)$/.test(type)) return;   // a real keystroke fires these itself
    flag(sc, node, "write-event", `dispatches synthetic '${type}' (${ctor}) -- no human equivalent`);
  }
}

function fetchCall(c, sc) {
  const opts = c.arguments[1];
  const method = opts?.properties?.find(p => (p.key.name ?? p.key.value) === "method");
  const mv = isStr(method?.value) ? method.value.value.toUpperCase() : (method ? "?" : "GET");
  if (mv === "GET" || mv === "HEAD") { sc.out.reads++; return; }    // programmatic read: allowed
  flag(sc, c, "write-network", `fetch ${mv} -- an API write has no human equivalent; drive the page's own form instead`);
}

function nav(urlNode, sc, node) {
  const pk = paramOf(urlNode, sc);
  const url = isStr(urlNode) ? urlNode.value : pk ? `{{${pk}}}` : tmpl(urlNode, sc);
  if (pk) noteParam(sc, pk);
  push(sc, { do: "nav", url }, node, "nav");
}

function typeInto(loc, valNode, sc, node) {
  push(sc, { do: "click", ...loc }, node, "type");
  const v = valueOf(valNode, sc);
  if (v == null) { flag(sc, node, "value-expr", "value is computed at run time -- supply it as {{value}}"); push(sc, { do: "type", ...loc, text: "{{value}}" }, node); return; }
  if (v === "") return;   // clearing a field: the click + a fresh type is the human path
  push(sc, { do: "type", ...loc, ...v }, node);
}
function typeFocused(valNode, sc, node) {
  const v = valueOf(valNode, sc);
  push(sc, { do: "type", ...(v ?? { text: "{{value}}" }) }, node, "type");
  if (v?.env) flag(sc, node, "secret-needs-sel", "a secret is typed with no selector -- drover refuses that; add the field's sel");
}
// -> {text} | {env} | "" | null
function valueOf(n, sc) {
  n = unwrap(n);
  if (!n) return null;
  if (isStr(n)) return n.value === "" ? "" : { text: n.value };
  if (n.type === "TemplateLiteral") return { text: tmpl(n, sc) };
  const pk = paramOf(n, sc) ?? (n.type === "MemberExpression" && n.computed ? paramOf(n.object, sc) : null);
  if (pk) { noteParam(sc, pk); return sc.out.params[pk].env ? { env: sc.out.params[pk].env } : { text: `{{${pk}}}` }; }
  if (n.type === "Literal") return { text: String(n.value) };
  return null;
}
function tmpl(n, sc) {
  n = unwrap(n);
  if (isStr(n)) return n.value;
  if (n.type === "TemplateLiteral") return n.quasis.map((q, i) => q.value.cooked + (n.expressions[i] ? `{{${paramOf(n.expressions[i], sc) ?? "expr"}}}` : "")).join("");
  if (n.type === "BinaryExpression" && n.operator === "+") return tmpl(n.left, sc) + tmpl(n.right, sc);
  const pk = paramOf(n, sc);
  return pk ? `{{${pk}}}` : "{{expr}}";
}

// The macro's return value: a READ. Kept programmatic as one read-only eval.
function readTail(arg, sc, depth) {
  arg = unwrap(arg);
  if (arg.type === "NewExpression") return expr(arg, sc, depth);
  // a tail that reads locals cannot run on its own -- name it, don't fake it
  const locals = [];
  const declared = new Set();
  walk.simple(sc.root, { VariableDeclarator(d) { if (d.id.type === "Identifier") declared.add(d.id.name); } });
  walk.simple(arg, { Identifier(i) { if (declared.has(i.name)) locals.push(i.name); } });
  if (locals.length) {
    flag(sc, arg, "read-tail-locals", `return value uses values computed earlier (${[...new Set(locals)].slice(0, 4).join(", ")}) -- read them with sense/eval in the live run`);
    return;
  }
  if (arg.type === "CallExpression") { const n = sc.out.steps.length; call(arg, sc, depth); if (sc.out.steps.length > n) return; }
  if (arg.type === "Identifier" || arg.type === "Literal") return;
  readStep(arg, sc, arg);
}
function readStep(n, sc, at) {
  const js = typeof n === "object" && n.type !== "Literal" ? `(${src(sc, n)})` : (n.value ?? "");
  const body = /Function/.test(n.type) ? `(${src(sc, n)})()` : js;
  if (/\bfetch\s*\(|\.value\s*=[^=]|\.click\s*\(|dispatchEvent|\.submit\s*\(/.test(body)) {
    flag(sc, at, "write-in-read", "the returned expression also writes -- split it before keeping it as a read");
    return;
  }
  sc.out.reads++;
  push(sc, { do: "eval", js: body, as: "result" }, at);
}

// ---------------------------------------------------------------- waits ----
function sleepMs(c) {
  // new Promise(r => setTimeout(r, N))   (as await argument, unwrapped by caller)
  if (c.callee.type === "Identifier" && c.callee.name === "setTimeout") return num(c.arguments[1]);
  if (c.callee.type === "Identifier" && /^(sleep|delay|wait|pause)$/i.test(c.callee.name) && num(c.arguments[0]) != null) return num(c.arguments[0]);
  return null;
}
function waitHelper(name, c, sc) {
  if (!/wait|until|poll/i.test(name)) return null;
  const a0 = c.arguments[0];
  if (isStr(a0)) return { do: "waitfor", sel: a0.value };
  const loc = a0 && locatorOf(a0, sc);
  if (loc) return { do: "waitfor", ...loc };
  if (a0 && /Function/.test(a0.type)) {
    // waitFor(() => document.querySelector(sel))
    let sel = null;
    walk.simple(a0.body.type === "BlockStatement" ? a0.body : { type: "ExpressionStatement", expression: a0.body }, {
      CallExpression(x) { if (!sel && x.callee.type === "MemberExpression" && /^querySelector/.test(x.callee.property.name) && isStr(x.arguments[0])) sel = x.arguments[0].value; },
    });
    if (sel) return { do: "waitfor", sel };
  }
  const ms = num(a0);
  if (ms != null) return { do: "wait", seconds: ms / 1000 };
  return null;
}
function isPollLoop(s, sc) {
  // while (!document.querySelector(sel)) await sleep(..)  ->  waitfor sel
  const t = s.test && unwrap(s.test);
  if (s.type === "WhileStatement" && t?.type === "UnaryExpression" && t.operator === "!") {
    const loc = locatorOf(t.argument, sc);
    if (loc) { push(sc, { do: "waitfor", ...loc }, s); return true; }
  }
  return false;
}

// --------------------------------------------------------------- helpers ---
// `if (!el) return {error}` / `throw`: a guard, not a path -- the live act reports it itself
function isGuard(n) {
  const body = n.type === "BlockStatement" ? n.body : [n];
  return body.length > 0 && body.every(x => x.type === "ReturnStatement" || x.type === "ThrowStatement" ||
    (x.type === "ExpressionStatement" && /console\.|resolve\(|reject\(/.test(x.expression.type === "CallExpression" ? (x.expression.callee.object?.name === "console" ? "console." : (x.expression.callee.name || "") + "(") : "")))
    && body.some(x => x.type !== "ExpressionStatement" || /resolve|reject/.test(x.expression.callee?.name || ""));
}
const isAct = st => !/^(wait|waitfor|eval|read|shot)$/.test(st.do);
function containsAct(node, sc) {
  const probe = { ...sc, out: { steps: [], flags: [], params: {}, reads: 0, writes: 0 }, elems: new Map(sc.elems) };
  walkStmt(node, probe, 9);
  return probe.out.steps.some(isAct);
}
function push(sc, step, node, kind) {
  if (kind && kind !== "read") sc.out.writes += kind === "nav" || kind === "click" || kind === "type" || kind === "key" || kind === "check" || kind === "submit" || kind === "focus" ? 1 : 0;
  step._line = node?.loc?.start?.line;
  sc.out.steps.push(step);
}
function flag(sc, node, kind, note) {
  const line = node?.loc?.start?.line ?? 0;
  const code = sc.src.split("\n")[Math.max(0, line - 1)]?.trim().slice(0, 160);
  sc.out.flags.push({ line, kind, note, code });
}
function unwrap(n) {
  while (n && (n.type === "AwaitExpression" || n.type === "ParenthesizedExpression" || n.type === "ChainExpression" || n.type === "TSNonNullExpression"))
    n = n.argument ?? n.expression;
  // new Promise(r => setTimeout(r, N)) -> the setTimeout call
  if (n?.type === "NewExpression" && n.callee.name === "Promise" && /Function/.test(n.arguments[0]?.type)) {
    const b = n.arguments[0].body;
    const inner = b.type === "BlockStatement" ? b.body[0]?.expression : b;
    if (inner?.type === "CallExpression" && inner.callee.name === "setTimeout") return inner;
  }
  return n;
}
function isLocation(n) {
  return (n.type === "Identifier" && n.name === "location") ||
    (n.type === "MemberExpression" && !n.computed && (
      (n.object.type === "Identifier" && n.object.name === "location" && n.property.name === "href") ||
      (n.object.type === "Identifier" && /^(window|document)$/.test(n.object.name) && n.property.name === "location") ||
      (n.object.type === "MemberExpression" && isLocation(n.object) && n.property.name === "href")));
}
const isStr = n => n && n.type === "Literal" && typeof n.value === "string";
const num = n => (n && n.type === "Literal" && typeof n.value === "number" ? n.value : null);
const src = (sc, n) => sc.src.slice(n.start - 1, n.end - 1);   // -1: the wrapping "("
const escapeRe = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const cssId = s => (/^[A-Za-z_][\w-]*$/.test(s) ? s : CSS_escape(s));
const CSS_escape = s => s.replace(/([^\w-])/g, "\\$1");
const keyName = k => ({ Enter: "Return", " ": "space", ArrowDown: "Down", ArrowUp: "Up", ArrowLeft: "Left", ArrowRight: "Right", Esc: "Escape" }[k] ?? k);

if (import.meta.url === `file://${process.argv[1]}`) {
  const m = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
  process.stdout.write(JSON.stringify(convert(m.macro ?? m), null, 1) + "\n");
}
