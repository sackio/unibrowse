#!/usr/bin/env python3
"""Reddit warm-up slot runner (business.seo batches, posted through drover on old.reddit).

Slots come from the `## <date> batch` section of warmup-drafts.md. Each slot heading reads
    ### <user> → r/<sub>/<id> at HH:MM              (top-level comment on a thread)
    ### <user> → r/<sub>/comments/<id> at HH:MM     (same)
    ### <user> → NEW POST in r/<sub> at HH:MM       (text post: first line title, rest body)
    ### <user> → reply to t1_<c> (r/<sub>, on our t1_<ours>) on <date> at HH:MM
    ### <user> → r/<sub>/<id> REPLY to t1_<c> (<author>) at HH:MM   (reply to comment c in thread id)
                                                     (reply to comment c; its thread is the one our
                                                      t1_<ours> was POSTED in, found from this file)
and its text is the lines under it, up to the first `- ` log line or next heading.
The text is taken verbatim from the file, never retyped.

usage: reddit-slot.py <date> list           slots found for that date
       reddit-slot.py <date> read <n>       read pass: logged-in user, post, existing comments
       reddit-slot.py <date> post <n>       post it; log "- <stamp>: POSTED by unibrowse ...: <id>." under the heading
       reddit-slot.py <date> run [n ...]    sleep until each slot's time (America/New_York) and post it

Slots that already carry a POSTED/SKIPPED log line are skipped by `run`.
Write a SKIPPED line yourself for a slot the read pass rules out.
"""
import datetime, json, pathlib, re, subprocess, sys, tempfile, time
from zoneinfo import ZoneInfo

MD = pathlib.Path('/mnt/nas/data/code/business/seo/reddit/warmup-drafts.md')
DROVER = '/mnt/nas/data/code/drover/drover/flows/drover'
SHOTS = '/mnt/nas/data/.secrets/drover-profiles/{}-shots'
PROFILES = {  # reddit username -> drover profile
    'Individual_Grape2039': 'reddit-individualgrape',
    'asymptoticomelette': 'reddit-asymptoticomelette',
    'Willing-Reading': 'reddit-willing-reading',
    'Plastic_Swing': 'reddit-plastic-swing',
    'friendlyghostchili': 'reddit-friendlyghostchili',
    # personas (business.seo, 2026-11-29); pinned exits live in drover profiles.json
    'NoraWhitlock27': 'persona-mystery',   # us12529 Portland
    'KevinAshdown41': 'persona-cooking',   # us12534 Cheyenne
    'MiraCalloway58': 'persona-code',      # us5834 New York
    'GretaHolloway63': 'persona-aquariums',  # us11702
    'DerekPalmquist44': 'persona-fantasyfootball',  # us12289
    'SamirOkafor19': 'persona-homeauto',  # us6828
    'MarcusDellwood34': 'persona-entrepreneur',  # us5846 (45.144.113.153)
    'OwenHartsell52': 'persona-solar',  # us11700
    'TessaMarlowe36': 'persona-algotrading',  # us5833
    'JonahRiverton71': 'persona-predictionmarkets',  # us11695
    'CalebWinthrop27': 'persona-drones',  # us5819 (12-09; us14205 not in gluetun's list)
    'NoraEastbrook64': 'persona-mapstowns',  # us6827 (12-09; us14287 not in gluetun's list)
    'IvyMarchetti39': 'persona-flashfiction',  # us8360
    'LenaHartwick58': 'persona-youtube',  # us11709 (12-09; us14331 not in gluetun's list)
    'LucasAshby62': 'persona-tvshows',  # us5836
    'MilesPennick68': 'persona-gardening',  # us5831
    'NathanPetrie51': 'persona-pchardware',  # us5835 (12-07 fresh Proton, p0xq)
    'MilesWexley27': 'persona-appliancerepair',  # us8376 (12-09; us14199/us14293 not in gluetun's list, earlier us6828) (12-07, thread-business-16 p0yh)
    'RubyDunmore31': 'persona-electronics',  # us12288 (12-07, thread-business-16 p0yh)
    'ClaraHalvorsen29': 'persona-energysaving',  # us8372 (12-07, thread-business-16 p0yh)
    'PriyaAshcombe71': 'persona-seo',  # us8367 (12-08, thread-business-16)
    'JennaHollis53': 'persona-gifts',  # us6823 (12-08, thread-business-16)
    'GrantBurrows35': 'persona-navalhistory',  # us11707 (12-08, thread-business-16)
    'DylanHollis53': 'persona-genealogy',  # us6949 (12-08, thread-business-16)
}
TZ = ZoneInfo('America/New_York')
HEAD = re.compile(r'^### (\S+) → (?:NEW POST in )?r/(\w+)(?:/(?:comments/)?(\w+))? at (\d{1,2}):(\d{2})\b')
REPLY = re.compile(r'^### (\S+) → reply to t1_(\w+) \(r/(\w+), on our (t1_\w+)\)(?: on (\d{4}-\d{2}-\d{2}))? at (\d{1,2}):(\d{2})\b')
# business.seo 12-09: "### <user> → r/<sub>/<id> REPLY to t1_<c> (<author>) at HH:MM" -- thread given directly
REPLY2 = re.compile(r'^### (\S+) → r/(\w+)/(?:comments/)?(\w+) reply to t1_(\w+)\b.*? at (\d{1,2}):(\d{2})\b', re.I)
ME = "(document.querySelector('span.user > a')||{}).innerText"


