# closure.py: files/dirs in the scratchpad reachable from the crontab's scratchpad entries
import re, os, subprocess, sys
S = sys.argv[1]; ct = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
pat = re.compile(r'(?:\$S|\$\{S\}|' + re.escape(S) + r')/([A-Za-z0-9_.-]+)')
seen, todo = set(), []
def add(n):
    if n and n not in seen and os.path.exists(f"{S}/{n}"): seen.add(n); todo.append(n)
for l in ct.splitlines():
    if S in l and not l.lstrip().startswith("#"):
        for n in pat.findall(l): add(n)
        m = re.search(r'lanecron\.sh ([a-z0-9 ]+)', l)
        if m: [add(x) for x in m.group(1).split()]
while todo:
    n = todo.pop(); p = f"{S}/{n}"
    files = [p] if os.path.isfile(p) else [f"{p}/{f}" for f in os.listdir(p) if f.endswith((".sh", ".py", ".yaml", ".json"))]
    for f in files:
        try: t = open(f, errors="ignore").read()
        except Exception: continue
        for x in pat.findall(t): add(x)
        for m in re.finditer(r'lanecron\.sh ([a-z0-9 ]+)', t): [add(x) for x in m.group(1).split()]
print(" ".join(sorted(seen)))
