import { zodToJsonSchema } from "zod-to-json-schema";

import { SolveOnPhoneTool, FinishPhoneSolveTool } from "@/types/tool-schemas";
import { jsonResponse, errorResponse } from "@/utils/response-helpers";

import type { Tool } from "./tool";

/**
 * ⭐ SOLVE ON PHONE. Ben, #unibrowse-slipway 2026-11-04, on the captcha relay link:
 * *"it's too slow there's a lot of latency sometimes my clicks don't work sometimes the
 * captchas don't load"* — and *"we want to segregate each of these until like their own
 * container"*.
 *
 * ⇒ The source tab's SESSION (url, user agent, cookies, storage) is copied into a sealed
 * Slipway container on his phone — its own Android process, cookie jar, VPN and peer
 * socket (super-agent android/slipway Container.kt). He solves natively; the container
 * DMs the agent `[slipway-solved]`; browser_finish_phone_solve carries the answer back.
 *
 * ⛔ VALUES STAY ON THE SERVER. Cookie values and captcha answers move peer→server→peer
 * and are never returned to the calling agent — same contract as browser_capture_session.
 * ⛔ NEITHER TOOL CALLS ensureAttachedFromParams(): they name their browsers explicitly,
 * and an auto-attach would open a tab nobody asked for.
 */

interface Handoff {
  source: string;
  sourceTab: number | string | undefined;
  url: string;
  /** Source cookies by name, so finish writes back only what the phone CHANGED. */
  cookies: Map<string, any>;
  createdAt: number;
}

const handoffs = new Map<string, Handoff>();

const PAGE_JS =
  "(function(){var d=function(s){var o={};try{for(var i=0;i<s.length;i++){var k=s.key(i);o[k]=s.getItem(k)}}catch(e){}return o};" +
  "return JSON.stringify({url:location.href,origin:location.origin,ua:navigator.userAgent," +
  "local:d(localStorage),session:d(sessionStorage)})})()";

const TOKENS_JS =
  "(function(){function v(s){var e=document.querySelectorAll(s),m='';for(var i=0;i<e.length;i++)" +
  "if((e[i].value||'').length>m.length)m=e[i].value;return m}return JSON.stringify({" +
  "recaptcha:v('textarea[name=g-recaptcha-response]'),hcaptcha:v('[name=h-captcha-response]')," +
  "turnstile:v('input[name=cf-turnstile-response]'),url:location.href})})()";

const injectJs = (t: Record<string, string>) =>
  "(function(t){var n=0;function set(s,v){document.querySelectorAll(s).forEach(function(e){e.value=v;e.innerHTML=v;n++})}" +
  "if(t.recaptcha)set('textarea[name=g-recaptcha-response]',t.recaptcha);" +
  "if(t.hcaptcha)set('[name=h-captcha-response],textarea[name=g-recaptcha-response]',t.hcaptcha);" +
  "if(t.turnstile)set('input[name=cf-turnstile-response]',t.turnstile);" +
  "var v=t.recaptcha||t.hcaptcha||t.turnstile,cbs=[];" +
  "document.querySelectorAll('[data-callback]').forEach(function(w){var f=w.getAttribute('data-callback');" +
  "try{var fn=f.split('.').reduce(function(o,k){return o&&o[k]},window);if(typeof fn==='function'){fn(v);cbs.push(f)}}catch(e){}});" +
  `return JSON.stringify({fields:n,callbacks:cbs})})(${JSON.stringify(t)})`;