def thread_of(ours, lines):
    """The thread id our comment `ours` was POSTED in: the slot heading above its log line."""
    for i, l in enumerate(lines):
        if 'POSTED' in l and ours in l:
            for h in reversed(lines[:i]):
                m = HEAD.match(h)
                if m:
                    return m.group(3)
                if h.startswith('### '):
                    break
    sys.exit(f'cannot find the thread our {ours} was posted in')


def slots(date):
    lines = MD.read_text().split('\n')
    try:
        start = next(i for i, l in enumerate(lines) if l.startswith(f'## {date} batch'))
    except StopIteration:
        sys.exit(f'no "## {date} batch" section in {MD}')
    out = []
    for i in range(start + 1, len(lines)):
        if lines[i].startswith('## '):
            break
        m, r, r2 = HEAD.match(lines[i]), REPLY.match(lines[i]), REPLY2.match(lines[i])
        if not (m or r or r2):
            continue
        body, logs = [], []
        for l in lines[i + 1:]:
            if l.startswith(('### ', '## ')):
                break
            (logs if l.startswith('- ') else body).append(l)
        parent = None
        if r2:
            user, sub, tid, parent, hh, mm = r2.groups()
            day = None
        elif r:
            user, parent, sub, ours, day, hh, mm = r.groups()
            tid = thread_of(ours, lines)
        else:
            user, sub, tid, hh, mm = m.groups()
            day = None
        out.append(dict(n=len(out) + 1, head=lines[i], user=user, prof=PROFILES.get(user), sub=sub, tid=tid, parent=parent,
                        at=datetime.datetime.combine(datetime.date.fromisoformat(day or date),
                                                     datetime.time(int(hh), int(mm)), TZ),
                        text='\n'.join(body).strip(), done=any(re.search(r'POSTED|SKIPPED', l) for l in logs)))
    return out


