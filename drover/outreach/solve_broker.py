#!/usr/bin/env python3
"""Paid captcha solves for Drover pods, on the host, under the outreach lane's
ONE spend ledger and cap (Ben, #unibrowse-v2 2026-10-24 17:18; `unibrowse`:
one cap, one ledger, never a solve bought inside a pod).

  SOLVE_BUDGET=5.00 BROKER_TOKEN_FILE=… solve_broker.py [--port 18791]

POST /solve {url, kind, sitekey, action?, enterprise?}  with
  Authorization: Bearer <token>   →  {token, cost, field} | {error}

⛔ The cap is read from the ledger the v1 engine writes
(business/outreach/captcha-spend.tsv), summed on EVERY request, never cached:
a per-process total is the bug that ledger exists to stop. Solves in flight
are reserved at their worst-case price before they start, so concurrent pods
cannot overshoot. The ledger line format is the engine's own.
⛔ The 2Captcha key is read from its mode-600 file and never logged. The bearer
token keeps the rest of the LAN from spending it.
The task shapes mirror service_solve() in bin/captcha_solve.py.
"""
import argparse, json, os, pathlib, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CAPTCHA_ENV = pathlib.Path("/mnt/nas/data/code/scripts/2captcha/.env")
LEDGER = pathlib.Path(os.environ.get("SPEND_LEDGER", "/mnt/nas/data/code/business/outreach/captcha-spend.tsv"))
BUDGET = float(os.environ["SOLVE_BUDGET"])           # required: no default cap on someone else's money
DAILY = float(os.environ.get("SOLVE_DAILY", "3"))     # Ben a10n 11-28 21:23 #business via business: ~$3/day (was $2, 11-23); 2captcha v2 measured $0.00299/solve = ~1000/day
OUTCOMES = LEDGER.with_name("captcha-outcomes.tsv")   # ts, solve id, outcome, url  (or ts, RESUME, who, why)
WINDOW, FLOOR = 100, 0.5                              # pause if < 50% of the last 100 solves ended "submitted"
NOTIFY = os.environ.get("SOLVE_NOTIFY", "business")
WORST = 0.005                                         # reserve per solve in flight (v2 measured $0.00299)
TASKS = {"recaptcha-v2": "RecaptchaV2TaskProxyless", "recaptcha-invisible": "RecaptchaV2TaskProxyless",
         "recaptcha-v3": "RecaptchaV3TaskProxyless", "turnstile": "TurnstileTaskProxyless",
         "hcaptcha": "HCaptchaTaskProxyless"}
# hcaptcha: the 2captcha API doc Ben sent (docs/2captcha-api-v2-full.md) carries no
# hCaptcha spec, so it was omitted rather than guessed. HCaptchaTaskProxyless is
# confirmed by a live solve in captcha-spend.tsv ($0.00299, measured) and takes the
# same {websiteURL, websiteKey} shape as the others; its token lands in h-captcha-response.
FIELDS = {"turnstile": "cf-turnstile-response", "hcaptcha": "h-captcha-response"}
KEY = next(l.split("=", 1)[1].strip() for l in CAPTCHA_ENV.read_text().splitlines() if l.startswith("CAPTCHA_API_KEY="))
TOKEN = pathlib.Path(os.environ["BROKER_TOKEN_FILE"]).read_text().strip()
lock, inflight = threading.Lock(), [0]
# Per-lane daily reserve carved out of DAILY (thread-business-2 12-01: lcf keeps $0.50/day of the
# $3.00; other lanes may not touch it, lcf may still draw the shared rest). SOLVE_RESERVE="lcf=0.50".
# The lane comes from the request's "lane" (pods send $SOLVE_LANE) and is written as ledger column 6.
RESERVE = {k: float(v) for k, v in (x.split("=", 1) for x in os.environ.get("SOLVE_RESERVE", "lcf=0.50").split(",") if "=" in x)}
lane_inflight = {}


def spent_today(lane=None):
    day = time.strftime("%Y-%m-%d", time.gmtime())
    t = 0.0
    if LEDGER.exists():
        for line in LEDGER.read_text().splitlines():
            p = line.split("\t")
            if p[0].startswith(day) and (lane is None or (len(p) > 5 and p[5] == lane)):
                try:
                    t += float(p[1])
                except (IndexError, ValueError):
                    pass
    return t


