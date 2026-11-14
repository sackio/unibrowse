#!/bin/bash
# Grocery adapters for pricetracker (sharpest.ai/grocery; a0ph 2026-11-12). office cron, twice daily.
# Each adapter writes its own chain files; one failing chain does not stop the others.
cd "$(dirname "$0")"
for a in bjs wholefoods traderjoes wegmans instacart hmart; do
  t=600; [ $a = instacart ] && t=1800   # instacart walks every region: ~10 min measured 2026-11-14
  timeout $t python3 -u $a.py || echo "$(date -Is) $a FAILED rc=$?"
done
