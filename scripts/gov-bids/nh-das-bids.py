#!/usr/bin/env python3
"""Daily NH Procurement open-bid list -> TSV, no model in the loop.

Akamai 403s plain HTTP to apps.das.nh.gov, so this drives a unibrowse sidecar browser
over MCP HTTP: launch persistent profile `gov-bids`, run stored macro `nh-das-open-bids`
(5249955e) in the loaded page, write the TSV atomically, close the browser.

Consumer: thread-business-14's 07:00 merge into freelance/bids/gov-queue.tsv.
Cron (office): 15 6 * * *  -> must land before 06:45 ET.
"""
import json, os, sys, time, urllib.request

MCP = os.environ.get("UNIBROWSE_MCP", "http://localhost:9010/mcp")
OUT = os.environ.get("NH_DAS_OUT", "/mnt/nas/data/code/freelance/bids/nh-das.tsv")
MACRO_ID = "5249955e-c9b8-4236-b485-ced0dac84ab3"
URL = "https://apps.das.nh.gov/NHProcurement/Bid"
PROFILE = "gov-bids"
HDR = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
sid = None


def rpc(method, params=None, id_=1, timeout=150):
    global sid
    body = {"jsonrpc": "2.0", "method": method}
    if id_ is not None:
        body["id"] = id_
    if params is not None:
        body["params"] = params
    h = dict(HDR)
    if sid:
        h["mcp-session-id"] = sid
    req = urllib.request.Request(MCP, data=json.dumps(body).encode(), headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        sid = r.headers.get("mcp-session-id") or sid
        raw = r.read().decode()
    if id_ is None or not raw.strip():
        return None
    if raw.lstrip().startswith("{"):
        return json.loads(raw)
    for line in raw.splitlines():  # SSE
        if line.startswith("data:"):
            return json.loads(line[5:])
    raise RuntimeError("unparseable MCP response: " + raw[:200])


def tool(name, args, timeout=150):
    res = rpc("tools/call", {"name": name, "arguments": args}, id_=int(time.time() * 1000) % 10**9, timeout=timeout)
    if "error" in res:
        raise RuntimeError(f"{name}: {res['error']}")
    text = "".join(c.get("text", "") for c in res["result"].get("content", []))
    if res["result"].get("isError"):
        raise RuntimeError(f"{name}: {text[:300]}")
    return text


def main():
    rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "nh-das-bids", "version": "1"}})
    rpc("notifications/initialized", id_=None)
    launch = json.loads(tool("browser_launch_isolated_chrome", {
        "profileName": PROFILE, "freshProfile": False, "headless": True, "url": URL, "agent": "nh-das-cron", "max_tokens": 2000}, timeout=330))
    ext, tab = launch.get("extensionId"), launch.get("tabId")
    if not (ext and tab):
        raise RuntimeError("launch did not register/attach: " + json.dumps(launch)[:300])
    try:
        time.sleep(8)
        out = tool("browser_execute_macro", {"id": MACRO_ID, "extensionId": ext, "tabTarget": tab, "agent": "nh-das-cron", "timeout_ms": 90000})
        res = json.loads(out)
        res = res.get("result", res)
        if not res.get("ok") or res.get("count", 0) == 0:
            raise RuntimeError("macro failed or empty: " + json.dumps(res)[:300])
        tmp = OUT + ".tmp"
        with open(tmp, "w") as f:
            f.write(res["tsv"])
        os.replace(tmp, OUT)
        print(f"{time.strftime('%F %T')} wrote {res['count']} open bids (total {res['total']}) -> {OUT}")
    finally:
        try:
            tool("browser_close_isolated_chrome", {"extensionId": ext, "caller": "nh-das-cron"})
        except Exception as e:
            print("close failed:", e, file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"{time.strftime('%F %T')} FAILED: {e}", file=sys.stderr)
        sys.exit(1)
