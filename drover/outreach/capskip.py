#!/usr/bin/env python3
"""Rows refused only because the paid captcha solver is at its spend cap are SKIPPED, not blocked.

business-2 11-10: leave the cap at $60 (raising it is spend and needs Ben); keep captcha-gated
rows out of the runs and out of the blocked counts, and keep their keys so they can be re-run if
Ben raises the cap. The keys live in data/captcha-skipped.keys ("<key>\t<date>"); to re-run them,
move that file aside and the lanes pick the rows up again.

  capskip.py filter          stdin -> stdout, dropping cap-refused result lines and recording their keys
  capskip.py drop ROWS.tsv   remove already-skipped keys from a lane's picked rows (header has a "key" column)
  capskip.py keys            print the skipped keys
"""
import json, os, re, sys, time

F = "/mnt/nas/data/code/business/outreach/data/captcha-skipped.keys"
CAP = "spend cap reached"
# Ben #business-outreach 2026-11-20 10:14 (via business-2): no more paid solving; the human-mode checkbox
# press stays, and a captcha it could not clear is SKIPPED for a later retry, not counted blocked.
# 12-01: the broker now says "daily cap reached" ($3/day); 459 signup rows logged blocked instead of skipped 10:00-12:00.
CAP_RE = re.compile(r"spend cap reached|daily cap reached|(?:recaptcha|hcaptcha|turnstile|captcha)[^\"]{0,40}: (?:no token and nothing solved|challenge served)|(?:recaptcha|hcaptcha|turnstile|captcha)[^\"]{0,60}solve not bought")
# 12-03: "hcaptcha: shopify contact form, solve not bought" fell through as blocked -- 198 re rows 06-08, re-picked daily (4,348 repeat domains).


def keys():
    return {l.split("\t", 1)[0] for l in open(F) if l.strip()} if os.path.exists(F) else set()


def key_of(line):
    s = line[4:] if line.startswith("ROW ") else line
    try:
        return json.loads(s)["key"]
    except (ValueError, KeyError):
        m = re.search(r'"key": "([^"]+)"', s)
        return m and m.group(1)


def main(mode, *a):
    if mode == "filter":
        have, new = keys(), []
        for line in sys.stdin:
            k = bool(CAP_RE.search(line)) and key_of(line)
            if not k:
                sys.stdout.write(line)
            elif k not in have:
                have.add(k); new.append(k)
        if new:
            with open(F, "a") as f:
                f.writelines(f"{k}\t{time.strftime('%Y-%m-%d %H:%M')}\n" for k in new)
    elif mode == "drop":
        sk = keys()
        lines = open(a[0]).read().split("\n")
        i = lines[0].split("\t").index("key")
        kept = [lines[0]] + [l for l in lines[1:] if l and l.split("\t")[i] not in sk]
        open(a[0] + ".tmp", "w").write("\n".join(kept) + "\n"); os.replace(a[0] + ".tmp", a[0])
        if len(kept) < len(lines[1:]) + 1 - lines[1:].count(""):
            print(f"skipped {len(lines) - 1 - lines[1:].count('') - len(kept) + 1} captcha-gated row(s)")
    elif mode == "keys":
        print("\n".join(sorted(keys())))


if __name__ == "__main__":
    main(*sys.argv[1:])
