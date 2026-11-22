import re, time, os, json, threading, http.server, functools
T='/d/rec/test'
class H(http.server.SimpleHTTPRequestHandler):
    def __init__(s,*a,**k): super().__init__(*a,directory=T,**k)
    def log_message(s,*a): pass
    def do_GET(s):
        if s.path.startswith('/page.html'):
            b=open(T+'/page.html').read().replace('FRAMEX','http://localhost:%d/frame.html?cross'%PORTX).encode()
            s.send_response(200);s.send_header('content-type','text/html');s.end_headers();s.wfile.write(b)
        else: super().do_GET()
srv=http.server.ThreadingHTTPServer(('0.0.0.0',0),H);PORTX=srv.server_port;threading.Thread(target=srv.serve_forever,daemon=True).start()
def R(k,f):
    try: v=f()
    except Exception as e: v='EXC '+type(e).__name__
    print(k+' = '+json.dumps(v,default=str))
log=lambda: pg.evaluate("()=>LOG.splice(0)")
rb=lambda b: b and {k:round(v) for k,v in b.items()}
pg.goto('http://127.0.0.1:%d/page.html'%PORTX); 
R('title',pg.title); R('btn',lambda:pg.get_by_role('button').count()); R('btnnames',lambda:pg.get_by_role('button').all_text_contents())
R('cont',lambda:pg.get_by_role('button',name='Continue').count()); R('contx',lambda:pg.get_by_role('button',name='Continue',exact=True).count()); R('contre',lambda:pg.get_by_role('button',name=re.compile('^Continue$')).count())
R('text',lambda:pg.get_by_text('test').count()); R('textx',lambda:pg.get_by_text('Leads',exact=True).count()); R('leadstab',lambda:pg.get_by_text('Leads tab',exact=True).count())
R('vis',lambda:pg.locator('[role=menuitem]:has-text("Apps Script") >> visible=true').count()); R('inv',lambda:pg.locator('[role=menuitem]:has-text("Apps Script")').count())
R('tq',lambda:pg.locator('text="Apps Script" >> visible=true').count()); R('tre',lambda:pg.locator('text=/^weekly/i').count()); R('dlg',lambda:pg.locator('[role=dialog] >> text="Drive API"').count())
R('filt',lambda:pg.locator('li').filter(has_text=re.compile(r'^\s*Weekly')).inner_text()); R('has',lambda:pg.locator('div').filter(has=pg.get_by_text('Drive API',exact=True)).last.get_attribute('role'))
R('lists',lambda:pg.locator('button[aria-label*="unct"], button:has-text("Popup")').count()); R('btnvis',lambda:pg.locator('button:visible').count()); R('nestvis',lambda:pg.locator('ul:visible li').count())
R('role2',lambda:pg.get_by_role('dialog').get_by_role('button',name='OK').count()); R('label',lambda:pg.get_by_label('Email address').get_attribute('id')); R('ph',lambda:pg.get_by_placeholder('info@').count())
R('shadow',lambda:pg.get_by_role('button',name='Shadow go').count()); R('shtext',lambda:pg.get_by_text('Shadow text').count()); R('heading',lambda:pg.get_by_role('heading',name='Recorder test page').count())
R('bb',lambda:rb(pg.locator('#box').bounding_box())); R('bbhid',lambda:pg.locator('button.hid').bounding_box()); R('strict',lambda:pg.locator('button').inner_text()); R('missing',lambda:pg.locator('#nope').inner_text(timeout=400)); R('isvisnone',lambda:pg.locator('#nope').is_visible())
R('dis',lambda:pg.locator('#dis').is_enabled()); R('clickdis',lambda:pg.locator('#dis').click(timeout=500))
R('click',lambda:(pg.get_by_role('button',name='Save project to Drive').click(),log())[1]); R('click2',lambda:(pg.get_by_role('button',name='Run the selected').click(),pg.get_by_role('button',name='Shadow go').click(),log())[2])
R('far',lambda:(pg.locator('#far').click(),log())[1]); R('scrolled',lambda:pg.evaluate('scrollY>200')); pg.evaluate('scrollTo(0,0)'); time.sleep(.3)
R('check',lambda:(pg.locator('#ck').check(),pg.locator('#ck').is_checked(),log())[1:]); R('sel',lambda:(pg.locator('#sel').select_option(index=1),pg.locator('#sel').select_option('Gamma'),log()))
R('fill',lambda:(pg.locator('#em').fill('a@b.co'),pg.locator('#em').input_value())[1]); R('fillce',lambda:(pg.locator('[contenteditable=true][aria-label="Body, required"]').fill('héllo — ok'),pg.locator('#ce').inner_text())[1])
log(); pg.locator('#ta').click(); pg.keyboard.type('Ab1!?\n"x" {y} — é',delay=5); R('typed',lambda:pg.locator('#ta').input_value()); R('keys',lambda:log()[:14])
pg.keyboard.press('Control+A'); pg.keyboard.press('Delete'); R('del',lambda:pg.locator('#ta').input_value()); pg.keyboard.press('Shift+Tab'); R('chord',log)
pg.keyboard.insert_text('zz'); 
R('clip',lambda:pg.evaluate("t=>{window.focus();return navigator.clipboard.writeText(t).then(()=>1)}",'line1\nline2')); pg.locator('#ta').click(); pg.keyboard.press('Control+V'); time.sleep(.4); R('paste',lambda:pg.locator('#ta').input_value())
pg.locator('#ta').press('Control+Home'); pg.keyboard.press('Enter'); R('enter',lambda:pg.locator('#ta').input_value()); log()
b=pg.locator('#box').bounding_box(); cx,cy=b['x']+40,b['y']+20; pg.mouse.move(cx,cy); pg.mouse.down()
for i in range(10): pg.mouse.move(cx+i*10,cy+i*5); time.sleep(.02)
pg.mouse.up(); time.sleep(.2); R('drag',lambda:(rb(pg.locator('#box').bounding_box()),log()))
pg.mouse.move(700,500); pg.mouse.wheel(0,250); time.sleep(.6); R('wheel',lambda:(log(),pg.evaluate('scrollY'))); pg.evaluate('scrollTo(0,0)'); time.sleep(.3)
pg.locator('h1').dblclick(); R('dbl',lambda:[x for x in log() if x.startswith('dbl')]); pg.locator('#b1').hover(); time.sleep(.2); R('hover',log)
R('dialog',lambda:(pg.locator('#al').click(),time.sleep(.3),log())[2])
R('frames',lambda:sorted(re.sub(r'.*/','',f.url) for f in pg.frames)); fs={f.url.split('?')[-1]:f for f in pg.frames}
R('fv',lambda:[fs['same'].evaluate('FV'),fs['cross'].evaluate('()=>FV')]); R('fl',lambda:pg.frame_locator('#x').get_by_role('button').inner_text())
R('fbb',lambda:[rb(fs[k].get_by_role('button').bounding_box()) for k in('same','cross')])
R('fclick',lambda:[(fs[k].get_by_role('button',name='Review permissions').click(),time.sleep(.2),fs[k].locator('button').inner_text())[2] for k in('same','cross')])
R('ffill',lambda:(fs['cross'].get_by_placeholder('Choose...').fill('q'),fs['cross'].locator('input').input_value())[1])
def pop(sel):
    with ctx.expect_page(timeout=8000) as np: pg.locator(sel).click()
    p=np.value; p.wait_for_load_state(); n=len(ctx.pages); u=p.url.split('?')[-1]; p.get_by_role('button').click(); t=p.title(); p.keyboard.press('Tab'); p.close(); return [u,n,t,p.is_closed(),len(ctx.pages)]
