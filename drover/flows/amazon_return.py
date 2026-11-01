#!/usr/bin/env python3
"""File an Amazon return in HUMAN MODE on a live drover session.

Ben, #unibrowse 2026-11-01, after a return took too long: human mode must be as
durable as macro mode, and faster. One browser for the whole flow (flows/live.py),
every act verified, programmatic reads, trusted input.

  amazon_return.py --order 111-... --item "Smawell" [--reason "No longer needed"]
                   [--detail "Item is fine but no longer needed"] [--comment "..."]
                   [--submit] [--profile amazon] [--seat S]

⛔ DEFAULT IS A DRY RUN: it walks every page up to the final submit button and
STOPS there, printing what it would submit. Only --submit presses it. These are
real orders on a live account.

Page facts (memo 905bd118, measured on /spr/returns/cart 2026-11-01): the item
checkbox is a 0x0 input inside a <label>; per item, three REQUIRED controls render
one after another -- category <select> ("Why are you returning this?"), then a
detailed <select>, then a free-text <textarea>; each re-blocks Continue until set.
"""
import argparse, json, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from live import Live  # noqa: E402

FINAL = re.compile(r"^\s*(submit|confirm( your)? return|request (a )?refund|finish|place return)\b", re.I)


def log(**kw):
    print(json.dumps(kw)[:700], flush=True)


def must(r, what):
    if not r.get("ok"):
        log(failed=what, detail=r)
        raise SystemExit(2)
    return r