def paused():
    """None, or why solving is paused. Ben via business 2026-11-23: pause on
    its own if under 50% of solves over any 100-solve window end in a
    submitted form. Counts only solves bought since the last RESUME line in
    the outcomes file (append "<ts>\tRESUME\t<who>\t<why>" to lift a pause).
    A solve with no reported outcome counts as NOT submitted: a caller that
    stops reporting must not keep spending."""
    resume_at, got = "", {}
    if OUTCOMES.exists():
        for line in OUTCOMES.read_text().splitlines():
            p = line.split("\t")
            if len(p) >= 3 and p[1] == "RESUME":
                resume_at = p[0]
            elif len(p) >= 3:
                got[p[1]] = p[2]
    ids = []
    if LEDGER.exists():
        for line in LEDGER.read_text().splitlines():
            p = line.split("\t")
            if len(p) >= 5 and p[0] > resume_at:
                ids.append(p[4])
    if len(ids) < WINDOW:
        return None
    last = ids[-WINDOW:]
    # The newest few may still be in their pod; give them the benefit of the doubt.
    sub = sum(1 for i in last if got.get(i) == "submitted") + sum(1 for i in last[-5:] if i not in got)
    if sub < FLOOR * WINDOW:
        return f"paused: {sub}/{WINDOW} recent solves ended in a submitted form (floor {int(FLOOR*100)}%)"
    return None


def notify(text):
    try:
        urllib.request.urlopen(urllib.request.Request("http://192.168.1.168:3030/messages", data=json.dumps(
            {"from": "drover-solve-broker", "to": NOTIFY, "content": text, "durable": True}).encode(),
            headers={"Content-Type": "application/json"}), timeout=10).read()
    except Exception:
        pass


told = {"paused": False, "daily": ""}


def spent():
    """This calendar month's spend (UTC). Ben accepted business/a0xd 2026-11-23:
    the cap is $SOLVE_BUDGET per month, not lifetime. Rows are stamped by
    time.strftime inside the container, which runs UTC."""
    month = time.strftime("%Y-%m", time.gmtime())
    total = 0.0
    if LEDGER.exists():
        for line in LEDGER.read_text().splitlines():
            p = line.split("\t")
            if not p[0].startswith(month):
                continue
            try:
                total += float(p[1])
            except (IndexError, ValueError):
                pass
    return total


