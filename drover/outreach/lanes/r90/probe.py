# probe.py <url>...: open each URL in the VPN browser tab, wait, report captcha widgets, fee text and form fields (read-only)
import json,sys,time,urllib.request
B='http://localhost:9010/mcp'; H={'content-type':'application/json','accept':'application/json, text/event-stream'}; EXT='ext_2b7e150d-6711-4525-b3c0-33c137896271'
def post(body,sid=None):
    h=dict(H)
    if sid: h['mcp-session-id']=sid
    r=urllib.request.urlopen(urllib.request.Request(B,json.dumps(body).encode(),h),timeout=120); return r.headers.get('mcp-session-id'),r.read().decode()
sid,_=post({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'probe','version':'1'}}})
post({'jsonrpc':'2.0','method':'notifications/initialized'},sid)
def call(name,args):
    _,o=post({'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':name,'arguments':dict(args,extensionId=EXT)}},sid)
    for l in o.splitlines():
        if l.startswith('data:'): o=l[5:]
    return json.loads(o)['result']['content'][0]['text']
JS=r"""(()=>{const t=document.body.innerText.replace(/\s+/g,' ');const caps=[...document.querySelectorAll('iframe')].map(f=>f.src).filter(s=>/recaptcha|hcaptcha|turnstile|challenges.cloudflare|arkose|funcaptcha/.test(s)).map(s=>s.slice(0,60)+' '+((s.match(/size=[a-z]+/)||[''])[0]));const fee=(t.match(/.{0,80}(\$ ?\d+[^ ]* (fee|deposit)|deposit|sign-?up fee).{0,80}/i)||[''])[0];return JSON.stringify({u:location.href,title:document.title,caps,fee,fields:[...document.querySelectorAll('input,select')].filter(e=>e.offsetParent&&e.type!='hidden').map(e=>e.name||e.id||e.placeholder).slice(0,20),text:t.slice(0,300)})})()"""
for u in sys.argv[1:]:
    try:
        call('browser_navigate',{'url':u,'tabTarget':'629459580'}); time.sleep(9); print(call('browser_evaluate',{'expression':JS,'tabTarget':'629459580'})[:1200])
    except Exception as e: print(u,'ERR',e)
