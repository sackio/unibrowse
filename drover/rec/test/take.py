exec(open('/w/helpers.py').read()); ST['ep']=os.environ.get('NAME_','take') if 0 else EPN
def demo():
    use(pg); ST['x'],ST['y']=640,360
    rec('a'); cap(1,'Recorder test'); mv(300,200,0.8)
    for s in ('h1','a:visible'):
        b=pg.locator(s).first.bounding_box(); mv(b['x']+b['width']/2,b['y']+b['height']/2,0.6); spot(b['x'],b['y'],b['width'],b['height'],'Spot','below'); wait(1.2); unspot()
    for _ in range(8): pg.mouse.wheel(0,120); time.sleep(0.25)
    wait(0.6); pg.mouse.wheel(0,-2000); wait(0.5); clk(700,420,0.8,0.5); stop()
import os
pg.goto('https://pushbuild.com/free/scripts/zapier-vs-n8n-sheet-row-to-email/',wait_until='domcontentloaded'); time.sleep(4); take(demo); print(len(EV),pg.url)
