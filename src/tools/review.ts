import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { zodToJsonSchema } from "zod-to-json-schema";

import { RequestReviewTool } from "@/types/tool-schemas";
import { jsonResponse, errorResponse } from "@/utils/response-helpers";
import { sendBrokerMessage } from "@/utils/atc-publish";
import { fetchDestinations } from "./send-to-agent";
import { decodePng, encodePng, halve, stack, type Rgba } from "@/utils/png";
import { REVIEW_OVERLAY_JS } from "./review-overlay";
import { maybeIsolatedPhoneTab } from "./phone-solve";

import type { Tool } from "./tool";

/**
 * ⭐ SLIPWAY REVIEW MODE. Ben, #unibrowse 2026-12-14 13:37Z (ts 1797255453.782909): "build an
 * annotation mode in slipway, lets me draw on a page and add common marks / notes for site
 * issues and sends back details to a requesting seat".
 *
 * A seat calls browser_request_review → the page opens on the phone with a review bar
 * (draw · overflow · spacing · color · align · comment · undo · Send) → Ben is notified →
 * a server-side watcher polls the page every few seconds → on Send it captures the full page
 * WITH the marks drawn, writes PNG + JSON under the bind-mounted fetched dir, and DMs the seat
 * a `[slipway-review]` message listing every mark (type, comment, selector, rect, viewport).
 *
 * No APK change: the bar is page JS injected with browser_evaluate, re-injected after any
 * navigation with the marks the server already holds. ⚠️ The watcher lives in this process —
 * an mcp-server restart mid-review drops it; call again with `collect:true` on the same tab to
 * pick the marks up from the page (they survive in the page until it navigates).
 */

const POLL_MS = 3000;
const DEFAULT_MINUTES = 180;
const FETCHED_CONTAINER = process.env.UNIBROWSE_FETCHED_CONTAINER || "/app/fetched";
const FETCHED_HOST = process.env.UNIBROWSE_FETCHED_HOST || "/mnt/nas/data/files/unibrowse-fetched";
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

type Route = { extensionId: string; tabTarget: number | string };
interface Review {
  id: string; seat: string; request: string; route: Route; isolated: boolean;
  marks: Map<string, any[]>; titles: Map<string, string>;
  deadline: number; failures: number; timer?: NodeJS.Timeout; busy: boolean; finished: boolean;
  /** Set when Ben started the review himself: Send shows this seat/thread picker. */
  pick?: { id: string; label: string }[];
  /** Requesting seat asked for a full-page capture; otherwise one viewport shot after the marks. */
  fullPage?: boolean;
}
const reviews = new Map<string, Review>();

function unwrap(raw: any): any {
  let v = raw;
  for (const k of ["result", "value"]) if (v && typeof v === "object" && k in v) v = v[k];
  if (typeof v === "string") { try { return JSON.parse(v); } catch { return v; } }
  return v;
}
const evalIn = async (context: any, r: Route, expression: string) =>
  unwrap(await context.sendSocketMessage("browser_evaluate", { expression, tabTarget: r.tabTarget } as any, r));

async function inject(context: any, rv: Review): Promise<string> {
  const href = String(await evalIn(context, rv.route, "location.href"));
  const seed = { marks: rv.marks.get(href) ?? [], pick: rv.pick ?? null };
  return String(await evalIn(context, rv.route, `(${REVIEW_OVERLAY_JS})(${JSON.stringify(seed)})`));
}

/**
 * Capture the page top to bottom and stack the frames.
 * ⛔ NOT BY SCROLLING. An off-screen Slipway container does not repaint for a scroll, so every
 * frame came back showing the top of the page (measured 12-14 on en.wikipedia.org in c1: a
 * 5,408px "full page" that was the first screen twice). A style change DOES repaint, so the
 * page is shifted with a transform on <html> instead, and the old value is restored.
 */
