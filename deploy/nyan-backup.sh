#!/usr/bin/env bash
# Nightly/periodic consistent SQLite snapshot + optional offsite upload.
# Install as /usr/local/bin/nyan-backup.sh and run via nyan-backup.timer.
set -euo pipefail

ENV_FILE="${NYAN_ENV_FILE:-/opt/nyan/.env}"
BACKUP_DIR="${NYAN_BACKUP_DIR:-/opt/nyan/backups/auto}"
KEEP="${NYAN_BACKUP_KEEP:-7}"
OFFSITE_ENV="${NYAN_OFFSITE_ENV:-/etc/nyan/offsite-backup.env}"
LOCK_FILE="${NYAN_BACKUP_LOCK:-$BACKUP_DIR/.nyan-backup.lock}"

umask 077

read_env_var() {
    local key="$1"
    local file="$2"
    [[ -r "$file" ]] || return 1
    awk -v k="$key" -v sq="'" '
        /^[[:space:]]*#/ || /^[[:space:]]*$/ { next }
        {
            line = $0
            sub(/^[[:space:]]*export[[:space:]]+/, "", line)
            pos = index(line, "=")
            if (pos == 0) next
            name = substr(line, 1, pos - 1)
            gsub(/^[[:space:]]+|[[:space:]]+$/, "", name)
            if (name != k) next
            val = substr(line, pos + 1)
            gsub(/^[[:space:]]+|[[:space:]]+$/, "", val)
            first = substr(val, 1, 1)
            last = substr(val, length(val), 1)
            if (length(val) >= 2 && ((first == "\"" && last == "\"") || (first == sq && last == sq))) {
                val = substr(val, 2, length(val) - 2)
            }
            print val
            exit
        }
    ' "$file"
}

if [[ -n "${NYAN_DB:-}" ]]; then
    DB="$NYAN_DB"