/** browser_evaluate answers differ by peer (bare value vs CDP result); take the string. */
function unwrap(raw: any): any {
  let v = raw;
  for (const k of ["result", "value"]) if (v && typeof v === "object" && k in v) v = v[k];
  if (typeof v === "string") {
    try { return JSON.parse(v); } catch { return v; }
  }
  return v;
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

export const solveOnPhone: Tool = {
  schema: {
    name: SolveOnPhoneTool.shape.name.value,
    description: SolveOnPhoneTool.shape.description.value,
    inputSchema: zodToJsonSchema(SolveOnPhoneTool.shape.arguments),
  },
  handle: async (context, params) => {
    const { max_tokens } = params || {};
    try {
      const p = SolveOnPhoneTool.shape.arguments.parse(params);
      if (!context.getExtension(p.extensionId)) {
        return errorResponse(`No connected extension with id ${p.extensionId} (the source browser).`, false, undefined, max_tokens);
      }
      const phone =
        p.phoneExtensionId ??
        context.listExtensions().find((c) => c.meta?.profileName === "slipway-phone")?.extensionId;
      if (!phone || !context.getExtension(phone)) {
        return errorResponse(
          "Slipway (profile 'slipway-phone') is not connected — the phone is off, locked out of the network, or the app is closed.",
          false, undefined, max_tokens,
        );
      }

      const route = { extensionId: p.extensionId, tabTarget: p.tabTarget };
      const page = unwrap(await context.sendSocketMessage("browser_evaluate", { expression: PAGE_JS, tabTarget: p.tabTarget } as any, route));
      if (!page?.url) throw new Error(`could not read the source tab (got ${JSON.stringify(page)?.slice(0, 120)})`);
      const got: any = await context.sendSocketMessage("browser_get_cookies" as any, { url: page.url, tabTarget: p.tabTarget } as any, route);
      const cookies: any[] = Array.isArray(got?.cookies) ? got.cookies : [];

      const opened: any = await context.sendSocketMessage(
        "browser_open_container" as any,
        {
          url: page.url,
          userAgent: page.ua,
          cookies,
          storage: { origin: page.origin, local: page.local ?? {}, session: page.session ?? {} },
          proxy: p.proxy ?? "",
          request: p.request,
          returnSeat: p.agent,
        } as any,
        { extensionId: phone },
      );
      const cid: string | undefined = opened?.extensionId;
      if (!cid) throw new Error(`Slipway did not open a container (got ${JSON.stringify(opened)?.slice(0, 200)})`);

      handoffs.set(cid, {
        source: p.extensionId,
        sourceTab: p.tabTarget,
        url: page.url,
        cookies: new Map(cookies.map((c) => [c.name, c])),
        createdAt: Date.now(),
      });

      // The container is a separate process with its own socket; wait for it to join.
      let joined = false;
      for (let i = 0; i < 40 && !joined; i++) {
        joined = !!context.getExtension(cid);
        if (!joined) await sleep(500);
      }
      return jsonResponse(
        {
          containerExtensionId: cid,
          slot: opened.slot,
          joined,
          copied: { url: page.url, cookies: cookies.length, localStorage: Object.keys(page.local ?? {}).length },
          vpn: p.proxy ? "requested — the container reports whether it could reach it" : "none (his home IP)",
          next:
            `Ben is notified on his phone. Wait for an ATC DM starting [slipway-solved] (sent to ${p.agent}), ` +
            `then call browser_finish_phone_solve({containerExtensionId:"${cid}"}). Do not poll.` +
            (joined ? "" : " ⚠️ The container has not joined this server yet; it may still be starting."),
        },
        true,
        max_tokens,
      );
    } catch (error: any) {
      return errorResponse(`Failed to hand off to the phone: ${error.message}`, false, error, max_tokens);
    }
  },
};

export const finishPhoneSolve: Tool = {
  schema: {
    name: FinishPhoneSolveTool.shape.name.value,
    description: FinishPhoneSolveTool.shape.description.value,
    inputSchema: zodToJsonSchema(FinishPhoneSolveTool.shape.arguments),
  },
  handle: async (context, params) => {
    const { max_tokens } = params || {};
    try {
      const p = FinishPhoneSolveTool.shape.arguments.parse(params);
      const cid = p.containerExtensionId;
      if (!context.getExtension(cid)) {
        handoffs.delete(cid);
        return errorResponse(`Container ${cid} is not connected — it was closed, or Ben discarded it.`, false, undefined, max_tokens);
      }
      const h = handoffs.get(cid);
      const route = { extensionId: cid };
      const tokens = unwrap(await context.sendSocketMessage("browser_evaluate", { expression: TOKENS_JS } as any, route)) ?? {};
      const got: any = await context.sendSocketMessage("browser_get_cookies" as any, { url: tokens.url || h?.url } as any, route);
      const phoneCookies: any[] = Array.isArray(got?.cookies) ? got.cookies : [];

      const lengths = Object.fromEntries(
        ["recaptcha", "hcaptcha", "turnstile"].map((k) => [k, (tokens[k] || "").length]),
      );
      const applied: string[] = [];
      let injected: any = null;
      let reloaded = false;

      if (p.apply !== false) {
        if (!h) throw new Error("this server has no record of that hand-off (restarted since?) — nothing to apply it to");
        const src = { extensionId: h.source, tabTarget: h.sourceTab };
        for (const c of phoneCookies) {
          const orig = h.cookies.get(c.name);
          if (orig?.value === c.value) continue;
          await context.sendSocketMessage(
            "browser_set_cookie" as any,
            {
              url: h.url,
              name: c.name,
              value: c.value,
              path: orig?.path ?? "/",
              ...(orig && !orig.hostOnly ? { domain: orig.domain } : {}),
              secure: orig?.secure ?? h.url.startsWith("https://"),
              httpOnly: orig?.httpOnly ?? /^(cf_|__cf)/.test(c.name),
              tabTarget: h.sourceTab,
            } as any,
            src,
          );
          applied.push(c.name);
        }
        if (lengths.recaptcha || lengths.hcaptcha || lengths.turnstile) {
          injected = unwrap(await context.sendSocketMessage(
            "browser_evaluate",
            { expression: injectJs({ recaptcha: tokens.recaptcha, hcaptcha: tokens.hcaptcha, turnstile: tokens.turnstile }), tabTarget: h.sourceTab } as any,
            src,
          ));
        } else if (applied.includes("cf_clearance")) {
          // A Cloudflare interstitial clears on the next load once the cookie is there.
          await context.sendSocketMessage("browser_navigate", { url: h.url, tabTarget: h.sourceTab } as any, src);
          reloaded = true;
        }
      }

      let closed = false;
      if (p.close !== false) {
        await context.sendSocketMessage("browser_close_container" as any, {} as any, route);
        handoffs.delete(cid);
        closed = true;
      }
      return jsonResponse(
        {
          answerLengths: lengths,
          cookiesApplied: applied,
          injected,
          reloadedSource: reloaded,
          containerClosed: closed,
          next: injected
            ? "Answer is in the source page. Submit the form now — it expires (~2 min for reCAPTCHA)."
            : reloaded
              ? "cf_clearance applied and the source tab reloaded; check it is past the challenge."
              : "No captcha answer was found. If Ben tapped Done on a page with no widget, only cookies moved.",
        },
        true,
        max_tokens,
      );
    } catch (error: any) {
      return errorResponse(`Failed to finish the phone solve: ${error.message}`, false, error, max_tokens);
    }
  },
};

/**
 * ⭐ ISOLATED BY DEFAULT. Ben, #unibrowse-slipway 2026-11-04 (ask a9h): an agent's
 * browser_create_tab on the Slipway phone opens a sealed container — its own process,
 * cookie jar and peer — instead of a tab in his signed-in profile, which a GitHub login
 * page had just shown leaking into agent work. `shared:true` opts back into his profile.
 * Called from tabs.ts createTab; returns null when the target is not the phone or the
 * caller asked for shared, so the ordinary path runs.
 */
export async function maybeIsolatedPhoneTab(context: any, p: any): Promise<any | null> {
  if (p.shared === true || !p.extensionId) return null;
  const conn = context.getExtension(p.extensionId);
  if (conn?.meta?.profileName !== "slipway-phone") return null;
  const opened: any = await context.sendSocketMessage(
    "browser_open_container" as any,
    { url: p.url || "about:blank", isolated: true, request: "Agent tab", returnSeat: p.agent ?? "" } as any,
    { extensionId: p.extensionId },
  );
  const cid: string | undefined = opened?.extensionId;
  if (!cid) throw new Error(`Slipway did not open an isolated container (got ${JSON.stringify(opened)?.slice(0, 200)})`);
  let joined = false;
  for (let i = 0; i < 40 && !joined; i++) {
    joined = !!context.getExtension(cid);
    if (!joined) await sleep(500);
  }
  return {
    extensionId: cid,
    tabId: 1,
    slot: opened.slot,
    isolated: true,
    joined,
    url: p.url || "about:blank",
    message:
      `Opened an ISOLATED Slipway container (c${opened.slot}) — none of Ben's logins. ⛔ Use extensionId "${cid}" ` +
      `(not the phone's) for every later call. Hand it to Ben with browser_request_user_action on that extensionId; ` +
      `close it with browser_finish_phone_solve({containerExtensionId:"${cid}", apply:false}). ` +
      `Only 3 containers exist — close yours when done.` +
      (joined ? "" : " ⚠️ It has not joined this server yet; it may still be starting."),
  };
}
