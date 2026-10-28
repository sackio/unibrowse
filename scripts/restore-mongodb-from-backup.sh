#!/bin/bash
# MongoDB Restore Script for Unibrowse
# Restores the unibrowse database from a backup in /mnt/backup/unibrowse-mongodb/

set -e

BACKUP_DIR="/mnt/backup/unibrowse-mongodb"
CONTAINER_NAME="unibrowse-mongodb"
DATABASE_NAME="unibrowse"

# Function to show usage
usage() {
    echo "Usage: $0 <backup-file>   (.archive.gz = current, .tar.gz = legacy)"
    echo ""
    echo "Example:"
    echo "  $0 /mnt/backup/unibrowse-mongodb/20261028_030200.archive.gz"
    echo ""
    echo "Available backups:"
    ls -lth "${BACKUP_DIR}"/*.archive.gz "${BACKUP_DIR}"/*.tar.gz 2>/dev/null | head -5 || echo "  No backups found"
    exit 1
}

# Check arguments
if [ $# -eq 0 ]; then
    usage
fi

BACKUP_FILE="$1"

# Validate backup file exists
if [ ! -f "${BACKUP_FILE}" ]; then
    echo "ERROR: Backup file not found: ${BACKUP_FILE}"
    usage
fi

# Check if container is running
if ! docker ps --format '{{.Names}}' | grep -q "^${CONTAINER_NAME}$"; then
    echo "ERROR: MongoDB container '${CONTAINER_NAME}' is not running"
    echo "Start it with: docker compose up -d mongodb"
    exit 1
fi

echo "=== MongoDB Restore Script ==="
echo "Backup file: ${BACKUP_FILE}"
echo "Container: ${CONTAINER_NAME}"
echo "Database: ${DATABASE_NAME}"
echo ""

# Get current document count
CURRENT_COUNT=$(docker exec "${CONTAINER_NAME}" mongosh "${DATABASE_NAME}" --quiet --eval "db.macros.countDocuments()")
echo "Current database has ${CURRENT_COUNT} documents"

# Confirm restore
read -p "This will REPLACE the current database. Continue? (yes/no): " CONFIRM
if [ "${CONFIRM}" != "yes" ]; then
    echo "Restore cancelled"
    exit 0
fi

echo "Restoring database..."

# The backup format changed 2026-10-26 (scripts/backup-mongodb-scheduled.sh):
# current backups are a gzipped `mongodump --archive` STREAM (.archive.gz, no
# directory tree); legacy ones are a tar of a mongodump dir (.tar.gz). Both
# coexist on the volume until the .tar.gz files age out past the 30-day
# retention, so this restore handles both, chosen by extension.
case "${BACKUP_FILE}" in
    *.archive.gz)
        # Pipe straight into mongorestore --archive; nothing to extract.
        # --nsInclude limits the restore to the unibrowse db; --drop replaces
        # the collections being restored (matches the old behaviour).
        gunzip -c "${BACKUP_FILE}" | docker exec -i "${CONTAINER_NAME}" \
            mongorestore --archive --nsInclude "${DATABASE_NAME}.*" --drop 2>&1
        ;;
    *.tar.gz)
        # Legacy path: extract the tar, find the db dir, restore with --dir.
        TEMP_DIR=$(mktemp -d)
        echo "Extracting legacy tar backup..."
        tar -xzf "${BACKUP_FILE}" -C "${TEMP_DIR}"
        DB_DIR=$(find "${TEMP_DIR}" -maxdepth 3 -type d -name "${DATABASE_NAME}" | head -1)
        if [ -z "${DB_DIR}" ]; then
            echo "ERROR: Could not find database '${DATABASE_NAME}' in backup"
            rm -rf "${TEMP_DIR}"
            exit 1
        fi
        RESTORE_DIR="/tmp/restore_$(date +%Y%m%d_%H%M%S)"
        docker exec "${CONTAINER_NAME}" mkdir -p "${RESTORE_DIR}"
        docker cp "${DB_DIR}" "${CONTAINER_NAME}:${RESTORE_DIR}/"
        docker exec "${CONTAINER_NAME}" mongorestore --drop --dir "${RESTORE_DIR}" 2>&1
        docker exec "${CONTAINER_NAME}" rm -rf "${RESTORE_DIR}"
        rm -rf "${TEMP_DIR}"
        ;;
    *)
        echo "ERROR: unrecognized backup format: ${BACKUP_FILE}"
        echo "Expected .archive.gz (current) or .tar.gz (legacy)."
        exit 1
        ;;
esac

# Verify restore
NEW_COUNT=$(docker exec "${CONTAINER_NAME}" mongosh "${DATABASE_NAME}" --quiet --eval "db.macros.countDocuments()")
echo ""
echo "=== Restore Complete ==="
echo "✓ Database restored with ${NEW_COUNT} documents"

exit 0
