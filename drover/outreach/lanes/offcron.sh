#!/bin/bash
# offcron.sh: off-hours/weekend form lanes from cron, no LLM turn (agents 11-10); replaces offhours.sh's agent schedule.
# Lanes run in parallel through lanecron.sh, which posts only on a failure or a submit rate under 15% (business-2 11-10).
S=/mnt/nas/data/code/drover/drover/outreach/lanes
( $S/lanecron.sh r75i r75f ) & for l in r40f ots; do $S/lanecron.sh $l & done; wait  # r82f+jfp dropped: TAH PARKED 12-01 (Ben #journeyfolio 09:10)
