# winend.py [tz ...]: seconds until the LAST open form window among the zones given closes (zones closed now are ignored;
# the worker gates each row on its own tz, so the earliest close would cut later zones short -- 11-09 r82i stopped at London 15:30)
# (default America/New_York). Lane runs set it as the Job's activeDeadlineSeconds: tzcol gates rows only
# at launch, so without this an uncapped run keeps sending after the window shuts (11-08: r75 3,156 rows).
import sys, datetime
from zoneinfo import ZoneInfo
WD = (("08:30", "11:30"), ("13:00", "15:30"), ("16:00", "21:00")); WE = (("09:00", "20:00"),)  # = tzcol FORM_WD/FORM_WE
now = datetime.datetime.now(datetime.UTC); best = None
for z in sys.argv[1:] or ["America/New_York"]:
    l = now.astimezone(ZoneInfo(z))
    for a, b in (WD if l.weekday() < 5 else WE):
        s = l.replace(hour=int(a[:2]), minute=int(a[3:]), second=0, microsecond=0); e = l.replace(hour=int(b[:2]), minute=int(b[3:]), second=0, microsecond=0)
        if s <= l < e:
            left = int((e - l).total_seconds()); best = left if best is None else max(best, left)
print(max(best or 0, 300))
