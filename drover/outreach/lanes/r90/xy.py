# xy.py <display> <screenX> <screenY>: one human-paced XTEST click at absolute sidecar coords
import sys,time,subprocess
sys.path.insert(0,'/mnt/nas/data/code/unibrowse/scripts'); import humanmotion as hm
D,x,y=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); X=['docker','exec','-e','DISPLAY='+D,'unibrowse-chromium-host-chrome','xdotool']
o=subprocess.run(X+['getmouselocation','--shell'],capture_output=True,text=True).stdout; m=dict(l.split('=') for l in o.split() if '=' in l)
for sx,sy,dt in hm.steps(int(m.get('X',0)),int(m.get('Y',0)),x,y): subprocess.run(X+['mousemove',str(sx),str(sy)]); time.sleep(dt)
pre,hold=hm.press_timing(hm.MotionConfig()); time.sleep(pre); subprocess.run(X+['mousedown','1']); time.sleep(hold); subprocess.run(X+['mouseup','1']); print('clicked',x,y)
