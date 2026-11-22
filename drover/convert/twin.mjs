// Decide how a macro's human-mode twin runs, and its status.
import { bridge, parseMacro } from "./bridge.mjs";
import * as acorn from "acorn";

// A POST that only READS (a query sent as POST). Reviewed by hand, one line each.
const READ_POST = new Set([
  "doordash.com/dd_retail_search", "doordash.com/dd_order_history",
  "groups.google.com/search-archives", "groups.google.com/get-thread",
  "fidelity.com/fetch_full_portfolio_api", "apps.das.nh.gov/nh-das-open-bids",
]);
// State the page itself holds in JS: not visible from the isolated world.
const PAGE_STATE = /window\.(__APOLLO_STATE__|__NEXT_DATA__|__INITIAL_STATE__|__PRELOADED_STATE__|ytInitialData)\b/;
const BLOCK = /^(write-|amazon-fetch|needs-page-world|async-escape|parse-error|not-a-function|unknown-ctx)/;

export function twin(m, r) {
  const line = { status: r.status, flags: r.flags };
  const code = m.code || "", key = `${m.site}/${m.name}`;
  let br, flags = [];
  try {
    if (m.kind === "routine") {
      const { fn } = parseMacro(code);
      const used = new Set([...code.matchAll(/ctx\.(\w+)/g)].map(x => x[1]));
      if (used.has("searchHistory")) flags.push({ line: 0, kind: "unknown-ctx", note: "ctx.searchHistory: drover keeps no searchable history API" });
      // code handed to ctx.evaluate is bridged at run time; check it bridges now
      (function visit(n) {
        if (!n || typeof n.type !== "string") return;
        if (n.type === "CallExpression" && n.callee.type === "MemberExpression" && n.callee.property.name === "evaluate" && /Function/.test(n.arguments[0]?.type || "")) {
          const f = n.arguments[0], b = bridge(`(${code.trim().replace(/;+\s*$/, "")})`.slice(f.start, f.end));
          for (const x of b.flags) flags.push({ ...x, line: f.loc.start.line });
        }
        for (const k of Object.keys(n)) { const v = n[k]; if (Array.isArray(v)) v.forEach(visit); else if (v && typeof v === "object") visit(v); }
      })(fn);
      br = { kind: "routine", code };
    } else {
      const readPost = READ_POST.has(key);
      const b = bridge(code);
      flags = b.flags.filter(f => !(readPost && f.kind === "write-network"));
      if (/(^|\.)amazon\./.test(m.site || "") && /\bfetch\s*\(/.test(code)) flags.push({ line: 0, kind: "amazon-fetch", note: "fetches Amazon data in code instead of opening the page (amazon-shop rule); refused at run time" });
      const pure = !b.writes && !flags.length && !/\bfetch\s*\(|setTimeout\([^)]*\.click|XMLHttpRequest/.test(code);
      if (pure) { const p = parseMacro(code); br = { kind: "read", js: p.text.slice(p.fn.start, p.fn.end), ...(PAGE_STATE.test(code) ? { world: "main" } : {}) }; }
      else {
        br = { kind: "page", js: b.js, ...(readPost ? { readPost: true } : {}) };
        if (PAGE_STATE.test(code)) flags.push({ line: 0, kind: "needs-page-world", note: "reads the page's own JS state and also writes" });
      }
    }
  } catch (e) {
    flags.push({ line: e.loc?.line ?? 0, kind: e.kind || "parse-error", note: String(e.message) });
  }
  const bad = flags.some(f => BLOCK.test(f.kind));
  return { ...r, converter: "macro2drover 1 + bridge 1",
    status: !br ? "failed" : bad ? "partial" : flags.length ? "review" : "clean",
    flags, linear: line, ...(br ? { bridge: br } : {}) };
}
