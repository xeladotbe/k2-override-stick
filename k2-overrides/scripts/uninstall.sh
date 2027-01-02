#!/bin/sh
# Copyright (c) 2026 Alexander Martin, MIT License
# https://github.com/xeladotbe/k2-override-stick
#
# Removes everything bootstrap.sh set up, cached mesh profiles included, and
# restarts Klipper. The stick can stay plugged in: the triggers go first.
#   ssh root@<printer-ip> "sh /mnt/UDISK/.k2-overrides/source/scripts/uninstall.sh"

# Run from a private copy in /tmp, like bootstrap.sh (keeps the stick unmountable).
# K2_UNINSTALL_COPY: the folder it was started from.
if [ -z "$K2_UNINSTALL_COPY" ]; then
    run_dir="/tmp/k2-overrides-run.$$"
    mkdir -p "$run_dir"
    cp -r "$(cd "$(dirname "$0")" && pwd)/." "$run_dir/"
    K2_UNINSTALL_COPY="$(cd "$(dirname "$0")/.." && pwd)" exec sh "$run_dir/uninstall.sh" "$@"
fi

CONFIG_DIR="/mnt/UDISK/printer_data/config"
CUSTOM_DIR="$CONFIG_DIR/custom"
PRINTER_CFG="$CONFIG_DIR/printer.cfg"
GCODE_MACRO_CFG="$CONFIG_DIR/gcode_macro.cfg"
CACHE_DIR="/mnt/UDISK/.k2-overrides"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

. "$SCRIPT_DIR/common.sh"

log() {
    echo "$1"
    logger -t k2-overrides "$1"
}

cleanup_run_dir() {
    case "$SCRIPT_DIR" in /tmp/k2-overrides-run.*) rm -rf "$SCRIPT_DIR" ;; esac
}
trap cleanup_run_dir EXIT

LOCK_DIR="/tmp/k2-overrides.lock"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    echo "The bootstrap is running right now, try again in a minute."
    exit 1
fi
trap 'rmdir "$LOCK_DIR"; cleanup_run_dir' EXIT

PRINT_STATE=0
print_running || PRINT_STATE=$?

if [ "$PRINT_STATE" = "0" ]; then
    echo "A print is running. Uninstall after it has finished."
    exit 1
fi

if [ "$PRINT_STATE" = "2" ]; then
    echo "Moonraker is not answering, so whether a print is running is unknown. Nothing removed, try again in a minute."
    exit 1
fi

# 1. Triggers, so neither a re-plug nor the next boot sets everything up again.
if [ -x /etc/init.d/k2-overrides ]; then
    /etc/init.d/k2-overrides disable 2>/dev/null || true
fi
rm -f /etc/init.d/k2-overrides /etc/hotplug.d/block/95-k2-overrides
log "Uninstall: removed the boot and hotplug scripts"

# 2. Mesh cache, while our macros are still loaded (skipped if Klipper isn't ready).
if wait_klippy_ready; then
    gcode_call "K2_CLEAR_MESH_CACHE"
    log "Uninstall: cleared the mesh cache (K2_CLEAR_MESH_CACHE)"
else
    log "Uninstall: WARNING: Klipper not ready, cached mesh profiles (bed_mesh_*) are kept"
fi

# 3. Undo the renames of the stock macros (every _STOCK section is ours).
if grep -q '^\[gcode_macro [A-Z0-9_]*_STOCK\]' "$GCODE_MACRO_CFG" 2>/dev/null; then
    sed 's/^\[gcode_macro \([A-Z0-9_]*\)_STOCK\]/[gcode_macro \1]/' "$GCODE_MACRO_CFG" > "$GCODE_MACRO_CFG.tmp"
    mv "$GCODE_MACRO_CFG.tmp" "$GCODE_MACRO_CFG"
    log "Uninstall: restored the stock macro names in gcode_macro.cfg"
fi

# 4. Our includes and files in custom/ (only what the manifest lists).
for name in $(cat "$CACHE_DIR/installed.list" 2>/dev/null); do
    pattern="^[[:space:]]*\[include custom/$(echo "$name" | sed 's/\./[.]/g')\]"
    grep -v "$pattern" "$PRINTER_CFG" > "$PRINTER_CFG.tmp" || true
    mv "$PRINTER_CFG.tmp" "$PRINTER_CFG"
    rm -f "$CUSTOM_DIR/$name"
done
rmdir "$CUSTOM_DIR/hooks" 2>/dev/null || true
rm -f "$CUSTOM_DIR/.variables.cfg"
EXTRAS_DIR="/usr/share/klipper/klippy/extras"
rm -f "${EXTRAS_DIR:?}/dynamic_bed_mesh.cfg" "${EXTRAS_DIR:?}/dynamic_bed_mesh.py" "${EXTRAS_DIR:?}/dynamic_bed_mesh.pyc"
rm -f "${EXTRAS_DIR:?}/k2_macro_cache.cfg" "${EXTRAS_DIR:?}/k2_macro_cache.py" "${EXTRAS_DIR:?}/k2_macro_cache.pyc"
for name in k2_config.cfg k2_config.py k2_config.pyc k2_user_config.py k2_user_config.pyc; do
    rm -f "${EXTRAS_DIR:?}/$name"
done
rm -f "${CUSTOM_DIR:?}/00_user_config.bak" "${CUSTOM_DIR:?}/00_user_config_rejected.txt"
for name in .json .json.old _state.json _record.json _meshes.json _report.json _log.csv; do
    rm -f "$CONFIG_DIR/dynamic_bed_mesh$name"
done
rm -rf "$CACHE_DIR"
log "Uninstall: removed the includes and config files"

# The bootstrap's backup of .variables.cfg on the stick, else a reinstall would restore it.
for dir in "$K2_UNINSTALL_COPY" /mnt/exUDISK/k2-overrides; do
    if [ -f "$dir/.variables.cfg.bak" ]; then
        rm -f "$dir/.variables.cfg.bak"
        log "Uninstall: removed the data backup in $dir"
    fi
done

# 5. Load the stock configuration.
restart_klipper
sleep 3
if wait_klippy_ready; then
    if [ -n "$KLIPPY_ERROR_SEEN" ]; then
        log "Uninstall: WARNING: Klipper recovered from an error during restart: ${KLIPPY_ERROR_SEEN}"
    fi
    log "Uninstall: done, the printer runs the stock configuration"
else
    msg=$(http_get "/printer/info" | grep -o '"state_message": *"[^"]*"' | head -1)
    log "Uninstall: WARNING: Klipper not ready after restart: ${msg:-no answer}"
    exit 1
fi
