# Copyright (c) 2026 Alexander Martin, MIT License
# https://github.com/xeladotbe/k2-override-stick
#
# Shared Moonraker HTTP helpers for bootstrap.sh/uninstall.sh.
# Plain HTTP over nc, since this BusyBox has neither curl nor wget. Meant to
# be sourced (". common.sh"), not executed directly.

MOONRAKER_PORT=7125

# A timeout, so a Moonraker that never answers can't hang the scripts forever
# (only if this BusyBox nc supports -w; an unknown flag would break every call).
NC_OPTS=""
if nc --help 2>&1 | grep -q -- "-w"; then
    NC_OPTS="-w 15"
fi

http_get() {
    printf 'GET %s HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n\r\n' "$1" \
        | nc $NC_OPTS 127.0.0.1 "$MOONRAKER_PORT" 2>/dev/null
}

http_post() {
    path="$1"
    body="$2"
    printf 'POST %s HTTP/1.0\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: %s\r\nConnection: close\r\n\r\n%s' \
        "$path" "${#body}" "$body" | nc $NC_OPTS 127.0.0.1 "$MOONRAKER_PORT" >/dev/null 2>&1
}

gcode_call() {
    http_post "/printer/gcode/script" "{\"script\":\"$1\"}"
}

stick_mounted() {
    grep -q " /mnt/exUDISK " /proc/mounts
}

# Waits (max ~2 min) until Klipper has left its startup phase, i.e. Moonraker
# answers and the state is ready/error/shutdown. Deliberately not "ready only":
# bootstrap must still be able to run to repair a Klipper stuck in "error".
wait_klippy_settled() {
    tries=0
    while [ $tries -lt 60 ]; do
        state=$(http_get "/printer/info" | grep -o '"state": *"[a-z]*"' | head -1)
        case "$state" in
            *ready*|*error*|*shutdown*) return 0 ;;
        esac
        sleep 2
        tries=$((tries + 1))
    done
    return 1
}

# 0 = a print runs or is paused (our heat soak pauses it too), so a Klipper
# restart would kill it. 1 = none. 2 = Moonraker never answered, so we don't
# know -- the caller must not treat that as "no print" and restart Klipper
# anyway. An answer without print_stats (Klipper not
# connected) stays 1, so a config that stops Klipper can still be repaired.
print_running() {
    reply=$(http_get "/printer/objects/query?print_stats=state&webhooks=state")

    if [ -z "$reply" ] || ! echo "$reply" | grep -q '^HTTP/1'; then
        return 2
    fi

    # A Klipper in shutdown/error keeps the crashed print's printing/paused, but nothing is running anymore.
    echo "$reply" | grep -q '"webhooks": *{ *"state": *"ready"' || return 1
    state=$(echo "$reply" | grep -o '"print_stats": *{ *"state": *"[a-z]*"')
    case "$state" in
        *printing*|*paused*) return 0 ;;
    esac
    return 1
}

# Waits (max ~1 min) until Klipper is ready, e.g. after a firmware_restart.
# A passing error state (e.g. "MCU rpi ... is shutdown") lands in KLIPPY_ERROR_SEEN.
wait_klippy_ready() {
    tries=0
    KLIPPY_ERROR_SEEN=""
    while [ $tries -lt 30 ]; do
        info=$(http_get "/printer/info")
        echo "$info" | grep -q '"state": *"ready"' && return 0
        if [ -z "$KLIPPY_ERROR_SEEN" ] && echo "$info" | grep -q '"state": *"error"'; then
            KLIPPY_ERROR_SEEN=$(echo "$info" | grep -oE '"state_message": *"([^\\"]|[\\].)*"' | head -1)
        fi
        sleep 2
        tries=$((tries + 1))
    done
    return 1
}

# Restarts Klipper, but not while it still sets up the motor boards (about 25 s after each start): waits up to 1 min for
# motor_ready. No answer, or a firmware without that field: restarts right away.
restart_klipper() {
    tries=0
    while [ $tries -lt 30 ] && http_get "/printer/objects/query?motor_control=motor_ready" | grep -q '"motor_ready": *false'; do
        sleep 2
        tries=$((tries + 1))
    done
    if [ $tries -ge 30 ]; then
        logger -t k2-overrides "WARNING: the motors were not ready after 1 min, restarting Klipper anyway"
    fi
    http_post "/printer/firmware_restart" "{}"
}

# Copies the file names on stdin (one per line) from $1 (source dir) into $2
# (dest dir), but only those that differ by content from what's already there,
# logging each copy with the $3 prefix. The caller passes the names rather than
# a glob, so files it deliberately ignores stay out (bootstrap: shipped_cfgs).
# Exit status 0 if anything was copied, 1 if nothing changed -- use in an
# `if ... | sync_cfg_files ...; then` check.
sync_cfg_files() {
    src_dir="$1"
    dst_dir="$2"
    log_prefix="$3"
    changed=1

    while read -r name; do
        [ -n "$name" ] || continue
        [ -f "$src_dir/$name" ] || continue
        if ! cmp -s "$src_dir/$name" "$dst_dir/$name" 2>/dev/null; then
            cp "$src_dir/$name" "$dst_dir/$name"
            logger -t k2-overrides "$log_prefix: $name"
            changed=0
        fi
    done

    return "$changed"
}
