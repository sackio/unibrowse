import sys,time,json
exec(open('/mnt/nas/data/code/drover/drover/outreach/lanes/r90/probe.py').read().split('JS=')[0])
J=r"""(document.body.innerText.replace(/\s+/g,' ').split('Clear Filters')[1]||'')"""
for q in sys.argv[1:]:
    call('browser_navigate',{'url':'https://www.quora.com/search?q='+q.replace(' ','%20')+'&type=question','tabTarget':'629459580'}); time.sleep(6)
    print('##',q); print(json.loads(call('browser_evaluate',{'expression':J,'tabTarget':'629459580'}))[:900])
