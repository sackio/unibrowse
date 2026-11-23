// The three Amazon order macros, done the way a person does them: front page ->
// Returns & Orders -> the page's own year filter, order search, pager and "View
// order details" links, then a read of what is on screen. Nothing is fetched.
// Ben, #unibrowse 2026-11-22 15:41 (ask a0aq).
//
//   node hand/amazon-orders.mjs     (in the converter container; writes the three
//                                    twins to human/amazon.com/, "hand": true)
//
// Amazon Business layout, measured 2026-11-22: the list lives in
// #yourOrderHistorySection and its state in the URL hash
// (#time/2026/pagination/2/ or #time/../pagination/1/search/whole%20foods/).
// The order search ignores the year filter, as the old endpoint did.
import fs from "node:fs";

// ------------------------------------------------- shared by the three twins --
const SHARED = String.raw`
  const pause = (a, b) => ctx.wait(a + Math.random() * (b - a));
  // Any page that is not the one expected stops the run and says what it shows.
  const look = () => ctx.evaluate(() => {
    const vis = e => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1; };
    const heads = [...document.querySelectorAll("h1,h2,h4,[role=dialog],[role=alert]")].filter(vis).map(e => e.innerText.replace(/\s+/g, " ").trim().slice(0, 200)).join(" | ");
    const bad = heads.match(/automated (access|traffic)|not a robot|enter the characters|unauthorized|access denied|sorry.{0,20}something went wrong/i);
    return { url: location.href, title: document.title, bad: bad ? bad[0] : null, signin: !!document.querySelector("form[name=signIn]"), heads: heads.slice(0, 300) };
  });
  const stopIfOther = async () => {
    const p = await look();
    if (!p) return;
    if (p.signin) throw new Error("SIGNED OUT: Amazon asks for a sign-in (" + p.url + ")");
    if (p.bad) throw new Error("STOP, report to Ben: Amazon shows \"" + p.bad + "\" on " + p.url + " -- " + p.heads);
  };
  const until = async (what, f, args, ms = 25000) => {
    const end = Date.now() + ms;
    for (;;) {
      const v = await ctx.evaluate(f, args).catch(() => null);      // the page may be mid-load
      if (v) return v;
      if (Date.now() > end) { await stopIfOther(); const p = await look(); throw new Error("timed out waiting for " + what + " on " + JSON.stringify(p)); }
      await ctx.wait(700);
    }
  };
  const openOrders = async () => {
    await ctx.navigate("https://www.amazon.com/");
    await until("the Returns & Orders link", () => { const a = document.querySelector("#abn-link-returnsAndOrders, #nav-orders"); return !!a && a.getBoundingClientRect().width > 1; });
    await stopIfOther(); await pause(1500, 4000);
    await ctx.evaluate(() => { document.querySelector("#abn-link-returnsAndOrders, #nav-orders").click(); });
    await until("the order list", () => !!document.querySelector("#abYoSearchBar"));
    await stopIfOther();
    return listReady({ page: 1 });
  };
  // The list is ready when its skeletons are gone, the pager and the URL agree
  // with what was asked for, and two reads in a row show the same orders.
  const listReady = async want => {
    let last = null;
    const end = Date.now() + 30000;
    for (;;) {
      const s = await ctx.evaluate(w => {
        const vis = e => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1; };
        const sec = document.querySelector("#yourOrderHistorySection");
        if (!sec || [...document.querySelectorAll("#orderHistorySkeletonLoader,#orderSearchSkeletonLoader")].some(vis)) return null;
        const hash = decodeURIComponent(location.hash);
        if (w.time && !hash.includes("time/" + w.time + "/")) return null;
        if (w.search && !hash.includes("/search/" + w.search + "/")) return null;
        if (hash && !hash.includes("pagination/" + w.page + "/")) return null;
        const pag = [...sec.querySelectorAll("#paginationUI li")].filter(vis);
        const cur = pag.find(l => /a-selected/.test(l.className));
        if (cur && +cur.innerText.trim() !== w.page) return null;
        const n = (([...document.querySelectorAll(".num-orders")].find(vis) || {}).textContent || "").replace(/,/g, "").match(/\d+/);
        const boxes = [...sec.querySelectorAll(w.search ? "div#searchItemBox" : "div#orderCard")].filter(vis);
        const ids = boxes.map(b => (b.textContent.match(/Order #\s*([0-9A-Z]{3}-\d{7}-\d{7})/) || [])[1] || "");
        const pages = pag.map(l => parseInt(l.innerText, 10)).filter(x => x > 0);
        return { total: n ? +n[0] : null, ids: ids.join(), n: boxes.length, pages, lastPage: Math.max(1, ...pages) };
      }, [want]).catch(() => null);
      if (s && (s.ids.replace(/,/g, "") || s.total === 0) && last && last.ids === s.ids) return s;
      last = s;
      if (Date.now() > end) { await stopIfOther(); throw new Error("the order list did not load for " + JSON.stringify(want) + " " + JSON.stringify(await look())); }
      await ctx.wait(900);
    }
  };
  const setTime = async id => {
    const opts = await ctx.evaluate(() => [...(document.querySelector("#timeFilterDropdown") || { options: [] }).options].map(o => o.value));
    if (!opts.includes(id)) throw new Error("time_filter '" + id + "' is not on the page; it offers " + opts.join(", "));
    const now = await ctx.evaluate(() => document.querySelector("#timeFilterDropdown").value);
    if (now === id) return listReady({ page: 1 });
    await pause(1200, 3000);
    await ctx.evaluate(v => { document.querySelector("#timeFilterDropdown").value = v; }, [id]);
    return listReady({ time: id, page: 1 });
  };
  const searchOrders = async q => {
    await pause(1200, 3000);
    await ctx.evaluate(v => { document.querySelector("#abYoSearchBar").value = v; }, [q]);
    await ctx.pressKey("Enter");
    return listReady({ search: q, page: 1 });
  };
  // Click toward page n with the numbers the pager shows; never past the last one.
  const goPage = async (n, want, s) => {
    let at = want.page;
    while (at !== n) {
      if (n > s.lastPage) return null;
      const next = Math.max(...s.pages.filter(p => p > at && p <= n), at + 1);
      await pause(3000, 8000);
      await ctx.evaluate(p => {
        const li = [...document.querySelectorAll("#yourOrderHistorySection #paginationUI li")];
        const a = (li.find(l => l.innerText.trim() === String(p)) || document.querySelector("#yourOrderHistorySection #paginationUI li.a-last")).querySelector("a");
        a.click();
      }, [next]);
      at = next;
      s = await listReady({ ...want, page: at });
    }
    want.page = at;
    return s;
  };
  // What is on screen now, one row per card (or per search hit).
  const readRows = search => ctx.evaluate(search => {
    const vis = e => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1; };
    const clean = s => (s || "").replace(/\s+/g, " ").trim();
    const abs = h => h ? (h.startsWith("http") ? h : "https://www.amazon.com" + h) : null;
    const sec = document.querySelector("#yourOrderHistorySection");
    const rows = [];
    for (const box of [...sec.querySelectorAll(search ? "div#searchItemBox" : "div#orderCard")].filter(vis)) {
      const text = clean(box.textContent);
      const id = (text.match(/Order #\s*([0-9A-Z]{3}-\d{7}-\d{7})/) || [])[1];
      if (!id) continue;
      const link = abs(box.querySelector('a[href*="order-details"]')?.getAttribute("href"));
      const total = text.match(/Total\s*\$([0-9,]+\.\d{2})/);
      const row = { id, placed: (text.match(/Order placed\s+([A-Z][a-z]+\s+\d+,\s+\d{4})/) || [])[1] || null,
        total: !search && total ? parseFloat(total[1].replace(/,/g, "")) : null, shipTo: null,
        isWholeFoods: search ? /\/uff\//.test(link || "") : !!box.querySelector('a[href*="/uff/"]') || /Whole Foods/i.test(text),
        detailsLink: link, invoiceLink: null, trackLink: null, items: [] };
      if (search) {
        let title = null, asin = null;
        for (const a of box.querySelectorAll('a[href*="/dp/"]')) {
          const t = clean(a.textContent), m = (a.getAttribute("href") || "").match(/\/dp\/([A-Z0-9]{10})/);
          if (!t || /view order details/i.test(t) || !m) continue;
          title = t; asin = m[1]; break;
        }
        const img = box.querySelector("img.itemImageSource")?.getAttribute("src") || null;
        if (asin || title || (img && !/transparent-pixel/.test(img))) row.items.push({ asin, title, imageUrl: img, productUrl: asin ? "https://www.amazon.com/dp/" + asin : null });
      } else {
        row.shipTo = clean((text.match(/Ship to\s+([^]+?)(?:\s+(?:Placed by|Order #))/) || [])[1]).slice(0, 80) || null;
        row.invoiceLink = abs(box.querySelector('a[href*="summary/print.html"]')?.getAttribute("href"));
        row.trackLink = abs(box.querySelector('a[href*="ship-track"]')?.getAttribute("href"));
        const seen = new Set();
        for (const el of box.querySelectorAll("div#itemDetail, div.itemDetails")) {
          const ta = el.querySelector("a.a-link-normal:not(.itemImage)") || el.querySelector('a[href*="/dp/"]:not(.itemImage)');
          const ia = el.querySelector("a.itemImage") || el.querySelector('a[href*="/dp/"]');
          const asin = ((ta?.getAttribute("href") || ia?.getAttribute("href") || "").match(/\/dp\/([A-Z0-9]{10})/) || [])[1] || null;
          if (asin && seen.has(asin)) continue;
          if (asin) seen.add(asin);
          const title = clean(ta?.textContent);
          if (!asin && !title) continue;
          row.items.push({ asin, title, imageUrl: el.querySelector("img.itemImageSource, img")?.getAttribute("src") || null, productUrl: asin ? "https://www.amazon.com/dp/" + asin : null });
        }
      }
      rows.push(row);
    }
    return rows;
  }, [search]);
  const merge = (byId, row) => {
    const o = byId.get(row.id);
    if (!o) { byId.set(row.id, row); return true; }
    for (const it of row.items) if (!(it.asin && o.items.some(x => x.asin === it.asin))) o.items.push(it);
    return false;
  };
`;