async function capturePage(context: any, r: Route): Promise<{ png: Buffer; pxPerCss: number; w: number; h: number }> {
  await evalIn(context, r, "window.__pbReview&&__pbReview.capture(true)");
  const dims = await evalIn(context, r, "JSON.stringify({H:Math.max(document.documentElement.scrollHeight,document.body?document.body.scrollHeight:0),vh:(window.visualViewport||{}).height||innerHeight,vw:(window.visualViewport||{}).width||innerWidth,sx:scrollX,sy:scrollY,tf:document.documentElement.style.transform||''})");
  const slices: { img: Rgba; fromRow: number }[] = [];
  let covered = 0, k = 1;
  try {
    await evalIn(context, r, "window.scrollTo(0,0)");
    for (let i = 0; i < 40; i++) {
      const y = Math.round(Math.min(i * dims.vh, Math.max(0, dims.H - dims.vh)));
      await evalIn(context, r, `document.documentElement.style.transform='translateY(-${y}px)'`);
      await sleep(800);
      let shot: any = await context.sendSocketMessage("browser_screenshot", { tabTarget: r.tabTarget } as any, r);
      if (shot && typeof shot === "object") shot = shot.data ?? shot.base64 ?? shot.result;
      const img = decodePng(Buffer.from(String(shot), "base64"));
      k = img.width / dims.vw;
      slices.push({ img, fromRow: Math.max(0, Math.round((covered - y) * k)) });
      covered = y + img.height / k;
      if (covered >= dims.H - 2) break;
    }
  } finally {
    await evalIn(context, r, `document.documentElement.style.transform=${JSON.stringify(dims.tf)};window.scrollTo(${Math.round(dims.sx)},${Math.round(dims.sy)});window.__pbReview&&__pbReview.capture(false)`).catch(() => {});
  }
  let img = stack(slices);
  while (img.height > 12000 || img.width > 2400) { img = halve(img); k /= 2; }
  return { png: encodePng(img), pxPerCss: k, w: img.width, h: img.height };
}

/** One screenshot of what Ben is looking at now, review bar hidden, marks still drawn. */
async function captureViewport(context: any, r: Route): Promise<{ png: Buffer; pxPerCss: number; w: number; h: number; sx: number; sy: number }> {
  await evalIn(context, r, "window.__pbReview&&__pbReview.capture(true)");
  try {
    const d = await evalIn(context, r, "JSON.stringify({vw:(window.visualViewport||{}).width||innerWidth,sx:Math.round(scrollX+((window.visualViewport||{}).offsetLeft||0)),sy:Math.round(scrollY+((window.visualViewport||{}).offsetTop||0))})");
    await sleep(300);
    let shot: any = await context.sendSocketMessage("browser_screenshot", { tabTarget: r.tabTarget } as any, r);
    if (shot && typeof shot === "object") shot = shot.data ?? shot.base64 ?? shot.result;
    const png = Buffer.from(String(shot), "base64");
    const img = decodePng(png);
    return { png, pxPerCss: img.width / d.vw, w: img.width, h: img.height, sx: d.sx, sy: d.sy };
  } finally {
    await evalIn(context, r, "window.__pbReview&&__pbReview.capture(false)").catch(() => {});
  }
}

function fmtMark(m: any, i: number): string {
  const r = m.rect || {};
  const bits = [`${i + 1}. ${m.type}`, m.comment ? `"${m.comment}"` : "(no comment)",
    `\`${m.selector || "?"}\``, `rect ${r.x},${r.y} ${r.w}×${r.h}`];
  if (m.text) bits.push(`text "${String(m.text).slice(0, 60).replace(/\s+/g, " ")}"`);
  if (m.overflowing && (m.overflowing.x || m.overflowing.y)) bits.push(`overflowing ${m.overflowing.x ? "x" : ""}${m.overflowing.y ? "y" : ""}`);
  return bits.join(" · ");
}

