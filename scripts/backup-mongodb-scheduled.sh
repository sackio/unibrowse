#!/bin/bash
# Scheduled MongoDB Backup Script for Unibrowse
# Backs up the unibrowse database to /mnt/backup/unibrowse-mongodb/
# Designed to run via cron for automated backups
# Keeps last 30 days of backups

set -e
set -o pipefail   # so a mongodump failure upstream of the gzip is not masked

# Configuration
BACKUP_DIR="/mnt/backup/unibrowse-mongodb"
CONTAINER_NAME="unibrowse-mongodb"
DATABASE_NAME="unibrowse"
DATE=$(date +%Y%m%d_%H%M%S)
ARCHIVE="${BACKUP_DIR}/${DATE}.archive.gz"
RETENTION_DAYS=30
LOG_FILE="${BACKUP_DIR}/backup.log"

# RESTORE (the format changed 2026-10-26, see the block below):
#   gunzip -c <file>.archive.gz | docker exec -i unibrowse-mongodb \
#     mongorestore --archive --nsInclude 'unibrowse.*' [--drop]
# Old *.tar.gz backups restore the previous way: tar xzf, then
#   mongorestore <dir>/unibrowse.  Both coexist until the tar.gz ones age out.

# Create backup directory if it doesn't exist
mkdir -p "${BACKUP_DIR}"

# Function to log messages
log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" | tee -a "${LOG_FILE}"
}

# Check if container is running
if ! docker ps --format '{{.Names}}' | grep -q "^${CONTAINER_NAME}$"; then
    log "ERROR: MongoDB container '${CONTAINER_NAME}' is not running"
    exit 1
fi

# Log backup start
log "Starting MongoDB backup for database: ${DATABASE_NAME}"

# Stream the dump straight to ONE compressed archive on the backup volume.
#
# ⛔ WHY STREAMING, NOT dump->cp->tar (rewritten 2026-10-26). This job moved
# office -> server4 on 2026-10-16 when Mongo did, and the old three-step shape
# (mongodump to the container's LOCAL /tmp, docker cp ~3 GB to NFS, then tar
# RE-READ ~3 GB from NFS and write it again) became the leading cause of a
# ~7-min nightly server4 impairment. MEASURED by the system/network/nginx seats
# 2026-10-26 03:00-03:10: io PSI full avg300 28%, the container NVMe at 102%
# (that was the /tmp dump), NFS negative lookups at 10s on volume2/backup, and
# 12 public nginx vhosts timing out from the relay. Both /mnt/nas and
# /mnt/backup are NFS from 192.168.1.207 (different volumes), so cp+tar pushed
# ~6 GB of NFS traffic at ~294 MB/s through .207 and starved every other NFS
# client. Streaming writes the compressed archive ONCE (~0.5 GB) and never lands
# the 3 GB dump on disk at all -- no local /tmp spike, ~6-7x less NFS traffic.
#
# ⚠️ gzip stays HOST-SIDE, niced, at -1 -- do NOT move it into the container
# (mongodump --gzip) and do NOT raise the level. MEASURED 2026-10-11: a
# single-threaded gzip several minutes long on a 0%-idle box starved mongod's
# WiredTiger checkpoint (60s -> 96s) and timed out the reaper's prune. Host-side
# `nice -n 19` keeps it off mongod's cores; -1 also CUTS the work (3.04s user
# CPU for 38.6 MB vs 8.03s for 31.5 MB at -6 -- 2.6x less CPU for 22% larger
# output, ~6 GB more across 30 days on a 10 TB-free volume). ⚠️ `ionice -c3`
# added 2026-10-26 per the system seat's ask; it schedules the LOCAL block
# queue, which the NFS write does NOT use, so it is cheap insurance, not the fix
# -- the fix is writing 0.5 GB once instead of moving 6 GB.
# ⭐ There IS a deadline now, with headroom: this runs from server4 cron under
# `flock -n … timeout 1800` (crontab 2 3 * * *), NOT the Type=oneshot/timeout
# -infinity systemd unit the repo still ships. Streaming cut the run to ~5-10 min,
# well inside 1800s, and flock -n means it cannot overlap itself. So slowing the
# gzip step is safe for now — but it is bounded, so do not let this step grow
# unbounded (memo c9b09d3c: a backup starved past its timeout is NO backup).
docker exec "${CONTAINER_NAME}" mongodump --db "${DATABASE_NAME}" --archive \
  2>>"${LOG_FILE}" | ionice -c3 nice -n 19 gzip -1 > "${ARCHIVE}"

# Integrity of the gzip wrapper -- catches a truncated stream, the likely
# failure. (set -o pipefail already aborts if mongodump died mid-stream.)
gzip -t "${ARCHIVE}"

# Get backup size
BACKUP_SIZE=$(du -h "${ARCHIVE}" | cut -f1)
log "Backup completed: ${ARCHIVE} (${BACKUP_SIZE})"

# Remove backups older than retention period -- both the new *.archive.gz and
# the legacy *.tar.gz, so the old-format files still age out.
log "Cleaning up backups older than ${RETENTION_DAYS} days..."
REMOVED=$(find "${BACKUP_DIR}" \( -name "*.tar.gz" -o -name "*.archive.gz" \) -type f -mtime +${RETENTION_DAYS} -delete -print | wc -l)
log "Removed ${REMOVED} old backup(s)"

# Count remaining backups
BACKUP_COUNT=$(find "${BACKUP_DIR}" \( -name "*.tar.gz" -o -name "*.archive.gz" \) -type f | wc -l)
log "Total backups retained: ${BACKUP_COUNT}"

# Verify latest backup exists and has content
if [ -f "${ARCHIVE}" ] && [ -s "${ARCHIVE}" ]; then
    log "✓ Backup verification successful"

    # Get document count for verification
    DOC_COUNT=$(docker exec "${CONTAINER_NAME}" mongosh "${DATABASE_NAME}" --quiet --eval "db.macros.countDocuments()")
    log "✓ Database contains ${DOC_COUNT} documents"

    exit 0
else
    log "✗ Backup verification failed!"
    exit 1
fi