// ---------------------------------------------------------------- list-orders --
const LIST = String.raw`
  const page = Number(params.page ?? 1), search = params.search || "", time_filter = String(params.time_filter ?? "yoPast3months");
  if (params.raw && params.raw !== "false") throw new Error("raw: the human version reads the page and has no raw response to return");
  await openOrders();
  if (params.legal_entity) {
    const ok = await ctx.evaluate(le => [...document.querySelectorAll("#orderedAndPaidByFilterDropdown option")].some(o => o.value.includes(le)), [params.legal_entity]);
    if (!ok) throw new Error("legal_entity '" + params.legal_entity + "' is not on this account's order page");
  }
  let want, s;
  if (search) { s = await searchOrders(search); want = { search, page: 1 }; }
  else { s = await setTime(time_filter); want = { page: 1 }; }
  const total = s.total;
  if (page > 1) s = await goPage(page, want, s);
  const byId = new Map();
  if (s) for (const r of await readRows(!!search)) merge(byId, r);
  const orders = [...byId.values()];
  return { totalOrders: total ?? 0, page, count: orders.length, mode: search ? "search" : "card", orders };
`;

// ----------------------------------------------------------- get-order-details --
const DETAILS = String.raw`
  const { order_id, kind } = params;
  if (!order_id) throw new Error("order_id is required");
  if (!/^[0-9A-Z]{3}-\d{7}-\d{7}$/.test(order_id)) throw new Error("order_id does not look like an Amazon order number");
  if (kind && !["regular", "uff", "fopo"].includes(kind)) throw new Error("kind must be regular, uff or fopo");
  if (params.raw && params.raw !== "false") throw new Error("raw: the human version reads the page and has no raw response to return");
  const detect = ms => until("the order's items", () =>
    document.querySelector("#f3_food_ItemList") ? "fopo"
    : document.querySelector('[id$="-item-grid-row"], [class*="ufpo-item-list-table"], [id*="ufpo-item-list-table"]') ? "uff"
    : document.querySelector('[data-component="purchasedItems"], [data-component="itemTitle"]') ? "regular" : null, [], ms);
  let found = null;
  if (kind !== "fopo") {                         // in-store orders are not in the order list
    await openOrders();
    const s = await searchOrders(order_id).catch(e => { if (/did not load/.test(e.message)) return { n: 0 }; throw e; });
    const hit = s.n ? await ctx.evaluate(id => {
      const a = [...document.querySelectorAll('#yourOrderHistorySection a[href*="order-details"]')].find(a => a.getBoundingClientRect().width > 1 && a.href.includes(id));
      return !!a;
    }, [order_id]) : false;
    if (hit) {
      await pause(1500, 4000);
      await ctx.evaluate(id => { [...document.querySelectorAll('#yourOrderHistorySection a[href*="order-details"]')].find(a => a.getBoundingClientRect().width > 1 && a.href.includes(id)).click(); }, [order_id]);
      await ctx.waitForUrl(/order-details/, { timeoutMs: 25000 });
      await stopIfOther();
      found = await detect(25000);
    }
  }
  if (!found && (!kind || kind === "fopo")) {    // the in-store order page has no link in Your Orders
    await ctx.navigate("https://www.amazon.com/fopo/order-details?orderID=" + encodeURIComponent(order_id) + "&browser=true");
    await stopIfOther();
    found = await detect(15000);
  }
  if (!found) throw new Error("order " + order_id + " is not in Your Orders");
  if (kind && found !== kind) throw new Error("order " + order_id + " is a '" + found + "' order, not '" + kind + "'");
  await pause(1500, 3500);
  return ctx.evaluate((order_id, resolvedKind) => {
    const doc = document;
    const absUrl = (h) => h ? (h.startsWith('http') ? h : 'https://www.amazon.com' + h.replace(/&amp;/g, '&')) : null;
    const cleanText = (s) => (s || '').replace(/\s+/g, ' ').trim();
    const parseMoney = (s) => {
      const m = (s || '').replace(/,/g, '').match(/-?\$?\s*-?(\d+\.\d{2})/);
      return m ? parseFloat(m[1]) : null;
    };

    const items = [];
    const seen = new Set();

    if (resolvedKind === 'fopo') {
      const list = doc.getElementById('f3_food_ItemList');
      const rows = list ? list.querySelectorAll('.a-row.a-spacing-base') : [];
      for (const row of rows) {
        const img = row.querySelector('img.ufpo-itemListWidget-image, img');
        if (!img) continue;
        const altMatch = (img.getAttribute('alt') || '').match(/^([A-Z0-9]{10})-/);
        if (!altMatch) continue;
        const asin = altMatch[1];
        if (seen.has(asin)) continue;
        seen.add(asin);
        const titleA = row.querySelector('a.a-size-small.a-link-normal') || row.querySelector('a[href*="/dp/"]');
        const title = cleanText(titleA?.textContent || '');
        const rowText = cleanText(row.textContent);
        const priceM = rowText.match(/\$([0-9,]+\.\d{2})/);
        const price = priceM ? '$' + priceM[1] : null;
        const unitM = rowText.match(/@\s*\$([0-9,]+\.\d{2})\s*each/i);
        const unitPrice = unitM ? '$' + unitM[1] : null;
        const qtyM = rowText.match(/Qty:\s*(\d+(?:\.\d+)?)/i);
        const quantity = qtyM ? qtyM[1] : null;
        items.push({
          asin, title, price, unitPrice,
          imageUrl: img.getAttribute('data-a-hires') || img.getAttribute('src') || null,
          productUrl: 'https://www.amazon.com/dp/' + asin,
          quantity,
        });
      }
    } else if (resolvedKind === 'uff') {
      for (const row of doc.querySelectorAll('[id$="-item-grid-row"]')) {
        const asin = row.id.replace('-item-grid-row', '');
        if (!/^[A-Z0-9]{10}$/.test(asin) || seen.has(asin)) continue;
        seen.add(asin);
        const img = row.querySelector('img');
        const title = cleanText(img?.getAttribute('alt') || '');
        const priceEl = row.querySelector('[id$="-item-total-price"]') || row.querySelector('[id$="-item-price"]');
        const price = cleanText(priceEl?.textContent || '');
        const qtyMatch = cleanText(row.textContent).match(/(\d+(?:\.\d+)?)\s*(?:lb|each|count|ct|pack)/i);
        const quantity = qtyMatch ? qtyMatch[0] : null;
        items.push({
          asin, title, price: price || null, unitPrice: null,
          imageUrl: img?.getAttribute('src') || null,
          productUrl: 'https://www.amazon.com/dp/' + asin,
          quantity,
        });
      }
    } else {
      for (const titleEl of doc.querySelectorAll('[data-component="itemTitle"]')) {
        const a = titleEl.querySelector('a[href*="/dp/"]');
        if (!a) continue;
        const asin = (a.getAttribute('href') || '').match(/\/dp\/([A-Z0-9]{10})/)?.[1];
        if (!asin || seen.has(asin)) continue;
        seen.add(asin);
        const title = cleanText(a.textContent);
        const itemRoot = titleEl.closest('[data-component="purchasedItemsRightGrid"]')?.parentElement
          || titleEl.closest('.a-fixed-left-grid')
          || titleEl.parentElement;
        const img = itemRoot?.querySelector('[data-component="itemImage"] img') || itemRoot?.querySelector('img');
        const priceEl = itemRoot?.querySelector('[data-component="unitPrice"] .a-offscreen')
          || itemRoot?.querySelector('[data-component="unitPrice"]')
          || itemRoot?.querySelector('.a-price [aria-hidden="true"]')
          || itemRoot?.querySelector('.a-color-price');
        const price = cleanText(priceEl?.textContent || '');
        const qtyEl = itemRoot?.querySelector('[data-component="quantity"]');
        const qtyMatch = cleanText(qtyEl?.textContent || itemRoot?.textContent || '').match(/Qty:\s*(\d+)|Quantity:\s*(\d+)/i);
        const quantity = qtyMatch ? parseInt(qtyMatch[1] || qtyMatch[2], 10) : null;
        items.push({
          asin, title, price: price || null, unitPrice: null,
          imageUrl: img?.getAttribute('src') || null,
          productUrl: 'https://www.amazon.com/dp/' + asin,
          quantity,
        });
      }
    }

    // Order summary — match label prefix; skip discount/savings rows; track promotions/savings.
    const summary = (() => {
      const out = { subtotal: null, shipping: null, tax: null, grandTotal: null, savings: null };
      // Order matters: more specific labels FIRST. _skip rules consume the line so it
      // doesn't fall through to a more generic rule below.
      const rules = [
        { key: '_skip',      prefix: /^\s*Total before tax\b/i },
        { key: 'savings',    prefix: /^\s*(?:Total\s+)?(?:Savings|Discount|Promotion(?:s)?\s*Applied)\b/i },
        { key: 'savings',    prefix: /^\s*Promotion\s+Applied\b/i },
        { key: 'grandTotal', prefix: /^\s*(?:Grand Total|Order Total)\b/i },
        { key: 'subtotal',   prefix: /^\s*Item\(s\)?\s+Subtotal\b/i },
        { key: 'subtotal',   prefix: /^\s*Item\s+Subtotal\b/i },
        { key: 'subtotal',   prefix: /^\s*Items?\s+Subtotal\b/i },
        { key: 'subtotal',   prefix: /^\s*Subtotal\b/i },
        { key: 'shipping',   prefix: /^\s*Shipping(?:\s*&|\s+and|\s+&amp;)?\s*Handling\b/i },
        { key: 'shipping',   prefix: /^\s*Shipping\b/i },
        { key: 'tax',        prefix: /^\s*Estimated\s+tax\b/i },
        { key: 'tax',        prefix: /^\s*Sales\s+tax\b/i },
        { key: 'tax',        prefix: /^\s*Tax\b/i },
        // Generic "Total" — last resort. Skip if grandTotal already set.
        { key: 'grandTotal', prefix: /^\s*Total\s*:?\s*$/i },
      ];

      const findValueAfter = (labelEl, labelText) => {
        const labelCell = labelEl.closest('td');
        if (labelCell) {
          let sib = labelCell.nextElementSibling;
          while (sib) {
            const t = cleanText(sib.textContent);
            if (/\$/.test(t)) return t;
            sib = sib.nextElementSibling;
          }
        }
        const row = labelEl.closest('.a-row, .a-list-item, dt, li, tr, dd');
        if (row) {
          const valEl = row.querySelector('.od-line-item-row-content, .a-span-last, .a-text-right, dd, td:last-child');
          const t = cleanText(valEl?.textContent || '');
          if (t && /\$/.test(t)) return t;
          const rowText = cleanText(row.textContent);
          const without = rowText.replace(labelText, '').trim();
          if (/\$/.test(without)) return without;
        }
        let p = labelEl.parentElement;
        for (let i = 0; i < 4 && p; i++) {
          const t = cleanText(p.textContent);
          if (t.length < 200 && /\$/.test(t)) return t.replace(labelText, '');
          p = p.parentElement;
        }
        return '';
      };

      for (const el of doc.querySelectorAll('span, dt, h5, h6, td, div')) {
        const txt = cleanText(el.textContent);
        if (!txt || txt.length > 80) continue;
        const rule = rules.find(r => r.prefix.test(txt));
        if (!rule) continue;
        if (rule.key === '_skip') continue;
        if (out[rule.key] != null) continue;
        const hasChildWithSameLabel = [...el.children].some(c => cleanText(c.textContent) === txt);
        if (hasChildWithSameLabel) continue;
        const valueText = findValueAfter(el, txt);
        const amount = parseMoney(valueText);
        if (amount == null) continue;
        out[rule.key] = amount;
      }
      return out;
    })();

    const placedDate = (() => {
      const t = doc.body.textContent || '';
      return (t.match(/Order placed\s+([A-Z][a-z]+\s+\d+,\s+\d{4})/) || [])[1] || null;
    })();

    let shipTo = null;
    const shipBlocks = [
      ...doc.querySelectorAll('.displayAddressDiv, .ufpo-address-container, [class*="shippingAddress"], [data-component*="shippingAddress"], [data-component*="addressBlock"], [data-component="address"]'),
    ];
    for (const block of shipBlocks) {
      const txt = cleanText(block.textContent);
      if (!txt || /CDATA|undefined|function/.test(txt)) continue;
      shipTo = txt.replace(/^[^A-Za-z0-9]*(?:Shipping Address|Ship to)[:\s]*/i, '').slice(0, 250);
      break;
    }
    if (!shipTo) {
      const shipHdr = [...doc.querySelectorAll('h2, h3, h4, h5')]
        .find(el => /shipping address|ship to/i.test(cleanText(el.textContent)));
      if (shipHdr) {
        const block = shipHdr.parentElement?.querySelector('.a-fixed-left-grid-col, .a-section, .displayAddressDiv') || shipHdr.nextElementSibling;
        const txt = cleanText(block?.textContent || '');
        if (txt && !/CDATA|undefined|function/.test(txt)) shipTo = txt.replace(/^[^A-Za-z0-9]*(?:Shipping Address|Ship to)[:\s]*/i, '').slice(0, 250);
      }
    }

    let paymentSummary = null;
    const payBlock = doc.querySelector('[data-component*="paymentMethod"], #pmts-body, .pmts-portal-component, .ufpo-payment-method')
      || [...doc.querySelectorAll('h2, h3, h4, h5')].find(el => /payment\s+method/i.test(cleanText(el.textContent)));
    if (payBlock) {
      const target = /^H[2-5]$/i.test(payBlock.tagName)
        ? (payBlock.parentElement?.querySelector('.a-fixed-left-grid-col, .a-section') || payBlock.nextElementSibling)
        : payBlock;
      const txt = cleanText(target?.textContent || '');
      if (txt && !/CDATA|undefined|function/.test(txt)) paymentSummary = txt.replace(/^[^A-Za-z0-9]*Payment Method[:\s]*/i, '').slice(0, 200);
    }

    let storeName = null;
    if (resolvedKind === 'fopo') {
      const m = cleanText(doc.body.textContent || '').match(/([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)?)\s+Store\b/);
      if (m) storeName = m[1] + ' Store';
    }

    const linkBy = (sel) => absUrl(doc.querySelector(sel)?.getAttribute('href') || null);

    return {
      orderId: order_id,
      kind: resolvedKind,
      isWholeFoods: resolvedKind === 'uff' || resolvedKind === 'fopo',
      url: location.href,
      placedDate,
      storeName,
      subtotal: summary.subtotal,
      shipping: summary.shipping,
      tax: summary.tax,
      savings: summary.savings,
      grandTotal: summary.grandTotal,
      paymentSummary,
      shipTo,
      items,
      links: {
        invoice: linkBy('a[href*="summary/print.html"]'),
        returns: linkBy('a[href*="/spr/returns/cart"]'),
        productSupport: linkBy('a[href*="/ps/product-support/order"]'),
        contact: linkBy('a[href*="/gp/help/contact"]'),
        track: linkBy('a[href*="/gp/your-account/ship-track"]'),
      },
    };
  }, [order_id, found]);
`;

