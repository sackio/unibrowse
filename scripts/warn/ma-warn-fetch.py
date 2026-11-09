#!/usr/bin/env python3
"""Monthly Massachusetts WARN XLSX refresh -> apis/warn/data/ma_raw/ma_warn_fyNN.xlsx, no model in the loop.

mass.gov 403s plain scripts, so a unibrowse sidecar loads the WARN page, every "FYnn WARN Report"
XLSX link is fetched by the browser (browser_fetch_to_server), and the bytes are copied over the
matching ma_warn_fyNN.xlsx. A new fiscal year (e.g. FY27) is picked up automatically when posted.

Consumer: thread-apis-1's `warn ma()` parser.  Cron (office): 30 6 1 * *
"""
import glob, json, os, re, shutil, sys, time, urllib.request

MCP = os.environ.get("UNIBROWSE_MCP", "http://localhost:9010/mcp")
PAGE = "https://www.mass.gov/info-details/worker-adjustment-and-retraining-notification-act-warn"
OUT = os.environ.get("MA_WARN_OUT", "/mnt/nas/data/code/apis/warn/data/ma_raw")
STORE = "/mnt/nas/data/files/unibrowse-fetched"
DEST = "apis-warn-ma"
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
    with urllib.request.urlopen(urllib.request.Request(MCP, data=json.dumps(body).encode(), headers=h), timeout=timeout) as r:
        sid = r.headers.get("mcp-session-id") or sid
        raw = r.read().decode()
    if id_ is None or not raw.strip():
        return None
    if raw.lstrip().startswith("{"):
        return json.loads(raw)
    for line in raw.splitlines():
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


LINKS_JS = ("JSON.stringify(Array.from(document.querySelectorAll('a[href]'))"
            ".filter(a=>/\\/doc\\/.*\\/download/.test(a.getAttribute('href'))&&/WARN/i.test(a.innerText))"
            ".map(a=>[a.innerText.replace(/\\s+/g,' ').trim(),a.href]))")


def main():
    rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "ma-warn-fetch", "version": "1"}})
    rpc("notifications/initialized", id_=None)
    launch = json.loads(tool("browser_launch_isolated_chrome", {
        "profileName": "mass-gov", "freshProfile": False, "headless": True, "url": PAGE, "agent": "ma-warn-cron", "max_tokens": 2000}, timeout=330))
    ext, tab = launch.get("extensionId"), launch.get("tabId")
    if not (ext and tab):
        raise RuntimeError("launch did not register/attach: " + json.dumps(launch)[:300])
    try:
        time.sleep(8)
        raw = tool("browser_evaluate", {"extensionId": ext, "tabTarget": tab, "expression": LINKS_JS})
        links = json.loads(json.loads(raw) if raw.startswith('"') else raw)
        if not links:
            raise RuntimeError("no WARN XLSX links found on page")
        os.makedirs(OUT, exist_ok=True)
        done = []
        for text, url in links:
            m = re.search(r"FY\s*(\d{2})\b", text)
            if not m:
                print("skip (no FY in link text):", text, file=sys.stderr)
                continue
            meta = json.loads(tool("browser_fetch_to_server", {"extensionId": ext, "tabTarget": tab, "url": url,
                                                               "destination": DEST, "label": "ma-warn-cron"}))
            if "spreadsheet" not in meta.get("contentType", "") or meta.get("bytes", 0) < 2000:
                raise RuntimeError(f"{text}: not an XLSX ({meta.get('contentType')}, {meta.get('bytes')} bytes)")
            src = os.path.join(STORE, DEST, meta["storedName"])
            dst = os.path.join(OUT, f"ma_warn_fy{m.group(1)}.xlsx")
            shutil.copyfile(src, dst + ".tmp")
            os.replace(dst + ".tmp", dst)
            os.remove(src)
            done.append(f"fy{m.group(1)}:{meta['bytes']}")
        print(f"{time.strftime('%F %T')} wrote {len(done)} files -> {OUT}: {' '.join(done)}")
    finally:
        try:
            tool("browser_close_isolated_chrome", {"extensionId": ext, "caller": "ma-warn-cron"})
        except Exception as e:
            print("close failed:", e, file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"{time.strftime('%F %T')} FAILED: {e}", file=sys.stderr)
        sys.exit(1)