async function finalize(context: any, rv: Review, why: "sent" | "timeout" | "lost" | "collect"): Promise<{ ok: boolean; content: string }> {
  rv.finished = true;
  if (rv.timer) clearInterval(rv.timer);
  reviews.delete(rv.id);
  const dirC = path.join(FETCHED_CONTAINER, "reviews", rv.id), dirH = path.join(FETCHED_HOST, "reviews", rv.id);
  fs.mkdirSync(dirC, { recursive: true });
  // ⛔ Marks go out FIRST. Ben, #business-heritage 12-14: Send must be quick; a full-page capture
  // of an infinite-scroll page (45f09849, 564×9449) held his marks back. The screenshot follows.
  let curUrl = "";
  if (why !== "lost") curUrl = String(await evalIn(context, rv.route, "location.href").catch(() => ""));
  const pages = [...rv.marks.entries()].filter(([, ms]) => ms.length);
  const all = pages.flatMap(([url, ms]) => ms.map((m) => ({ ...m, url })));
  fs.writeFileSync(path.join(dirC, "marks.json"), JSON.stringify({
    reviewId: rv.id, request: rv.request, seat: rv.seat, ended: why, at: new Date().toISOString(),
    route: rv.route, pages: pages.map(([url]) => ({ url, title: rv.titles.get(url) ?? "" })), marks: all,
  }, null, 2));
  const head = why === "sent" ? `Ben sent his review` : why === "collect" ? `Review collected on request`
    : why === "timeout" ? `Review timed out before Ben tapped Send` : `Review tab was lost before Ben tapped Send`;
  const lines = [`[slipway-review] ${head} — ${all.length} mark${all.length === 1 ? "" : "s"}. Request: ${rv.request}`];
  for (const [url, ms] of pages) {
    lines.push(`\n${url}${url !== curUrl && curUrl ? " (not the page in the screenshot)" : ""}`);
    ms.slice(0, 40).forEach((m, i) => lines.push(fmtMark(m, i)));
    if (ms.length > 40) lines.push(`… ${ms.length - 40} more in marks.json`);
  }
  const vp = all[0]?.viewport;
  if (vp) lines.push(`\nViewport (CSS px): ${vp.w}×${vp.h}, zoom ${Number(vp.scale).toFixed(2)}, dpr ${vp.dpr}, scrolled to ${Math.round(vp.scrollX)},${Math.round(vp.scrollY)} at the first mark. Rects are page CSS px.`);
  if (why !== "lost") lines.push(rv.fullPage ? `A full-page screenshot follows in a second DM.` : `A viewport screenshot (what Ben saw, marks drawn) follows in a second DM.`);
  lines.push(`All fields (styles, tap point, viewport per mark): ${path.join(dirH, "marks.json")}`);
  lines.push(rv.isolated
    ? `Close the phone container when done: browser_finish_phone_solve({containerExtensionId:"${rv.route.extensionId}", apply:false})`
    : `Close the phone tab when done: browser_close_tab({extensionId:"${rv.route.extensionId}", tabTarget:${JSON.stringify(rv.route.tabTarget)}})`);
  const content = lines.join("\n");
  const sent = await sendBrokerMessage({ to: rv.seat, from: "slipway", subject: `review: ${all.length} marks`, content });
  if (why !== "lost") {
    await evalIn(context, rv.route, `window.__pbReview&&__pbReview.done(${JSON.stringify(sent.ok ? "Sent ✓ to " + rv.seat : "Send failed")})`).catch(() => {});
    watchAfterSend(context, rv);
    void (async () => {
      let msg: string;
      try {
        if (rv.fullPage) {
          const cap = await capturePage(context, rv.route);
          fs.writeFileSync(path.join(dirC, "page.png"), cap.png);
          msg = `Full page ${cap.w}×${cap.h}px, ${cap.pxPerCss.toFixed(3)} px per CSS px (mark rect × that = image px): ${path.join(dirH, "page.png")}`;
        } else {
          const cap = await captureViewport(context, rv.route);
          fs.writeFileSync(path.join(dirC, "viewport.png"), cap.png);
          msg = `Viewport ${cap.w}×${cap.h}px at page scroll ${cap.sx},${cap.sy}, ${cap.pxPerCss.toFixed(3)} px per CSS px: image px = (mark rect − scroll) × that. ${path.join(dirH, "viewport.png")}`;
        }
      } catch (e) {
        msg = `Screenshot failed: ${(e as Error).message.slice(0, 160)}. The marks DM is complete without it.`;
      }
      await sendBrokerMessage({ to: rv.seat, from: "slipway", subject: `review ${rv.id}: screenshot`,
        content: `[slipway-review] screenshot for review ${rv.id} (${curUrl}): ${msg}` }).catch(() => {});
    })();
  }
  return { ok: sent.ok, content };
}

/**
 * After Send the bar offers "Keep reviewing" and "✕ Close" instead of a static "Sent" (Ben,
 * #unibrowse 2026-12-15 09:46 ET: "right now it just says sent and it stays that way").
 * Close ends it and closes the tab (or the isolated container); Keep reviewing clears the sent
 * marks and starts a new review on the same tab, sending to the same seat. Watched for 30 min.
 */