def steps_for(s, mode):
    user, text = s['user'], s['text']
    if s.get('parent'):
        c = s['parent']
        url = f"https://old.reddit.com/r/{s['sub']}/comments/{s['tid']}/_/{c}/"
        if mode == 'read':
            js = ("(()=>{const p=document.querySelector('#thing_t1_%s');"
                  "const r=p?[...p.querySelectorAll(':scope > .child div.comment')].map(c=>c.dataset.author+': '+(c.querySelector('.md')||{}).innerText):[];"
                  "return JSON.stringify({parent:p?p.dataset.author+': '+(p.querySelector('.md')||{}).innerText.slice(0,600):null,me:%s,replies:r})})()" % (c, ME))
            return [{"do": "nav", "url": url}, {"do": "wait", "seconds": 3}, {"do": "eval", "js": js, "as": "t", "write": "/out/read.txt"}]
        ta = "#thing_t1_%s > .child form.usertext textarea[name=text]" % c
        return [{"do": "nav", "url": url}, {"do": "wait", "seconds": 3},
                {"do": "expect", "sel": "span.user > a", "value": user},
                {"do": "click", "sel": "#thing_t1_%s > .entry ul.flat-list a[onclick*=reply]" % c}, {"do": "wait", "seconds": 1},
                {"do": "click", "sel": ta},
                {"do": "type", "text": text, "sel": ta}, {"do": "expect", "sel": ta, "value": text},
                {"do": "click", "sel": "#thing_t1_%s > .child form.usertext button[type=submit]" % c}, {"do": "wait", "seconds": 6},
                {"do": "eval", "js": "(()=>{const c=[...document.querySelectorAll('#thing_t1_%s > .child div.comment')].filter(d=>d.dataset.author==='%s');return c.length?c[c.length-1].dataset.fullname:null})()" % (c, user),
                 "as": "id", "write": "/out/id.txt"},
                {"do": "shot", "path": "/out/post.png"}]
    if s['tid']:
        url = f"https://old.reddit.com/r/{s['sub']}/comments/{s['tid']}/"
        if mode == 'read':
            js = ("(()=>{const t=document.querySelector('div.sitetable.linklisting div.thing');"
                  "const r=[...document.querySelectorAll('div.commentarea div.comment')].map(c=>c.dataset.author+': '+(c.querySelector('.md')||{}).innerText);"
                  "return JSON.stringify({deleted:!t||/\\[deleted\\]|\\[removed\\]/.test(t.innerText.slice(0,400)),locked:!!document.querySelector('.locked-tagline,.archived-infobar'),me:%s,post:t?t.innerText.slice(0,900):null,comments:r})})()" % ME)
            return [{"do": "nav", "url": url}, {"do": "wait", "seconds": 3}, {"do": "eval", "js": js, "as": "t", "write": "/out/read.txt"}]
        ta = "div.commentarea > form.usertext textarea[name=text]"
        return [{"do": "nav", "url": url}, {"do": "wait", "seconds": 3},
                {"do": "expect", "sel": "span.user > a", "value": user}, {"do": "click", "sel": ta},
                {"do": "type", "text": text, "sel": ta}, {"do": "expect", "sel": ta, "value": text},
                {"do": "click", "sel": "div.commentarea > form.usertext button[type=submit]"}, {"do": "wait", "seconds": 6},
                {"do": "eval", "js": "(()=>{const c=[...document.querySelectorAll('div.comment')].filter(d=>d.dataset.author==='%s');return c.length?c[c.length-1].dataset.fullname:null})()" % user,
                 "as": "id", "write": "/out/id.txt"},
                {"do": "shot", "path": "/out/post.png"}]
    title, _, body = text.partition('\n')
    body = body.strip()
    url = f"https://old.reddit.com/r/{s['sub']}/submit?selftext=true"
    if mode == 'read':
        js = ("(()=>JSON.stringify({me:%s,title:!!document.querySelector('textarea[name=title],input[name=title]'),"
              "rules:(document.querySelector('.submit_text,.content .md')||{}).innerText?.slice(0,1200)}))()" % ME)
        return [{"do": "nav", "url": url}, {"do": "wait", "seconds": 3}, {"do": "eval", "js": js, "as": "t", "write": "/out/read.txt"}]
    tsel, bsel = "textarea[name=title]", "#text-field textarea[name=text], textarea[name=text]"
    return [{"do": "nav", "url": url}, {"do": "wait", "seconds": 3},
            {"do": "expect", "sel": "span.user > a", "value": user},
            {"do": "click", "sel": tsel}, {"do": "type", "text": title, "sel": tsel}, {"do": "expect", "sel": tsel, "value": title},
            {"do": "click", "sel": bsel}, {"do": "type", "text": body, "sel": bsel},
            {"do": "click", "sel": "button[name=submit]"}, {"do": "wait", "seconds": 8},
            {"do": "eval", "js": "(()=>{const m=location.pathname.match(/comments\\/(\\w+)/);return m?'t3_'+m[1]:location.href})()",
             "as": "id", "write": "/out/id.txt"},
            {"do": "shot", "path": "/out/post.png"}]


