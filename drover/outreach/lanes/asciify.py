# asciify.py <rows.tsv>: in-place ASCII swap of typographic punctuation (business-3 10-31 10:47) so
# every character is typeable over XTEST. Wording unchanged. Prints residual non-ASCII count.
import sys,re
M={'’':"'",'‘':"'",'“':'"','”':'"','—':'-','–':'-','·':'-','…':'...',' ':' '}
p=sys.argv[1]; s=open(p,encoding='utf-8').read()
t=s.translate(str.maketrans({k:v for k,v in M.items() if len(v)==1})).replace('…','...').replace('\u00a2',' cents')  # unibrowse 12-10: er: award rows ('14.69\u00a2 a kWh') were all held
L=t.split('\n'); keep=[L[0]]+[l for l in L[1:] if not re.search(r'[^\x00-\x7f]',l)]
held=[l for l in L[1:] if re.search(r'[^\x00-\x7f]',l)]
# rows still holding non-ASCII (é, ö...) are HELD: XTEST keysyms drop them (measured 10-31: 1 of 3 é lost)
open(p,'w',encoding='utf-8').write('\n'.join(keep))
for l in held: sys.stderr.write('asciify HELD: '+l.split('\t')[0]+'\n')
left=sorted(set(re.findall(r'[^\x00-\x7f]',t)))
sys.stderr.write(f"asciify: {sum(s.count(k) for k in M)} swapped, residual non-ASCII {left}, {len(held)} rows held\n")