def first_select(s, after=None):
    """The next unset required <select> in the return form, by reading the page."""
    return s.read("""(() => {
      // not the site header's search-category select (#searchDropdownBox in #navbar)
      const ss = [...document.querySelectorAll('select')].filter(x => !x.disabled &&
        !x.closest('#navbar, #nav-belt, header, [role=search], #nav-search') && x.name !== 'url' &&
        x.getClientRects().length > 0);   // a question in a collapsed section is not asked (yet)
      const unset = x => { const t = ((x.options[x.selectedIndex] || {}).text || '').trim();
        return !t || /^(choose|select|please select|-)/i.test(t); };
      const pick = ss.find(unset);
      if (!pick) return null;
      if (!pick.id) pick.id = 'dv-sel-' + Math.random().toString(36).slice(2, 8);
      return {id: pick.id, label: pick.getAttribute('aria-label') || '',
              options: [...pick.options].map(o => o.text.trim()).slice(0, 25)};
    })()""")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--order", required=True)
    ap.add_argument("--item", help="start of the item's name, as Amazon shows it (default: the first item)")
    ap.add_argument("--reason", default="No longer needed")
    ap.add_argument("--detail", default="Item is fine but no longer needed")
    ap.add_argument("--comment", default="No longer needed.")
    ap.add_argument("--answer", action="append", default=[], help="an answer for any further required question (repeatable)")
    ap.add_argument("--submit", action="store_true", help="actually submit (default: stop before)")
    ap.add_argument("--save", help="save the recorded steps as a human-mode macro with this name")
    ap.add_argument("--resolution", choices=["refund", "replace"], default="refund")
    ap.add_argument("--profile", default="amazon")
    ap.add_argument("--seat", required=True)
    a = ap.parse_args()
    t0 = time.time()
    with Live(a.profile, seat=a.seat) as s:
        s.nav(f"https://www.amazon.com/spr/returns/cart?orderId={a.order}", settle=2.5)
        log(page=s.sense()["url"], t=round(time.time() - t0, 1))
        if not a.item:
            s.wait_for("input[type=checkbox][aria-label]", seconds=25)
            a.item = (s.read("(document.querySelector('input[type=checkbox][aria-label]')||{}).ariaLabel") or "")[:40]
            log(item=a.item)
        item = f'input[type=checkbox][aria-label^="{a.item}"]'
        if not s.wait_for(item, seconds=25):
            log(failed="item checkbox not found", sense=s.sense(item))
            raise SystemExit(2)
        # The item list lays out lazily: wait until the checkbox's visible box exists.
        for _ in range(30):
            t = (s.sense(item) or {}).get("target") or {}
            if t.get("label") or (t.get("visible") and not t.get("zeroSize")):
                break
            time.sleep(0.5)
        r = s.act("check", sel=item, expect={"checked": True})
        if not r.get("ok"):
            # Seen 1 run in 5: the item row never lays out. A person reloads.
            log(retry="item checkbox never laid out; reloading once")
            s.nav(f"https://www.amazon.com/spr/returns/cart?orderId={a.order}", settle=3)
            s.wait_for(item, seconds=25)
            time.sleep(1.5)
            r = s.act("check", sel=item, expect={"checked": True})
        must(r, "tick item")
        # The cascade: each required <select> appears after the last is set, and
        # its question depends on the item's category (measured: Automotive asks
        # usage condition second). Answer each from the caller's preference list
        # (--reason, --detail, --answer ...); if none fits, STOP and show the
        # options -- never guess an answer on a live return.
        prefs = [a.reason, a.detail] + a.answer
        for _ in range(6):
            sel = None
            for _ in range(8):          # a category may have no further question
                sel = first_select(s)
                if sel:
                    break
                time.sleep(0.5)
            if not sel:
                break
            opt = next((o for p in prefs for o in sel["options"] if p.lower() in o.lower()), None)
            if not opt:
                log(failed="no answer given for this question", question=sel["label"], offered=sel["options"],
                    hint="pass --answer '<option text>'")
                raise SystemExit(2)
            r = s.act("select", sel="#" + sel["id"], value=re.escape(opt))
            if not r.get("ok"):
                log(debug=s.sense("#" + sel["id"]).get("target"), html=s.read(
                    "(t=>{const p=t.closest('.a-dropdown-container')||t.parentElement;const r=t.getBoundingClientRect();"
                    "return {rect:[r.left,r.top,r.width,r.height],disp:getComputedStyle(t).display,"
                    "around:(p.parentElement||p).outerHTML.replace(/<option[^>]*>[^<]*<.option>/g,'').replace(/\\s+/g,' ').slice(0,900)}})"
                    "(document.getElementById(%s))" % json.dumps(sel["id"])))
            must(r, f"select {opt}")
            log(question=sel["label"], selected=opt)
        # The free-text box appears only for some answers; fill it only if it is rendered.
        ta = s.read("(() => { const t = [...document.querySelectorAll('textarea')].find(x => x.getClientRects().length && !x.value.trim());"
                    " if (!t) return null; if (!t.id) t.id = 'dv-ta-' + Math.random().toString(36).slice(2, 8); return t.id; })()")
        if ta:
            must(s.act("type", sel="#" + ta, value=a.comment), "comment")
        # Walk the pages: Continue until the final button shows, then stop (or submit).
        last_sig, chosen = None, set()
        for page in range(10):
            final = []
            for _ in range(20):         # the next page renders after the URL changes; wait for its buttons
                final = s.read("""(() => [...document.querySelectorAll('input[type=submit],button,span.a-button-text,a.a-button-text')]
                    .filter(e => { const r = e.getBoundingClientRect(); return r.width > 2 && r.height > 2; })
                    .map(e => ((e.value || e.innerText || e.textContent || '') + '').trim()).filter(Boolean))()""") or []
                if any(FINAL.search(t) or re.match(r"^\s*continue\s*$", t, re.I) for t in final):
                    break
                time.sleep(0.5)
            fin = [t for t in final if FINAL.search(t)]
            if fin:
                summary = s.read("(document.querySelector('main, [role=main], .a-container') || document.body).innerText.slice(0, 1500)") or ""
                log(final_button=fin[0], page_text=summary[:900], t=round(time.time() - t0, 1))
                if not a.submit:
                    log(stopped="dry run: final button NOT pressed")
                    if a.save:
                        log(saved=s.save("amazon.com", a.save, note="recorded by amazon_return.py (dry run, stops before Confirm)"))
                    return
                must(s.act("click", sel="input[type=submit],button,span.a-button-text,a.a-button-text",
                           text="^\\s*" + re.escape(fin[0]) + "\\s*$"), "submit")
                time.sleep(3)
                log(done=True, url=s.sense()["url"], text=s.text(1200)[:900], t=round(time.time() - t0, 1))
                return
            # "How can we make it right?" defaults to REPLACE (memo b72e2fab). Choose the
            # resolution explicitly -- a return that silently becomes a replacement is
            # the expensive mistake here.
            body = s.read("(document.querySelector('main, [role=main], .a-container') || document.body).innerText") or ""
            if re.search(r"How can we make it right", body, re.I) and a.resolution not in chosen:
                want = {"refund": r"^\s*Refund to your original payment method", "replace": r"^\s*Replace with the exact same item"}[a.resolution]
                r = s.act("click", sel="input[type=radio], label, a, span, div[role=radio]", text=want)
                log(resolution=a.resolution, ok=r.get("ok"))
                must(r, "choose " + a.resolution)
                chosen.add(a.resolution)
                time.sleep(1)
                continue
            sig = s.read("document.body.innerText.length + '|' + location.href")
            if page and sig == last_sig:
                # Continue changed nothing: the page wants a choice first. Say which.
                log(failed="Continue had no effect -- this page needs a choice", text=(s.read("(document.querySelector('main, [role=main], #a-page > .a-container, .a-container') || document.body).innerText.slice(0, 1400)") or "")[:1400],
                    choices=s.read("[...document.querySelectorAll('input[type=radio]')].filter(r => r.getClientRects().length)"
                                   ".map(r => ((r.closest('label') || r.parentElement).innerText || '').trim().slice(0, 80) + (r.checked ? ' [x]' : ''))"))
                raise SystemExit(2)
            last_sig = sig
            cont = [t for t in final if re.match(r"^\s*continue\s*$", t, re.I)]
            if not cont:
                log(failed="neither Continue nor a final button", buttons=final[:15])
                raise SystemExit(2)
            must(s.act("click", sel="span.a-button-text,input[type=submit],button", text="^\\s*Continue\\s*$"),
                 f"continue page {page}")
            time.sleep(1.5)
            log(page=page + 1, url=s.sense()["url"], t=round(time.time() - t0, 1))
        log(failed="too many pages")
        raise SystemExit(2)


if __name__ == "__main__":
    main()
