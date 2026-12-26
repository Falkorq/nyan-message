#!/usr/bin/env bash
# Disk-space alert for Nyan. Checks / and optional extra mounts (NYAN_DISK_EXTRA_MOUNTS).
# Install as /usr/local/bin/nyan-disk-alert.sh and run via nyan-disk-alert.timer.
set -euo pipefail

ENV_FILE="${NYAN_ENV_FILE:-/opt/nyan/.env}"
COOLDOWN_FILE="${NYAN_DISK_COOLDOWN_FILE:-/var/lib/nyan-disk-alert/last_alert}"
COOLDOWN_SECONDS="${NYAN_DISK_COOLDOWN_SECONDS:-21600}"
THRESHOLD="${NYAN_DISK_THRESHOLD:-80}"
EXTRA_MOUNTS="${NYAN_DISK_EXTRA_MOUNTS:-}"
TEST_MODE=0
COOLDOWN_TMP=""

cleanup() {
    if [[ -n "${COOLDOWN_TMP:-}" && -f "$COOLDOWN_TMP" ]]; then
        rm -f -- "$COOLDOWN_TMP"
    fi
}
trap cleanup EXIT

while [[ $# -gt 0 ]]; do
    case "$1" in
        --threshold)
            shift
            THRESHOLD="${1:?--threshold requires an integer percentage}"
            ;;
        --threshold=*)
            THRESHOLD="${1#*=}"
            ;;
        --test)
            TEST_MODE=1
            ;;
        *)
            echo "Unknown option: $1" >&2
            exit 2
            ;;
    esac
    shift
done

if ! [[ "$THRESHOLD" =~ ^[0-9]+$ ]]; then
    echo "Invalid threshold: $THRESHOLD" >&2
    exit 2
fi
threshold_num=$((10#$THRESHOLD))
if (( threshold_num < 1 || threshold_num > 100 )); then
    echo "Invalid threshold: $THRESHOLD" >&2
    exit 2
fi

if ! [[ "$COOLDOWN_SECONDS" =~ ^[0-9]+$ ]]; then
    echo "Invalid cooldown seconds: $COOLDOWN_SECONDS" >&2
    exit 2
fi
cooldown_seconds=$((10#$COOLDOWN_SECONDS))

# Portable dotenv reader: no eval/source and no awk hex-quote escapes.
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

mounts=("/")
if [[ -n "$EXTRA_MOUNTS" ]]; then
    IFS=', ' read -r -a configured_mounts <<< "$EXTRA_MOUNTS"
    for mount_path in "${configured_mounts[@]}"; do
        [[ -n "$mount_path" ]] || continue
        if [[ ! -d "$mount_path" ]]; then
            echo "ERROR: configured disk path does not exist: $mount_path" >&2
            logger -t nyan-disk-alert -p user.err -- "Configured disk path does not exist: $mount_path" || true
            exit 2
        fi
        mounts+=("$mount_path")
    done
fi

alert_lines=()
for mount_path in "${mounts[@]}"; do
    df_line="$(df -P -BG "$mount_path" | awk 'NR==2 {print $5, $4, $2}')"
    if [[ -z "$df_line" ]]; then
        echo "ERROR: unable to read disk usage for $mount_path" >&2
        logger -t nyan-disk-alert -p user.err -- "Unable to read disk usage for $mount_path" || true
        exit 1
    fi
    used_pct="${df_line%% *}"
    used_pct="${used_pct%\%}"
    rest="${df_line#* }"
    avail_gb="${rest%% *}"
    total_gb="${rest#* }"
    if ! [[ "$used_pct" =~ ^[0-9]+$ ]]; then
        echo "ERROR: unexpected df output for $mount_path: $df_line" >&2
        exit 1
    fi
    used_num=$((10#$used_pct))
    if (( TEST_MODE == 1 )) || (( used_num >= threshold_num )); then
        alert_lines+=("${mount_path}: ${used_pct}% used (${avail_gb} free of ${total_gb})")
    fi
done

if (( ${#alert_lines[@]} == 0 )); then
    exit 0
fi

now="$(date +%s)"
if (( TEST_MODE == 0 )) && [[ -f "$COOLDOWN_FILE" ]]; then
    last_sent="$(cat "$COOLDOWN_FILE" 2>/dev/null || echo 0)"
    if [[ "$last_sent" =~ ^[0-9]+$ ]]; then
        last_num=$((10#$last_sent))
        if (( now - last_num < cooldown_seconds )); then
            exit 0
        fi
    fi
fi

details=""
for line in "${alert_lines[@]}"; do
    details="${details:+${details}; }${line}"
done

host_name="$(hostname -s 2>/dev/null || hostname)"
if (( TEST_MODE == 1 )); then
    msg="[TEST] Disk usage on ${host_name}: ${details} (threshold ${threshold_num}%)."
else
    msg="Disk usage alert on ${host_name} (threshold ${threshold_num}%): ${details}."
fi

logger -t nyan-disk-alert -p user.warning -- "$msg" || true

if [[ ! -f "$ENV_FILE" || ! -r "$ENV_FILE" ]]; then
    echo "ERROR: env file missing or unreadable: $ENV_FILE" >&2
    logger -t nyan-disk-alert -p user.err -- "Env file missing or unreadable: $ENV_FILE" || true
    exit 1
fi

BOT_TOKEN="$(read_env_var BOT_TOKEN "$ENV_FILE" || true)"
MY_CHAT_ID="$(read_env_var MY_CHAT_ID "$ENV_FILE" || true)"
if [[ -z "$BOT_TOKEN" || -z "$MY_CHAT_ID" ]]; then
    echo "ERROR: BOT_TOKEN or MY_CHAT_ID is missing/empty in $ENV_FILE" >&2
    logger -t nyan-disk-alert -p user.err -- "BOT_TOKEN or MY_CHAT_ID is missing in $ENV_FILE" || true
    exit 1
fi

# Keep the token out of curl's argv: pass the URL/request via a config on stdin.
cfg_escape() {
    local value="$1"
    value="${value//\\/\\\\}"
    value="${value//\"/\\\"}"
    printf '%s' "$value"
}
bot_cfg="$(cfg_escape "$BOT_TOKEN")"
chat_cfg="$(cfg_escape "$MY_CHAT_ID")"
msg_cfg="$(cfg_escape "$msg")"

if ! printf 'url = "https://api.telegram.org/bot%s/sendMessage"\ndata-urlencode = "chat_id=%s"\ndata-urlencode = "text=%s"\n' "$bot_cfg" "$chat_cfg" "$msg_cfg" | curl -fsS --max-time 15 --config - >/dev/null 2>&1; then
    logger -t nyan-disk-alert -p user.err -- "Failed to deliver Telegram disk alert" || true
    echo "ERROR: failed to deliver Telegram disk alert" >&2
    exit 1
fi

# Record cooldown only after the alert was fully handled (including Telegram delivery).
if (( TEST_MODE == 0 )); then
    cooldown_dir="$(dirname "$COOLDOWN_FILE")"
    mkdir -p -- "$cooldown_dir"
    COOLDOWN_TMP="$(mktemp "${COOLDOWN_FILE}.tmp.XXXXXX")"
    printf '%s\n' "$now" > "$COOLDOWN_TMP"
    mv -f -- "$COOLDOWN_TMP" "$COOLDOWN_FILE"
    COOLDOWN_TMP=""
fi
