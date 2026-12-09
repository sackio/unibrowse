"""Daily cap on Pushbuild contact-form rows across r75f (pb:) and r75i (pbi:).

business ASSIGN 12-09 08:06 (campaign review, Ben #business 12-08 10:36 "cut or rewrite the weakest lane"):
pb forms 1,618 ok / 0 replies in 7d -> cut to 50/day. Cap lives in outreach data/pb-forms-cap (one int) so it
can change without a code edit; missing file = 50. Counts every pb/pbi row already in today's done files.
"""
import datetime, os, re

O = '/mnt/nas/data/code/business/outreach/data'


def is_pb(org):
    return org.startswith(('pb:', 'pbi:'))


def left(prefix):
    """Rows left today for one lane: r75f takes pb:, r75i takes pbi:, each half the cap, since their runs can overlap."""
    try:
        cap = int(open(f'{O}/pb-forms-cap').read().split()[0])
    except (OSError, ValueError, IndexError):
        cap = 50
    today = datetime.date.today().isoformat()
    n = 0
    for f in ('r75-forms-done.tsv', 'r75intl-forms-done.tsv'):
        try:
            for line in open(f'{O}/{f}', errors='replace'):
                p = line.split('\t', 2)
                if len(p) > 1 and p[0][:10] == today and p[1].startswith(prefix):
                    n += 1
        except OSError:
            pass
    return max(0, (cap + (prefix == 'pb:')) // 2 - n)


GARBLE = re.compile(r",(\\n\\n|\n\n)(Saw|Noticed|Looks like|I see) ")
GREET = re.compile(r"Hi [^,\\\n]{1,80},(\\n\\n|\n\n)")


def broken(msg):
    """A hook line spliced in after a comma that is not the greeting's (12-09: r40_r41_send.hooked matched the first ", "
    in the body; 231 queued r75 rows, 7 sent 12-02..08). Fixed at source; this keeps any row built before the fix out."""
    m = GARBLE.search(msg)
    return bool(m) and not (GREET.match(msg) and m.start() == msg.index(','))