def log_line(head, line):
    lines = MD.read_text().split('\n')
    j = lines.index(head) + 1
    while j < len(lines) and not lines[j].startswith(('### ', '## ')):
        j += 1  # end of this slot's block
    while lines[j - 1].strip() == '':
        j -= 1  # insert after the last text or log line, ahead of the trailing blank lines
    lines.insert(j, line)
    MD.write_text('\n'.join(lines))


def do(s, mode):
    if not s['prof']:
        sys.exit(f"no drover profile mapped for {s['user']}; add it to PROFILES")
    shots = pathlib.Path(SHOTS.format(s['prof']))
    for f in ('id.txt', 'read.txt'):
        (shots / f).unlink(missing_ok=True)
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as f:
        json.dump(steps_for(s, mode), f)
    # Human-cadence typing runs ~1 char/s, so a flat 180s run timeout killed a 648-char comment
    # mid-type (2026-11-29 11:00 slot). Scale the budget with the text.
    budget = 240 + (int(1.5 * len(s['text'])) if mode == 'post' else 0)
    try:
        r = subprocess.run([DROVER, 'run', s['prof'], '--seat', 'unibrowse', '--steps', f.name, '--timeout', str(budget)],
                           capture_output=True, text=True, timeout=budget + 420)  # + drover's up-to-300s slot wait and exit start
    except subprocess.TimeoutExpired as e:
        # 12-05 slot 1 hung 1569s and the uncaught timeout killed `run`, so slots 2-10 never fired.
        # Report it and let the caller move to the next slot. No log line: the slot stays open for a retry.
        out = (e.stdout or b'')[-1500:] if isinstance(e.stdout, bytes) else (e.stdout or '')[-1500:]
        err = (e.stderr or b'')[-800:] if isinstance(e.stderr, bytes) else (e.stderr or '')[-800:]
        print('TIMEOUT', s['user'], out, err, flush=True)
        return ''
    finally:
        pathlib.Path(f.name).unlink(missing_ok=True)
    print(r.stdout[-1500:], r.stderr[-800:])
    if mode == 'read':
        p = shots / 'read.txt'
        print(p.read_text()[:4000] if p.exists() else 'NO read.txt')
        return
    idf = shots / 'id.txt'
    pid = idf.read_text().strip().strip('"') if idf.exists() else ''
    print('ID', pid or 'NONE')
    if pid.startswith(('t1_', 't3_')):
        log_line(s['head'], f"- {datetime.datetime.now(TZ):%Y-%m-%d %H:%M}: POSTED by unibrowse (drover, old.reddit): {pid}.")
        idf.unlink()
    return pid


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    date, mode, rest = sys.argv[1], sys.argv[2], [int(x) for x in sys.argv[3:]]
    ss = slots(date)
    if mode == 'list':
        for s in ss:
            print(s['n'], f"{s['at']:%H:%M}", s['user'], s['prof'] or 'NO-PROFILE', f"r/{s['sub']}/{s['tid'] or 'NEW'}",
                  'DONE' if s['done'] else 'open', len(s['text']), 'chars')
    elif mode in ('read', 'post'):
        do(ss[rest[0] - 1], mode)
    elif mode == 'run':
        for s in sorted((s for s in ss if not rest or s['n'] in rest), key=lambda s: s['at']):
            if s['done']:
                print('skip', s['n'], 'already logged'); continue
            wait = (s['at'] - datetime.datetime.now(TZ)).total_seconds()
            if wait > 0:
                print(f"slot {s['n']} sleeps {wait:.0f}s until {s['at']:%H:%M}", flush=True); time.sleep(wait)
            print('slot', s['n'], 'ID', do(s, 'post') or 'NONE', flush=True)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