function watchAfterSend(context: any, rv: Review) {
  const until = Date.now() + 30 * 60_000;
  let fails = 0, busy = false;
  const t = setInterval(async () => {
    if (busy) return;
    busy = true;
    try {
      if (Date.now() > until) { clearInterval(t); return; }
      const st = await evalIn(context, rv.route, "window.__pbReview?__pbReview.state():null");
      fails = 0;
      if (!st || typeof st !== "object") { clearInterval(t); return; } // navigated away: nothing to act on
      if (st.after === "close") {
        clearInterval(t);
        if (rv.isolated) await context.sendSocketMessage("browser_close_container" as any, {} as any, { extensionId: rv.route.extensionId });
        else await context.sendSocketMessage("browser_close_tab" as any, { tabTarget: rv.route.tabTarget } as any, rv.route);
      } else if (st.after === "keep") {
        clearInterval(t);
        await evalIn(context, rv.route, `__pbReview.reset(${JSON.stringify(rv.seat)})`);
        await startReview(context, { route: rv.route, isolated: rv.isolated, seat: rv.seat, request: rv.request,
          notify: false, url: String(st.url || ""), fullPage: rv.fullPage });
      }
    } catch {
      if (++fails >= 20) clearInterval(t);
    } finally {
      busy = false;
    }
  }, 2000);
  t.unref?.();
}

async function poll(context: any, rv: Review) {
  if (rv.busy || rv.finished) return;
  rv.busy = true;
  try {
    if (Date.now() > rv.deadline) { await finalize(context, rv, "timeout"); return; }
    const st = await evalIn(context, rv.route, "window.__pbReview?__pbReview.state():null");
    rv.failures = 0;
    if (!st || typeof st !== "object") {
      const ready = await evalIn(context, rv.route, "document.readyState");
      if (ready !== "loading") await inject(context, rv);
      return;
    }
    rv.marks.set(st.url, st.marks || []);
    rv.titles.set(st.url, st.title || "");
    if (st.sent) {
      if (st.seat) { rv.seat = String(st.seat); rememberPick(rv.seat); }
      if (!rv.seat) return; // picker still open
      await finalize(context, rv, "sent");
    }
  } catch {
    if (++rv.failures >= 40) await finalize(context, rv, "lost"); // ~2 min unreachable
  } finally {
    rv.busy = false;
  }
}


const RECENT_FILE = path.join(FETCHED_CONTAINER, "reviews", "recent-seats.json");
function recentPicks(): string[] {
  try { return JSON.parse(fs.readFileSync(RECENT_FILE, "utf8")); } catch { return []; }
}
function rememberPick(seat: string) {
  try {
    const list = [seat, ...recentPicks().filter((s) => s !== seat)].slice(0, 30);
    fs.mkdirSync(path.dirname(RECENT_FILE), { recursive: true });
    fs.writeFileSync(RECENT_FILE, JSON.stringify(list));
  } catch { /* ordering only */ }
}
/** Seats and threads for Ben's picker: his recent picks first, then most recently active. */
async function pickerList(): Promise<{ id: string; label: string }[]> {
  const dests: any[] = await fetchDestinations().catch(() => []);
  const recent = recentPicks();
  const rank = (d: any) => { const i = recent.indexOf(d.id); return i >= 0 ? -1e15 + i : -(d.lastActivityMs ?? 0); };
  return dests
    .filter((d) => d && d.id && !/watch|sweep|stall|threshold|justify|promises/.test(d.id))
    .sort((a, b) => rank(a) - rank(b))
    .slice(0, 400)
    .map((d) => ({ id: d.id, label: d.kind === "thread" && d.label && d.label !== d.id ? `${d.label} (${d.id})` : d.id }));
}

/**
 * Put the review bar on an already-open phone tab and start watching it.
 * seat "" = Ben started it himself (Slipway's Annotate button / share sheet): Send asks him
 * which seat or thread gets the marks.
 */
export async function startReview(context: any, o: {
  route: Route; isolated: boolean; seat: string; request: string; notify: boolean; url?: string; timeoutMinutes?: number; fullPage?: boolean;
}): Promise<Review> {
  const rv: Review = { id: crypto.randomUUID().slice(0, 8), seat: o.seat, request: o.request, route: o.route, isolated: o.isolated,
    marks: new Map(), titles: new Map(), deadline: Date.now() + (o.timeoutMinutes ?? DEFAULT_MINUTES) * 60_000,
    failures: 0, busy: false, finished: false, fullPage: !!o.fullPage, pick: o.seat ? undefined : await pickerList() };
  let injected = "";
  for (let i = 0; i < 30 && !injected; i++) {
    try {
      const ready = await evalIn(context, o.route, "document.readyState");
      if (ready === "interactive" || ready === "complete") injected = await inject(context, rv);
    } catch { /* page still starting */ }
    if (!injected) await sleep(1000);
  }
  if (!injected) throw new Error("the page never became ready for the review bar (30s)");
  if (o.notify) {
    const host = (() => { try { return new URL(String(o.url ?? "")).host; } catch { return ""; } })();
    const ask = `Review${host ? " " + host : ""}: ${o.request} — mark issues with the bar at the bottom, then tap Send ✓ there [[from:${o.seat}]]`;
    await context.sendSocketMessage("browser_request_user_action", { request: ask, tabTarget: o.route.tabTarget } as any, o.route);
  }
  reviews.set(rv.id, rv);
  rv.timer = setInterval(() => { void poll(context, rv); }, POLL_MS);
  rv.timer.unref?.();
  return rv;
}