R('popup',lambda:pop('#pop')); R('tab',lambda:pop('#tab'))
R('newpage',lambda:(lambda p:(p.set_content('<h1>Hi <i>there</i></h1>'),p.locator('h1').inner_text(),p.close())[1])(ctx.new_page()))
R('ovl',lambda:pg.evaluate('typeof window.__pb')); R('webdriver',lambda:pg.evaluate('navigator.webdriver'))
R('badurl',lambda:pg.goto('http://127.0.0.1:1/',timeout=5000)); R('evalerr',lambda:pg.evaluate('nope.x')); R('evalobj',lambda:pg.evaluate('([a,b])=>({s:a+b,n:null})',[1,2])); R('evall',lambda:pg.evaluate("[1,2].map(x=>x*2)"))
pg.goto('http://127.0.0.1:%d/page.html'%PORTX); R('reload',lambda:(pg.evaluate('()=>{window.q=1}'),pg.reload(wait_until='domcontentloaded'),pg.evaluate('typeof q'))[2]); R('elev',lambda:pg.locator('h1').evaluate('(e,a)=>e.tagName+a','!')); R('elall',lambda:pg.locator('li').evaluate_all('els=>els.length'))
R('hash',lambda:(pg.goto(pg.url+'#zz'),pg.url.split('#')[-1])[1]); srv.shutdown()
