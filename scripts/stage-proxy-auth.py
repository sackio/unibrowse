#!/usr/bin/env python3
"""Lease a US vpn-proxy exit and stage its credentials into a running unibrowse browser
via browser_stage_proxy_auth over /mcp, so the password never reaches argv, stdout or a transcript.
Usage: scripts/stage-proxy-auth.py <extensionId>   (run on office; renews/reuses the shared US lease)"""
import json,re,subprocess,sys,urllib.request
from urllib.parse import urlsplit
out=subprocess.run(['vpn-proxy','lease','us','1440'],capture_output=True,text=True,timeout=60).stdout
u=urlsplit(re.search(r'http://\S+@\S+',out).group(0))
B='http://localhost:9010/mcp'; H={'Content-Type':'application/json','Accept':'application/json, text/event-stream'}
def post(body,sid=None):
    h=dict(H); 
    if sid: h['mcp-session-id']=sid
    r=urllib.request.urlopen(urllib.request.Request(B,json.dumps(body).encode(),h),timeout=90)
    return r.headers.get('mcp-session-id'), r.read().decode()
sid,_=post({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"unibrowse-stage","version":"1"}}})
post({"jsonrpc":"2.0","method":"notifications/initialized"},sid)
_,txt=post({"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"browser_stage_proxy_auth","arguments":{
 "extensionId":sys.argv[1],"proxy":f"http://{u.hostname}:{u.port}","proxyAuth":{"username":u.username,"password":u.password}}}},sid)
txt=txt.replace(u.password,'<pw>').replace(u.username,'<user>')
print(f"proxy {u.hostname}:{u.port}", txt[-600:])