else
    env_db=""
    if [[ -r "$ENV_FILE" ]]; then
        env_db="$(read_env_var DB_PATH "$ENV_FILE" || true)"
    fi
    if [[ -n "$env_db" ]]; then
        if [[ "$env_db" = /* ]]; then
            DB="$env_db"
        else
            DB="$(dirname "$ENV_FILE")/$env_db"
        fi
    else
        DB="/opt/nyan/messages.sqlite3"
    fi
fi

if ! [[ "$KEEP" =~ ^[0-9]+$ ]] || (( 10#$KEEP < 1 )); then
    echo "ERROR: NYAN_BACKUP_KEEP must be an integer >= 1 (got: $KEEP)" >&2
    exit 2
fi
KEEP=$((10#$KEEP))

if [[ ! -e "$DB" ]]; then
    echo "ERROR: database does not exist: $DB" >&2
    exit 1
fi
if [[ ! -f "$DB" ]]; then
    echo "ERROR: database path is not a regular file: $DB" >&2
    exit 1
fi
if [[ ! -r "$DB" ]]; then
    echo "ERROR: database is not readable: $DB" >&2
    exit 1
fi
if [[ ! -s "$DB" ]]; then
    echo "ERROR: database is empty: $DB" >&2
    exit 1
fi

# A configured-but-unreadable offsite env must be loud, not silently skipped.
if [[ -e "$OFFSITE_ENV" || -L "$OFFSITE_ENV" ]]; then
    if [[ ! -f "$OFFSITE_ENV" || ! -r "$OFFSITE_ENV" ]]; then
        echo "ERROR: offsite env exists but is not a readable file: $OFFSITE_ENV" >&2
        exit 1
    fi
fi

mkdir -p -- "$BACKUP_DIR"
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
    echo "ERROR: another nyan-backup run is already active ($LOCK_FILE)" >&2
    exit 1
fi

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
WORK_DIR="$(mktemp -d "$BACKUP_DIR/.messages-$STAMP.XXXXXX")"
TMP="$WORK_DIR/messages.sqlite3"
TMP_ARCHIVE="$WORK_DIR/messages.sqlite3.zst"
OUT=""

cleanup() {
    # Only remove temporary files created by this run; never touch a pre-existing archive.
    if [[ -n "${WORK_DIR:-}" && -d "$WORK_DIR" ]]; then
        rm -rf -- "$WORK_DIR"
    fi
}
trap cleanup EXIT

# Online consistent snapshot. Never point .backup at the live database path.
if ! sqlite3 -cmd "PRAGMA busy_timeout=15000;" "$DB" ".backup '$TMP'"; then
    echo "ERROR: sqlite3 .backup failed for $DB" >&2
    exit 1
fi

# Validate the snapshot before compressing or rotating anything.
if [[ ! -s "$TMP" ]]; then
    echo "ERROR: snapshot is empty: $TMP" >&2
    exit 1
fi
quick_check="$(sqlite3 "$TMP" 'PRAGMA quick_check;')" || {
    echo "ERROR: PRAGMA quick_check failed on snapshot" >&2
    exit 1
}
if [[ "$quick_check" != "ok" ]]; then
    echo "ERROR: snapshot quick_check returned: $quick_check" >&2
    exit 1
fi
table_count="$(sqlite3 "$TMP" "SELECT count(*) FROM sqlite_master WHERE type='table';")" || {
    echo "ERROR: could not inspect snapshot schema" >&2
    exit 1
}
if ! [[ "$table_count" =~ ^[0-9]+$ ]] || (( 10#$table_count < 1 )); then
    echo "ERROR: snapshot contains no tables (empty database)" >&2
    exit 1
fi

zstd -3 -T0 --rm -q "$TMP" -o "$TMP_ARCHIVE"
zstd -t -q "$TMP_ARCHIVE"

# Pick a collision-safe archive name (same-second runs get -<pid>-<n>).
OUT="$BACKUP_DIR/messages-$STAMP.sqlite3.zst"
suffix=1
while [[ -e "$OUT" ]]; do
    OUT="$BACKUP_DIR/messages-$STAMP-$$-$suffix.sqlite3.zst"
    suffix=$((suffix + 1))
done
while true; do
    if mv -n -- "$TMP_ARCHIVE" "$OUT" 2>/dev/null && [[ ! -e "$TMP_ARCHIVE" ]]; then
        break
    fi
    if [[ ! -e "$OUT" ]]; then
        echo "ERROR: failed to move verified archive into $OUT" >&2
        exit 1
    fi
    OUT="$BACKUP_DIR/messages-$STAMP-$$-$suffix.sqlite3.zst"
    suffix=$((suffix + 1))
done

# Remove legacy gzip snapshots only after verifying the new zstd archive.
rm -f "$BACKUP_DIR"/messages-*.sqlite3.gz

# Rotate local zstd backups, keeping the newest KEEP files (including the new one).
mapfile -t archives < <(ls -1t "$BACKUP_DIR"/messages-*.sqlite3.zst 2>/dev/null || true)
if (( ${#archives[@]} > KEEP )); then
    for old_archive in "${archives[@]:KEEP}"; do
        rm -f -- "$old_archive"
    done
fi

mode="none"
if [[ -e "$OFFSITE_ENV" || -L "$OFFSITE_ENV" ]]; then
    set -a
    # shellcheck source=/dev/null
    if ! source "$OFFSITE_ENV"; then
        set +a
        echo "ERROR: failed to load offsite env: $OFFSITE_ENV" >&2
        exit 1
    fi
    set +a
    mode="${OFFSITE_MODE:-none}"
fi

case "$mode" in
    none|"")
        ;;
    rclone)
        : "${OFFSITE_RCLONE_REMOTE:?OFFSITE_RCLONE_REMOTE must be set for rclone mode}"
        rclone copyto "$OUT" "${OFFSITE_RCLONE_REMOTE%/}/$(basename "$OUT")" --no-traverse
        ;;
    rsync)
        : "${OFFSITE_RSYNC_TARGET:?OFFSITE_RSYNC_TARGET must be set for rsync mode}"
        KNOWN_HOSTS="${OFFSITE_RSYNC_KNOWN_HOSTS:-/etc/nyan/ssh_known_hosts}"
        if [[ ! -f "$KNOWN_HOSTS" || ! -r "$KNOWN_HOSTS" ]]; then
            echo "ERROR: SSH known_hosts is missing/unreadable: $KNOWN_HOSTS (create it with ssh-keyscan)" >&2
            exit 1
        fi
        if [[ "$KNOWN_HOSTS" == *"'"* || "$KNOWN_HOSTS" == *$'\n'* ]]; then
            echo "ERROR: OFFSITE_RSYNC_KNOWN_HOSTS contains unsupported quoting characters" >&2
            exit 1
        fi
        known_hosts_q="'${KNOWN_HOSTS}'"
        ssh_options="-o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=${known_hosts_q}"
        if [[ -n "${OFFSITE_RSYNC_SSH_KEY:-}" ]]; then
            if [[ ! -f "$OFFSITE_RSYNC_SSH_KEY" || ! -r "$OFFSITE_RSYNC_SSH_KEY" ]]; then
                echo "ERROR: OFFSITE_RSYNC_SSH_KEY is missing/unreadable: $OFFSITE_RSYNC_SSH_KEY" >&2
                exit 1
            fi
            if [[ "$OFFSITE_RSYNC_SSH_KEY" == *"'"* || "$OFFSITE_RSYNC_SSH_KEY" == *$'\n'* ]]; then
                echo "ERROR: OFFSITE_RSYNC_SSH_KEY contains unsupported quoting characters" >&2
                exit 1
            fi
            key_q="'${OFFSITE_RSYNC_SSH_KEY}'"
            ssh_options="-i ${key_q} ${ssh_options}"
        fi
        rsync -az -e "ssh ${ssh_options}" -- "$OUT" "${OFFSITE_RSYNC_TARGET%/}/"
        ;;
    s3)
        : "${OFFSITE_S3_URI:?OFFSITE_S3_URI must be set for s3 mode}"
        aws s3 cp "$OUT" "${OFFSITE_S3_URI%/}/$(basename "$OUT")" --only-show-errors
        ;;
    *)
        echo "ERROR: Unknown OFFSITE_MODE: $mode" >&2
        exit 1
        ;;
esac
