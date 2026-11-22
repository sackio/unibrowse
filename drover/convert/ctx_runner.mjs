// Runs ONE routine macro (ctx.*) and turns every ctx call into a JSON line on
// stdout, answered by a JSON line on stdin (flows/bridge.py). No network, no
// browser here: the page work happens in drover.
import readline from "node:readline";
import { bridge, parseMacro } from "./bridge.mjs";

const rl = readline.createInterface({ input: process.stdin });
const lines = rl[Symbol.asyncIterator]();
const next = async () => JSON.parse((await lines.next()).value);
let chain = Promise.resolve();
const call = m => (chain = chain.catch(() => {}).then(async () => {
  process.stdout.write(JSON.stringify(m) + "\n");
  const r = await next();
  if (!r.ok) throw Object.assign(new Error(r.error), { code: "tool-error" });
  return r.value;
}));
const unsupported = n => async () => { throw new Error("NO_HUMAN: ctx." + n); };
const job = await next();
const ctx = {
  navigate: url => call({ op: "navigate", url }),
  async evaluate(f, args) {
    const isF = typeof f === "function";
    if (!isF) { try { parseMacro(f); } catch { try { return await call({ op: "evaluate", js: bridge(`async () => (${f.trim().replace(/;+$/, "")})`).js, args: [] }); } catch (e) { if (!/Unexpected token/.test(e.message)) throw e; return call({ op: "evaluate", js: bridge(`async () => {${f}}`).js, args: [] }); } }
      return call({ op: "evaluate", js: bridge(f).js, args: [] }); }
    return call({ op: "evaluate", js: bridge(f.toString()).js, args: args ?? [] });
  },
  realisticClick: (x, y) => call({ op: "click", x, y }),
  realisticMouseMove: async () => {},
  realisticType: (text, o = {}) => call({ op: "type", text: String(text), enter: !!o.pressEnter }),
  pressKey: key => call({ op: "key", key }),
  wait: ms => new Promise(r => setTimeout(r, Math.max(0, ms))),
  async waitForUrl(p, o = {}) {
    const end = Date.now() + (o.timeoutMs ?? 15000);
    while (Date.now() < end) {
      const href = await call({ op: "url" });
      if (p instanceof RegExp ? p.test(href) : href?.includes(p)) return href;
      await new Promise(r => setTimeout(r, o.pollMs ?? 250));
    }
    throw Object.assign(new Error(`ctx.waitForUrl(${p}) timed out`), { code: "wait-timeout" });
  },
  screenshot: () => call({ op: "shot" }),
  getVisibleText: (o = {}) => call({ op: "text", sel: o.selector }),
  bringToFront: async () => {},
  scroll: y => call({ op: "scroll", y }),
  setFileInput: (sel, paths) => call({ op: "file", sel, paths }),
  executeMacro: (id, params) => call({ op: "macro", id, params: params ?? {} }),
  switchTab: async () => {},                      // drover drives the newest tab on its own
  async captureNewTab(action) { const before = await call({ op: "url" }); await action(); for (let i = 0; i < 40; i++) { await new Promise(r => setTimeout(r, 250)); if (await call({ op: "url" }) !== before) break; } return "current"; },
  async observeNavigations(o) {
    const re = o.pattern instanceof RegExp ? o.pattern : new RegExp(o.pattern);
    return { subscriptionId: "poll", dispose: async () => {}, async first(f = {}) {
      const end = Date.now() + (f.timeoutMs ?? 15000);
      while (Date.now() < end) { const href = await call({ op: "url" }); if (re.test(href)) return { url: href, timestamp: Date.now() }; await new Promise(r => setTimeout(r, 100)); }
      throw Object.assign(new Error("observeNavigations timed out"), { code: "wait-timeout" });
    } };
  },
  searchHistory: unsupported("searchHistory"),
};
let out;
try {
  const f = (0, eval)(`(${job.code.trim().replace(/;+\s*$/, "")})`);
  const v = await f(job.params ?? {}, ctx);
  out = { op: "result", value: v === undefined ? null : v };
} catch (e) { out = { op: "result", error: String(e?.message ?? e) }; }
await chain.catch(() => {});
process.stdout.write(JSON.stringify(out) + "\n");
process.exit(0);