export const requestReview: Tool = {
  schema: {
    name: RequestReviewTool.shape.name.value,
    description: RequestReviewTool.shape.description.value,
    inputSchema: zodToJsonSchema(RequestReviewTool.shape.arguments),
  },
  handle: async (context, params): Promise<any> => {
    const { max_tokens } = params || {};
    try {
      const p = RequestReviewTool.shape.arguments.parse(params);
      const phone = p.phoneExtensionId ??
        context.listExtensions().find((c: any) => c.meta?.profileName === "slipway-phone")?.extensionId;

      // Collect now from a review whose watcher is gone (server restart) or when Ben tapped
      // the native Done bar instead of the review bar's Send.
      if (p.collect) {
        if (!p.extensionId || p.tabTarget == null) throw new Error("collect needs the review's extensionId and tabTarget (from the original response)");
        const route = { extensionId: p.extensionId, tabTarget: p.tabTarget };
        const existing = [...reviews.values()].find((r) => r.route.extensionId === route.extensionId && String(r.route.tabTarget) === String(route.tabTarget));
        const rv: Review = existing ?? { id: crypto.randomUUID().slice(0, 8), seat: p.agent, request: p.request, route,
          isolated: route.extensionId !== phone, marks: new Map(), titles: new Map(), deadline: 0, failures: 0, busy: false, finished: false, fullPage: !!p.fullPage };
        const st = await evalIn(context, route, "window.__pbReview?__pbReview.state():null");
        if (st && typeof st === "object") { rv.marks.set(st.url, st.marks || []); rv.titles.set(st.url, st.title || ""); }
        const out = await finalize(context, rv, "collect");
        return jsonResponse({ reviewId: rv.id, delivered: out.ok, dm: out.content }, true, max_tokens);
      }

      if (!phone || !context.getExtension(phone))
        throw new Error("Slipway (profile 'slipway-phone') is not connected — the phone is off, off the network, or the app is closed.");

      let route: Route, isolated: boolean;
      if (p.extensionId && p.tabTarget != null) {
        route = { extensionId: p.extensionId, tabTarget: p.tabTarget }; isolated = p.extensionId !== phone;
        if (p.url) await context.sendSocketMessage("browser_navigate", { url: p.url, tabTarget: p.tabTarget } as any, route);
      } else {
        if (!p.url) throw new Error("url is required unless you pass an existing extensionId + tabTarget");
        if (p.shared) {
          const t: any = await context.sendSocketMessage("browser_create_tab" as any, { url: p.url, shared: true } as any, { extensionId: phone });
          route = { extensionId: phone, tabTarget: t?.label ?? t?.tabId }; isolated = false;
        } else {
          const c = await maybeIsolatedPhoneTab(context, { url: p.url, extensionId: phone, agent: p.agent });
          if (!c?.joined) throw new Error(`the phone container did not join (${JSON.stringify(c)?.slice(0, 200)})`);
          route = { extensionId: c.extensionId, tabTarget: c.tabId }; isolated = true;
        }
      }

      const rv = await startReview(context, { route, isolated, seat: p.agent, request: p.request, notify: true, url: p.url, timeoutMinutes: p.timeoutMinutes, fullPage: p.fullPage });

      return jsonResponse({
        reviewId: rv.id, extensionId: route.extensionId, tabTarget: route.tabTarget, isolated, notified: true,
        message: `Ben has been notified. When he taps Send ✓ on the review bar you get an ATC DM starting [slipway-review] ` +
          `with every mark (type, comment, selector, rect, viewport) the moment he taps; a ${p.fullPage ? "full-page" : "viewport"} screenshot follows in a second DM. Do not call again ` +
          `for the same page — each call re-notifies him. If he taps the native Done bar instead, or this server restarted, ` +
          `call browser_request_review({collect:true, extensionId:"${route.extensionId}", tabTarget:${JSON.stringify(route.tabTarget)}, agent, request}).`,
      }, true, max_tokens);
    } catch (error) {
      return errorResponse(`browser_request_review failed: ${(error as Error).message}`, false, error as Error, max_tokens);
    }
  },
};
