# ptype.py <display> <textfile>: type paragraphs at human pace via XTEST into the focused editor, Return between paragraphs
import sys,time,subprocess
sys.path.insert(0,'/mnt/nas/data/code/unibrowse/scripts'); import humanmotion as hm
D,F=sys.argv[1],sys.argv[2]; X=['docker','exec','-e','DISPLAY='+D,'unibrowse-chromium-host-chrome','xdotool']
ASC=str.maketrans({'’':"'",'‘':"'",'“':'"','”':'"','—':'-','–':'-',' ':' '})
P=[p.strip() for p in open(F).read().translate(ASC).split('\n\n') if p.strip()]
for i,p in enumerate(P):
    for o in hm.type_program(p,hm.MotionConfig(),sensitive=False):
        time.sleep(o['delay'])
        if o['op']=='backspace': subprocess.run(X+['key','--clearmodifiers','BackSpace'])
        else: subprocess.run(X+['type','--clearmodifiers','--delay','0','--',o['char']])
    if i<len(P)-1: time.sleep(0.8); subprocess.run(X+['key','Return'])
print('typed',len(P),'paragraphs')