def api(path, payload):
    # ⛔ 2Captcha returns transient 5xx (520 from its Cloudflare edge, 500) that
    # are not the task's verdict: on 2026-10-25 seven live rows ended `blocked`
    # on "HTTP Error 520/500" that a retry would have cleared. Retry a 5xx or a
    # transport error with backoff; a 4xx is a real client error, raised at once.
    # getTaskResult is a pure read; createTask on a 5xx did not create a task
    # (so a retry is not a double-charge), and the spend cap guards the rest.
    req = urllib.request.Request(f"https://api.2captcha.com/{path}", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    last = None
    for attempt in range(4):
        try:
            return json.loads(urllib.request.urlopen(req, timeout=60).read().decode())
        except urllib.error.HTTPError as e:
            if e.code < 500:
                raise
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
        time.sleep(1 << attempt)                      # 1, 2, 4, 8 s
    raise last


def solve(c):
    kind = c.get("kind")
    if kind not in TASKS or not c.get("sitekey") or not c.get("url"):
        raise ValueError(f"need url, sitekey and a kind in {sorted(TASKS)}")
    with lock:
        s = spent()
        if s + (inflight[0] + 1) * WORST > BUDGET:
            if not told.get("month"):
                told["month"] = True
                notify(f"drover-solve-broker: monthly cap reached (${s:.4f} of ${BUDGET:.2f} this month). Paid solves are stopped until next month.")
            raise ValueError(f"spend cap reached (${s:.4f} spent, {inflight[0]} in flight, cap ${BUDGET:.2f})")
        d = spent_today()
        lane = str(c.get("lane") or "")[:20]
        # What other lanes' reserves still hold back today (unspent, minus their solves in flight).
        held = sum(max(0.0, r - spent_today(l) - lane_inflight.get(l, 0) * WORST) for l, r in RESERVE.items() if l != lane)
        if d + (inflight[0] + 1) * WORST > DAILY - held:
            raise ValueError(f"daily cap reached (${d:.4f} today, cap ${DAILY:.2f}, ${held:.2f} reserved for {','.join(l for l in RESERVE if l != lane)})")
        why = paused()
        if why:
            if not told["paused"]:
                told["paused"] = True
                notify(f"drover-solve-broker {why}. No captcha is bought until someone fixes the cause and appends a RESUME line to {OUTCOMES}.")
            raise ValueError(why)
        told["paused"] = False
        inflight[0] += 1
        lane_inflight[lane] = lane_inflight.get(lane, 0) + 1
    try:
        task = {"type": TASKS[kind], "websiteURL": c["url"], "websiteKey": c["sitekey"]}
        if kind == "recaptcha-invisible":
            task["isInvisible"] = True
        if kind == "recaptcha-v3":
            task["minScore"] = 0.3
            if c.get("action"):
                task["pageAction"] = c["action"]
        if kind.startswith("recaptcha") and c.get("enterprise"):
            task["isEnterprise"] = True
        if c.get("proxy"):
            # Solve from the browser's own exit, so the site sees one IP for
            # the token and the post (Ben, ask unibrowse/a4s). Needs a proxy
            # 2Captcha can reach from the internet: a Nord SOCKS5 server.
            from urllib.parse import urlsplit
            p = urlsplit(c["proxy"])
            task.update(type=task["type"].replace("Proxyless", ""), proxyType=p.scheme.replace("socks5h", "socks5"),
                        proxyAddress=p.hostname, proxyPort=p.port, proxyLogin=p.username, proxyPassword=p.password)
        made = api("createTask", {"clientKey": KEY, "task": task})
        if made.get("errorId"):
            raise ValueError(f"createTask: {made.get('errorCode')} {made.get('errorDescription', '')}")
        for _ in range(36):
            time.sleep(5)
            got = api("getTaskResult", {"clientKey": KEY, "taskId": made["taskId"]})
            if got.get("errorId"):
                raise ValueError(f"getTaskResult: {got.get('errorCode')}")
            if got.get("status") == "ready":
                cost = float(got.get("cost") or 0)
                sid = f"{made['taskId']}"
                with LEDGER.open("a") as fh:      # a ledger we cannot write raises: no spending blind
                    fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime())}\t{cost:.5f}\t{task['type']}\t{c['url']}\t{sid}\t{lane}\n")
                sol = got.get("solution") or {}
                tok = sol.get("gRecaptchaResponse") or sol.get("token")
                if not tok:
                    raise ValueError(f"paid ${cost:.5f} but the solution had no token")
                return {"token": tok, "cost": cost, "field": FIELDS.get(kind, "g-recaptcha-response"), "id": sid}
        raise ValueError("not ready after 180s")
    finally:
        with lock:
            inflight[0] -= 1
            lane_inflight[lane] -= 1


class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *a):                   # the default would log nothing secret, but keep it quiet
        pass

    def do_POST(self):
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self.reply(403, {"error": "forbidden"})
        try:
            c = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if c.get("outcome"):              # the caller reports what the bought token led to
                with OUTCOMES.open("a") as fh:
                    fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime())}\t{str(c['outcome'])[:40]}\t"
                             f"{str(c.get('status', ''))[:20]}\t{str(c.get('url', ''))[:200]}\n")
                return self.reply(200, {"ok": True})
            if not c.get("lane") and self.path.startswith("/solve/"):   # lane by URL: needs no image rebuild
                c["lane"] = self.path[len("/solve/"):].strip("/")
            r = solve(c)
            print(time.strftime("%H:%M:%S"), "solved", c.get("kind"), c.get("url"), f"${r['cost']:.5f}", flush=True)
            self.reply(200, r)
        except Exception as e:
            print(time.strftime("%H:%M:%S"), "refused", str(e)[:200], flush=True)
            self.reply(200, {"error": str(e)[:300]})

    def reply(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18791)
    a = ap.parse_args()
    print(f"broker on :{a.port}, ledger {LEDGER} at ${spent():.4f} of ${BUDGET:.2f} this month, ${spent_today():.4f} of ${DAILY:.2f} today, {paused() or 'not paused'}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", a.port), H).serve_forever()
