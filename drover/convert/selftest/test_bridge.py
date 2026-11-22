"""Bridge self-test: every write primitive against convert/selftest/index.html, served over http.
  python3 convert/selftest/test_bridge.py http://<host>:8000/index.html <scratch-profile>
Read the output: every entry in the page log must be trusted (true)."""
import sys,json,subprocess,os
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),"..","..","flows"))
import bridge; from live import Live
CONV=bridge.CONV
def br(code,kind="page"):
    p=subprocess.run(["docker","run","-i","--rm","-v",CONV+":/c:ro","node:22-alpine3.24","node","--input-type=module","-e","import {bridge} from '/c/bridge.mjs';let d='';for await(const x of process.stdin)d+=x;process.stdout.write(JSON.stringify(bridge(d)))"],input=code,capture_output=True,text=True)
    if p.returncode: raise SystemExit(p.stderr[-500:])
    return json.loads(p.stdout)
T={
"type+branch+timer": """(params) => { const q=document.querySelector('#q'); q.focus(); q.value=''; let i=0; return new Promise(res=>{ const iv=setInterval(()=>{ if(i<params.t.length){ q.value += params.t[i]; q.dispatchEvent(new Event('input',{bubbles:true})); i++; } else { clearInterval(iv); setTimeout(()=>{ if(q.value.length>3){ document.querySelector('[data-k=two]').click(); } else { document.querySelector('[data-k=one]').click(); } res({v:q.value}); },100);} },20); }); }""",
"loop+skip-disabled": """() => { let n=0; document.querySelectorAll('.b').forEach(b=>{ if(!b.disabled){ b.click(); n++; } }); return n; }""",
"select+check+native setter": """() => { const s=document.querySelector('#s'); s.value='b'; s.dispatchEvent(new Event('change',{bubbles:true})); const c=document.querySelector('#c'); if(!c.checked) c.checked=true; const i=document.querySelector('[name=n]'); const set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set; set.call(i,'hi there'); i.dispatchEvent(new Event('input')); const o={value:1}; o.value=5; return {s:s.value,c:c.checked,n:i.value,o:o.value}; }""",
"helper+dropdown+pointer events": """async (p) => { const sleep=ms=>new Promise(r=>setTimeout(r,ms)); const pick=async t=>{ const e=[...document.querySelectorAll('[role=option]')].find(x=>x.textContent.trim()===t); if(!e) return {error:'none'}; for (const ty of ['pointerdown','mousedown','mouseup']) e.dispatchEvent(new MouseEvent(ty,{bubbles:true})); e.click(); return {ok:t}; }; document.querySelector('#open')?.click(); await sleep(700); return await pick(p.o); }""",
"submit": """() => { document.querySelector('#f').requestSubmit(); return 1; }""",
"iframe+scroll": """async () => { const f=document.querySelector('iframe'); f.contentDocument.querySelector('#ib').click(); const sc=document.querySelector('#sc'); sc.scrollTop=sc.scrollHeight; await new Promise(r=>setTimeout(r,500)); return sc.scrollTop>0; }""",
"refuse POST": """async () => { try { await fetch('/x',{method:'POST'}); return 'sent'; } catch(e){ return 'caught '+e.message; } }""",
"refuse synthetic": """() => { window.dispatchEvent(new PopStateEvent('popstate')); return 1; }""",
"nav": """() => { window.location.href='/index.html?n=2'; return 1; }""",
}
R="""async (params, ctx) => { const r=await ctx.evaluate((k)=>{const b=document.querySelector('[data-k='+k+']').getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2}},[params.k]); await ctx.realisticClick(r.x,r.y); await ctx.evaluate(()=>{document.querySelector('#q').click()}); await ctx.realisticType('abc'); await ctx.pressKey('Tab'); await ctx.waitForUrl('index'); const v=await ctx.evaluate("document.querySelector('#q').value"); return {v}; }"""
url=sys.argv[1]; prof=sys.argv[2]
with Live(prof,"unibrowse") as s:
    s.nav(url)
    for n,c in T.items():
        b=br(c); r=bridge.run_page(s,b["js"],[{"t":"hello","o":"Beta"}],log=lambda m:None)
        print(n,json.dumps(r)[:300], s.read("document.documentElement.dataset.log"),flush=True)
        s.read("1")
    s.nav(url)
    print("routine",bridge.run_routine(s,"r",R,{"k":"one"},None,log=lambda m:None), s.read("document.documentElement.dataset.log"))
    print("main",s.op("eval_main",expr="(()=>window.__APOLLO_STATE__.x)()"), s.op("eval",expr="typeof window.__APOLLO_STATE__"))
    print("stop",bridge.run_page(s,br("() => { document.querySelector('#f button').click() }")["js"],[],stop=__import__("re").compile("send",2),log=lambda m:None))
