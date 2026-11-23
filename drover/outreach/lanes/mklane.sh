#!/bin/bash
# mklane.sh <lane> <src.tsv> <from-email> <first> <last> <company> "<log label>" "<header comment>"
# Clone the inkf contact-form lane for another business/outreach/data/<src>.tsv (org, form_url, subject, message).
# Writes business/outreach/data/<lane>-forms-done.tsv (rename to the list id if wanted, as r57/r58); <=50/weekday; dedupe on org (unibrowse thread-unibrowse-2 11-23).
set -eu; L=$(cd "$(dirname "$0")" && pwd); n=$1; O=/mnt/nas/data/code/business/outreach/data
[ -e "$L/$n" ] && { echo "$n exists"; exit 1; }
mkdir -p "$L/$n"; cp "$L/inkf/config.json" "$L/$n/"
sed -e "s#inkf-forms-done.tsv#$n-forms-done.tsv#; s#ink-contact-forms.tsv#$2#" \
    -e "s#'hello@inklingbook.com', 'Riley', 'Hart'#'$3', '$4', '$5'#; s#r\['message'\], 'Inkling'\]#r['message'], '$6']#" \
    -e "2s#.*\$#\# $n: $8#" -e "s#inkf#$n#g" \
    -e "/tzcol.py/a if [ \"\${LANE_K:-}\" = office ]; then python3 $L/officefit.py \"\$D/rows.tsv\" || { echo \"no send window open\"; exit 0; }; fi  # office docker has no deadline or per-row tz gate" \
    "$L/inkf/run.sh" > "$L/$n/run.sh"
sed -e "s#inkf-forms-done.tsv#$n-forms-done.tsv#; s#\\\\tinkf Inkling contact-form pitch\\\\t#\\\\t$7\\\\t#" "$L/inkf/post.py" > "$L/$n/post.py"
chmod +x "$L/$n/run.sh"; [ -e "$O/$n-forms-done.tsv" ] || printf 'date\torg\tstatus\n' > "$O/$n-forms-done.tsv"
bash -n "$L/$n/run.sh"; python3 -m py_compile "$L/$n/post.py"; rm -rf "$L/$n/__pycache__"