// ----------------------------------------------------- list-whole-foods-orders --
const WF = String.raw`
  const mode = params.mode || "search", channel = params.channel || "all", time_filter = String(params.time_filter || "all"), search_keyword = params.search_keyword || "whole foods";
  const max_orders = Number(params.max_orders ?? 50), max_pages = Number(params.max_pages ?? 10);
  if (mode !== "search" && mode !== "card") throw new Error("mode must be 'search' or 'card'");
  if (channel === "in-store") throw new Error("channel:'in-store' is unreachable from Amazon order history -- in-store WF purchases live only on wholefoodsmarket.com. Use macro list-orders d6c71331 (tab='in-store') to discover them, then get-order-details 5feef35b with kind:'fopo' to itemise.");
  if (channel !== "all" && channel !== "delivery") throw new Error("channel must be 'all' or 'delivery' ('in-store' is unreachable here)");
  const card = mode === "card", now = new Date();
  let start = null, stop = null;
  if (/^\d{4}$/.test(time_filter)) { start = new Date(+time_filter, 0, 1); stop = new Date(+time_filter, 11, 31, 23, 59, 59); }
  else if (time_filter === "yoLast30Days") start = new Date(now - 30 * 864e5);
  else if (time_filter === "yoPast3months") start = new Date(now - 91 * 864e5);
  else if (time_filter !== "all") throw new Error("time_filter must be 'all', 'yoLast30Days', 'yoPast3months' or a year");
  const kindOf = l => /\/uff\//.test(l || "") ? "delivery" : /\/fopo\//.test(l || "") ? "in-store" : null;
  const clientSide = !card && !!(start || stop);
  const byId = new Map();
  let pagesWalked = 0, scanned = 0, dropped = 0, total = 0, hitPageCap = false;
  // One list (a year, or a search), page by page. Returns false to end the whole walk.
  const walk = async (want, s) => {
    total += s.total ?? 0;
    for (;;) {
      pagesWalked++;
      const rows = s.total === 0 ? [] : await readRows(!card);
      let fresh = 0;
      for (const r of rows) {
        scanned++;
        const ch = kindOf(r.detailsLink);
        if (!ch || (channel !== "all" && ch !== channel)) continue;
        const d = r.placed ? new Date(r.placed) : null;
        if (clientSide && d && !isNaN(d) && ((start && d < start) || (stop && d > stop))) { if (!byId.has(r.id)) dropped++; continue; }
        const { shipTo, invoiceLink, trackLink, ...o } = r;
        if (merge(byId, { ...o, channel: ch, isWholeFoods: true, placedISO: d && !isNaN(d) ? r.placed && new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10) : null })) fresh++;
      }
      if (byId.size >= max_orders) return false;
      if (want.page >= s.lastPage) return true;
      // Unlike the old endpoint, the page lists search hits out of date order, so a
      // page with nothing new does not mean the rest is empty: only the caps end it.
      if (pagesWalked >= max_pages) { hitPageCap = true; return false; }
      s = await goPage(want.page + 1, want, s);
      if (!s) return true;
    }
  };
  await openOrders();
  if (!card) await walk({ search: search_keyword, page: 1 }, await searchOrders(search_keyword));
  else if (time_filter !== "all") await walk({ page: 1 }, await setTime(time_filter));
  else {
    const years = await ctx.evaluate(() => [...document.querySelector("#timeFilterDropdown").options].map(o => o.value).filter(v => /^\d{4}$/.test(v)));
    for (const y of years) {                     // the page has no "all": one year at a time, newest first
      if (pagesWalked >= max_pages) { hitPageCap = true; break; }
      if (!await walk({ page: 1 }, await setTime(y))) break;
    }
  }
  const orders = [...byId.values()].slice(0, max_orders);
  return { count: orders.length, mode, pagesWalked, totalOrders: total, ordersScanned: scanned, searchKeyword: card ? null : search_keyword,
    timeFilter: time_filter, timeFilterAppliedClientSide: clientSide, droppedByTimeFilter: dropped, stoppedEarly: false,
    hitPageCap,                                  // TRUE: cut short by max_pages, results may be incomplete
    channelCounts: { delivery: orders.filter(o => o.channel === "delivery").length, inStore: orders.filter(o => o.channel === "in-store").length }, orders };
`;

const here = new URL("..", import.meta.url).pathname;
for (const [name, body, timeout] of [["list-orders", LIST, 1200], ["get-order-details", DETAILS, 600], ["list-whole-foods-orders", WF, 3000]]) {
  const path = `${here}human/amazon.com/${name}.json`;
  const old = JSON.parse(fs.readFileSync(path, "utf8"));
  const code = `async (params, ctx) => {${SHARED}${body}}`;
  new Function(`return (${code})`);                // it parses
  fs.writeFileSync(path, JSON.stringify({ macro: old.macro, converter: "hand 2026-11-22 unibrowse", hand: true, status: "hand", source: "hand/amazon-orders.mjs",
    params: old.params, steps: [], flags: [], bridge: { kind: "routine", code, timeout } }, null, 1));
  console.log(name, code.length);
}
