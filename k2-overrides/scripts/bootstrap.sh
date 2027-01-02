#!/bin/sh
# Copyright (c) 2026 Alexander Martin, MIT License
# https://github.com/xeladotbe/k2-override-stick

set -e

# Run from a private copy in /tmp: a shell keeps its script file open, and a
# stick with open files can't be unmounted when pulled (it then stays mounted
# as a dead device and the next plug-in comes up as sdb, unmounted). The stick
# is only read briefly (cfg sync) after this.
if [ -z "$K2_STICK_ROOT" ]; then
    src_scripts="$(cd "$(dirname "$0")" && pwd)"
    run_dir="/tmp/k2-overrides-run.$$"
    mkdir -p "$run_dir"
    cp -r "$src_scripts/." "$run_dir/"
    K2_STICK_ROOT="$(cd "$src_scripts/.." && pwd)" exec sh "$run_dir/bootstrap.sh" "$@"
fi

# -f / --force: run even if a print seems to be running (the Klipper restart kills it).
FORCE=0
case "$1" in -f|--force) FORCE=1 ;; esac

CONFIG_DIR="/mnt/UDISK/printer_data/config"
CUSTOM_DIR="$CONFIG_DIR/custom"
PRINTER_CFG="$CONFIG_DIR/printer.cfg"
CACHE_DIR="/mnt/UDISK/.k2-overrides"
EXTRAS_DIR="/usr/share/klipper/klippy/extras"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
STICK_ROOT="$K2_STICK_ROOT"

cleanup_run_dir() {
    case "$SCRIPT_DIR" in /tmp/k2-overrides-run.*) rm -rf "$SCRIPT_DIR" ;; esac
}
trap cleanup_run_dir EXIT

. "$SCRIPT_DIR/common.sh"

# One run at a time (hotplug coldplug, boot script and manual runs can overlap);
# /tmp is a tmpfs, so a stale lock can't survive a reboot.
LOCK_DIR="/tmp/k2-overrides.lock"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    echo "Another bootstrap is already running (stick plugged in or printer booting), it applies the overrides; nothing done here. Its progress: logread | grep k2-overrides"
    logger -t k2-overrides "bootstrap already running, skipping"
    exit 0
fi
trap 'rmdir "$LOCK_DIR"; cleanup_run_dir' EXIT

# The printer-side triggers (hotplug + boot script) live on the stick too and
# are (re)installed here when missing or outdated. A fresh or reset printer
# therefore needs just one manual bootstrap run, later updates come along.
install_printer_file() {
    src="$1"
    dst="$2"
    mode="$3"
    if cmp -s "$src" "$dst" 2>/dev/null; then
        return 1
    fi
    cp "$src" "$dst.tmp"
    chmod "$mode" "$dst.tmp"
    mv "$dst.tmp" "$dst"
    logger -t k2-overrides "Installed $dst"
}
install_printer_file "$SCRIPT_DIR/printer/hotplug.sh" /etc/hotplug.d/block/95-k2-overrides 700 || true
install_printer_file "$SCRIPT_DIR/printer/init.sh" /etc/init.d/k2-overrides 755 || true
if ! ls /etc/rc.d/S*k2-overrides >/dev/null 2>&1; then
    /etc/init.d/k2-overrides enable || logger -t k2-overrides "WARNING: could not enable the boot script"
fi

# Right after boot Klipper/Moonraker may still be starting; the restart and
# SET_OVERRIDE_ACTIVE calls below need them.
wait_klippy_settled || logger -t k2-overrides "WARNING: Klipper/Moonraker not answering, continuing anyway"

# Nothing while printing: the Klipper restart below would kill the print. The
# switch alone is safe (only START_PRINT reads it): a stick that dropped off
# the USB bus mid-print and came back would otherwise leave the next print stock.
# PRINT_UNKNOWN (Moonraker silent): the files are still written -- that can't
# disturb a print -- but the restart at the end is skipped, since a print may
# well be running. The settings then apply at the next restart.
PRINT_UNKNOWN=0

if [ "$FORCE" = "0" ]; then
    PRINT_STATE=0
    print_running || PRINT_STATE=$?

    if [ "$PRINT_STATE" = "0" ]; then
        if http_get "/printer/objects/list" | grep -q '"gcode_macro SET_OVERRIDE_ACTIVE"'; then
            gcode_call "SET_OVERRIDE_ACTIVE VALUE=1"
            msg="A print is running: overrides active, config not updated. Re-plug the stick or run the bootstrap again after it (or with -f)."
        else
            msg="A print is running, nothing changed. Re-plug the stick or run the bootstrap again after it (or with -f)."
        fi
        echo "$msg"
        logger -t k2-overrides "$msg"
        exit 0
    fi

    if [ "$PRINT_STATE" = "2" ]; then
        PRINT_UNKNOWN=1
        msg="WARNING: Moonraker is not answering, so it is unknown whether a print is running: config is written, but Klipper is not restarted. Run the bootstrap again (or with -f) to activate it."
        echo "$msg"
        logger -t k2-overrides "$msg"
    fi
fi

mkdir -p "$CUSTOM_DIR" "$CACHE_DIR"

# Safety copy of the pristine stock gcode_macro.cfg. It is pristine exactly
# when it has no _STOCK section of ours: the first time, and again after a
# firmware update that replaces gcode_macro.cfg but keeps /mnt/UDISK (seen
# with V1.1.7.0). Then the backup is refreshed and the migrations replayed
# (the version file survived, but our renames are gone). Restore with:
#   cp /mnt/UDISK/.k2-overrides/gcode_macro.cfg.orig /mnt/UDISK/printer_data/config/gcode_macro.cfg
GCODE_MACRO_CFG="$CONFIG_DIR/gcode_macro.cfg"
GCODE_MACRO_BACKUP="$CACHE_DIR/gcode_macro.cfg.orig"
STOCK_IS_PRISTINE=0
if [ -f "$GCODE_MACRO_CFG" ] && ! grep -q '^\[gcode_macro [A-Z0-9_]*_STOCK\]' "$GCODE_MACRO_CFG"; then
    STOCK_IS_PRISTINE=1
    cp "$GCODE_MACRO_CFG" "$GCODE_MACRO_BACKUP"
    logger -t k2-overrides "Backed up pristine gcode_macro.cfg"
fi

CHANGED=0

# Our save_variables (K2_HEAT_SOAK_CALIBRATE results, mesh cache records). Firmware V1.1.8.0
# deleted the file (#11). Klipper writes a new one right at startup
# (_K2_MIGRATE, SET_OVERRIDE_ACTIVE), so "lost" means none of our data in it.
# Then the backup of the last run comes back, the printer's own copy first (a
# stick may have been used on another printer). Not with PRINT_UNKNOWN: without
# the restart below, Klipper would write its own variables over it.
VARS_FILE="$CUSTOM_DIR/.variables.cfg"
VARS_BACKUP="$CACHE_DIR/variables.cfg.bak"
VARS_STICK_BACKUP="$STICK_ROOT/.variables.cfg.bak"
VARS_RESTORED=""

has_k2_data() {
    grep -qE '^k2_(tune|tune_runs|tune_missing|mesh_refs|mesh_checks|mesh_uses)[[:space:]]*=' "$1" 2>/dev/null
}

if [ "$PRINT_UNKNOWN" = "0" ] && ! has_k2_data "$VARS_FILE"; then
    for b in "$VARS_BACKUP" "$VARS_STICK_BACKUP"; do
        if has_k2_data "$b"; then
            cp "$b" "$VARS_FILE.tmp"
            mv "$VARS_FILE.tmp" "$VARS_FILE"
            VARS_RESTORED=$([ "$b" = "$VARS_BACKUP" ] && echo printer || echo stick)
            CHANGED=1
            logger -t k2-overrides "custom/.variables.cfg had none of our data (firmware update?), restored $b"
            break
        fi
    done
fi

if has_k2_data "$VARS_FILE"; then
    if ! cmp -s "$VARS_FILE" "$VARS_BACKUP"; then
        cp "$VARS_FILE" "$VARS_BACKUP.tmp"
        mv "$VARS_BACKUP.tmp" "$VARS_BACKUP"
    fi
    if ! cmp -s "$VARS_FILE" "$VARS_STICK_BACKUP"; then
        { cp "$VARS_FILE" "$VARS_STICK_BACKUP.tmp" && mv "$VARS_STICK_BACKUP.tmp" "$VARS_STICK_BACKUP"; } 2>/dev/null \
            || logger -t k2-overrides "WARNING: could not back up .variables.cfg to the stick"
    fi
fi

# Our .cfg files on the stick, in include order. Two kinds are left out, see
# skipped_cfg_reason: they are not copied, not included and not kept in
# custom/. Silent here, since this runs several times; warned about once below.
stick_cfgs() {
    for f in "$STICK_ROOT"/*.cfg; do
        if [ -f "$f" ] && [ -z "$(skipped_cfg_reason "$(basename "$f")")" ]; then
            basename "$f"
        fi
    done
}

# Why a .cfg on the stick is ignored, empty if it is fine. A second
# 00_user_config*.cfg is the dangerous one: k2_overrides.cfg includes that
# pattern (a literal include of a missing file is an error), Klipper reads the
# matches in sorted order, and "_" sorts after "." -- so a backup named
# 00_user_config_old.cfg would quietly override the real settings. A name with
# a space would break the word-split manifest loop and never be retired.
skipped_cfg_reason() {
    case "$1" in
        *" "*) echo "its name contains a space" ;;
        00_user_config.cfg) ;;
        00_user_config*.cfg) echo "[include 00_user_config*.cfg] would read it after 00_user_config.cfg and its values would win" ;;
    esac
}

for f in "$STICK_ROOT"/*.cfg; do
    if [ -f "$f" ]; then
        reason="$(skipped_cfg_reason "$(basename "$f")")"
        if [ -n "$reason" ]; then
            msg="WARNING: ignoring $(basename "$f") on the stick: $reason. Rename it to something that is not a .cfg, e.g. 00_user_config_old.txt."
            echo "$msg"
            logger -t k2-overrides "$msg"
        fi
    fi
done


# Matches every [include custom/<one of our files>] line in printer.cfg. The
# dot becomes [.] rather than \.: GNU sed and BusyBox sed disagree on how many
# backslashes a replacement needs, a bracket needs none.
our_includes_re() {
    inc_re=""
    for inc_name in $(stick_cfgs); do
        inc_re="${inc_re:+$inc_re|}$(echo "$inc_name" | sed 's/\./[.]/g')"
    done
    echo "^[[:space:]]*\\[include custom/($inc_re)\\][[:space:]]*\$"
}

# The stock macros our custom/*.cfg redefine have to exist, as themselves or
# already renamed (migration_1 lists the same names). On firmware that lacks
# one, rename_stock_macro returns 1 and set -e ends the run in the middle of
# migration_1: some macros renamed, no version file, no include -- a printer
# without START_PRINT, and every later bootstrap stops at the same place. So
# check before writing anything, and pull our include if it is already there:
# our macros would otherwise merge into the stock ones of the same name.
HOOKED_MACROS="START_PRINT PRINT_PREPARE_CLEAR BED_MESH_CALIBRATE_START_PRINT END_PRINT RESUME_EXTERNAL_PROCESS PRINT_TEMP_SET"
MISSING=""
for name in $HOOKED_MACROS; do
    if ! grep -qE "^\[gcode_macro ${name}(_STOCK)?\]" "$GCODE_MACRO_CFG" 2>/dev/null; then
        MISSING="${MISSING:+$MISSING, }$name"
    fi
done

if [ -n "$MISSING" ]; then
    msg="ERROR: $GCODE_MACRO_CFG has no section for: $MISSING. Nothing was changed, the printer runs stock. Unsupported firmware, or a gcode_macro.cfg that was replaced?"
    echo "$msg"
    logger -t k2-overrides "$msg"

    INC_RE=$(our_includes_re)
    if grep -qE "$INC_RE" "$PRINTER_CFG" 2>/dev/null; then
        grep -vE "$INC_RE" "$PRINTER_CFG" > "$PRINTER_CFG.tmp5"
        mv "$PRINTER_CFG.tmp5" "$PRINTER_CFG"
        logger -t k2-overrides "Removed the include of our config, restarting Klipper"
        restart_klipper
    fi

    exit 1
fi

# Klipper merges same-named [gcode_macro X] sections across included files
# key-by-key instead of layering them (confirmed on real hardware
# 2026-09-27) -- rename_existing can't be used from a separately-included
# file to wrap another [gcode_macro]-defined macro, only genuine built-in
# commands from other extras modules. So we do the rename ourselves,
# directly in gcode_macro.cfg, exactly like rename_existing would if it
# could: this frees up the original name so our own custom/*.cfg can define
# it fresh with no merge conflict, calling the renamed original first.
rename_stock_macro() {
    name="$1"
    file="$2"

    if grep -q "^\[gcode_macro ${name}_STOCK\]" "$file" 2>/dev/null; then
        return 0  # already renamed on a previous bootstrap -- nothing to do
    fi

    line_raw=$(grep -n "^\[gcode_macro $name\]" "$file" 2>/dev/null | head -1)
    line_num="${line_raw%%:*}"

    if [ -z "$line_num" ]; then
        logger -t k2-overrides "WARNING: [gcode_macro $name] not found in $file -- can't rename, override for $name won't take effect"
        return 1
    fi

    head -n $((line_num - 1)) "$file" > "$file.tmp"
    echo "[gcode_macro ${name}_STOCK]" >> "$file.tmp"
    tail -n "+$((line_num + 1))" "$file" >> "$file.tmp"
    mv "$file.tmp" "$file"
    logger -t k2-overrides "Renamed [gcode_macro $name] to ${name}_STOCK in $(basename "$file")"
    CHANGED=1
}

# Structural changes to the stock gcode_macro.cfg (renames, etc.) are
# tracked as numbered, ordered migrations instead of just being run
# unconditionally on every bootstrap. This isn't needed for idempotency --
# rename_stock_macro already self-checks via the _STOCK marker -- it's so a
# stick that's already deployed and later updated to a newer version of this
# repo has a defined, ordered list of "what's new since your version" to
# apply, instead of relying on every future structural change staying
# independently self-idempotent forever. The version file only ever moves
# forward; a stick that predates this mechanism (no version file yet) starts
# at 0 and replays every migration from the start -- safe regardless, since
# each step is still idempotent via rename_stock_macro's own check.
MIGRATIONS_VERSION_FILE="$CACHE_DIR/version"
CURRENT_VERSION=$(cat "$MIGRATIONS_VERSION_FILE" 2>/dev/null || echo 0)
CURRENT_VERSION=${CURRENT_VERSION:-0}
if [ "$STOCK_IS_PRISTINE" = "1" ] && [ "$CURRENT_VERSION" != "0" ]; then
    logger -t k2-overrides "gcode_macro.cfg is stock again (firmware update?), replaying migrations"
    CURRENT_VERSION=0
fi
LATEST_VERSION=1

migration_1() {
    # Free up the stock macros our custom/*.cfg redefine (see rename_stock_macro).
    # CANCEL_PRINT and RESUME can't be renamed (they carry their own
    # rename_existing), so END_PRINT and RESUME_EXTERNAL_PROCESS, which they
    # call, are hooked instead (docs/DESIGN.md). Same names as HOOKED_MACROS;
    # a shipped migration is never redefined, so keep this list as it is.
    rename_stock_macro START_PRINT "$GCODE_MACRO_CFG"
    rename_stock_macro PRINT_PREPARE_CLEAR "$GCODE_MACRO_CFG"
    rename_stock_macro BED_MESH_CALIBRATE_START_PRINT "$GCODE_MACRO_CFG"
    rename_stock_macro END_PRINT "$GCODE_MACRO_CFG"
    rename_stock_macro RESUME_EXTERNAL_PROCESS "$GCODE_MACRO_CFG"
    rename_stock_macro PRINT_TEMP_SET "$GCODE_MACRO_CFG"
}

v=$((CURRENT_VERSION + 1))
while [ "$v" -le "$LATEST_VERSION" ]; do
    "migration_$v"
    echo "$v" > "$MIGRATIONS_VERSION_FILE"
    logger -t k2-overrides "Applied migration $v"
    v=$((v + 1))
done

# The user's own settings; not shipped, so an update can't overwrite them.
if [ ! -f "$STICK_ROOT/00_user_config.cfg" ]; then
    if cp "$STICK_ROOT/00_user_config.cfg.example" "$STICK_ROOT/00_user_config.cfg"; then
        logger -t k2-overrides "Created 00_user_config.cfg on the stick"
    else
        logger -t k2-overrides "WARNING: could not create 00_user_config.cfg on the stick, using the defaults"
    fi
fi

# Read after 00_user_config.cfg was created above, so a first run sees it too.
CURRENT_CFGS=$(stick_cfgs)

is_current_cfg() {
    for cur_name in $CURRENT_CFGS; do
        if [ "$cur_name" = "$1" ]; then
            return 0
        fi
    done
    return 1
}

# The user config is not copied as it is: a typo in it can stop Klipper, or blank
# out Fluidd while Klipper runs, and its [k2_settings ...] sections are not
# Klipper's. user_config.py (run by Klipper's Python) checks and translates it.
USER_CFG="00_user_config.cfg"
SYNC_CFGS=$(echo "$CURRENT_CFGS" | grep -vx "$USER_CFG" || true)

if echo "$SYNC_CFGS" | sync_cfg_files "$STICK_ROOT" "$CUSTOM_DIR" "Copied"; then
    CHANGED=1
fi

KLIPPER_PYTHON=$(http_get "/printer/info" | grep -o '"python_path": *"[^"]*"' | head -1 | sed 's/.*: *"//; s/"$//')
if [ ! -x "$KLIPPER_PYTHON" ]; then
    KLIPPER_PYTHON=$(command -v python3 || command -v python || true)
fi

# check_user_cfg <file> [<out>]: 0 = fine (and <out> written), 1 = don't use it
# (CHECK_OUTPUT: where, then why). Without a working Python a file is used as it
# is, unless it has [k2_settings] sections, which Klipper can't read.
check_user_cfg() {
    rc=0
    CHECK_OUTPUT=$("$KLIPPER_PYTHON" -I "$SCRIPT_DIR/user_config.py" "$1" "$STICK_ROOT/00_defaults.cfg" ${2:+"$2"} 2>/dev/null) || rc=$?
    case "$rc" in
        0) return 0 ;;
        3) return 1 ;;
    esac
    if grep -qi '^[[:space:]]*\[k2' "$1"; then
        CHECK_OUTPUT="k2_settings
[k2_settings] sections need Python on the printer, which failed (exit $rc)"
        return 1
    fi
    logger -t k2-overrides "WARNING: could not check $1 (exit $rc), using it unchecked"
    if [ -n "$2" ]; then
        cp "$1" "$2"
    fi
    return 0
}

# Settings that K2_SAVE wrote on the printer while the stick was out or not writable: entered on the stick first, or its
# older values would come back. A value changed on the stick since then stays.
UNSAVED="$CACHE_DIR/unsaved_settings.json"
if [ -f "$UNSAVED" ] && [ -f "$STICK_ROOT/$USER_CFG" ]; then
    if note=$("$KLIPPER_PYTHON" -I "$SCRIPT_DIR/user_config.py" --carry "$STICK_ROOT/$USER_CFG" "$STICK_ROOT/00_defaults.cfg" "$UNSAVED" 2>/dev/null); then
        rm -f "$UNSAVED"
        logger -t k2-overrides "Entered the settings saved by K2_SAVE on the stick. $note"
    else
        logger -t k2-overrides "WARNING: could not enter the settings saved by K2_SAVE on the stick, trying again next time"
    fi
fi

REJECTED=""
GENERATED_DIR="$SCRIPT_DIR/generated"
mkdir -p "$GENERATED_DIR"

if [ -f "$STICK_ROOT/$USER_CFG" ]; then
    if check_user_cfg "$STICK_ROOT/$USER_CFG" "$GENERATED_DIR/$USER_CFG"; then
        if echo "$USER_CFG" | sync_cfg_files "$GENERATED_DIR" "$CUSTOM_DIR" "Copied"; then
            CHANGED=1
        fi
    else
        REJECTED=$(echo "$CHECK_OUTPUT" | head -n 1)
        reason=$(echo "$CHECK_OUTPUT" | tail -n +2)

        # An older bootstrap may have installed a broken file already.
        if [ -f "$CUSTOM_DIR/$USER_CFG" ] && ! check_user_cfg "$CUSTOM_DIR/$USER_CFG"; then
            rm -f "$CUSTOM_DIR/$USER_CFG"
            CHANGED=1
        fi
        if [ -f "$CUSTOM_DIR/$USER_CFG" ]; then
            fallback="the previous settings stay"
        else
            fallback="the defaults apply"
        fi

        msg="ERROR: $USER_CFG was not applied, $fallback. $reason. Fix it on the stick and plug it in again."
        echo "$msg"
        logger -t k2-overrides "$msg"
    fi
fi

# Our Klipper modules (docs/DESIGN.md: "Installing the module"): each installed only while the user's settings switch it
# on somewhere, removed otherwise (k2_config: always). Its section lies next to it, k2_overrides.cfg includes it with a wildcard. A problem
# here never ends the run: without dynamic_bed_mesh prints soak as usual, without k2_macro_cache Klipper starts slower,
# without k2_config there is no K2_SET and K2_SAVE.
module_wanted() {  # <setting> <regex of the value that switches it on>
    awk -v name="$1" -v value="$2" '
        /^[^[:space:]#;]/ { on = 0 }
        $0 ~ ("^variable_" name "[[:space:]]*[:=]") { on = 1 }
        on && $0 ~ ("[:=][[:space:]]*" value) { hit = 1 }
        END { exit hit ? 0 : 1 }
    ' "$CUSTOM_DIR/$USER_CFG" 2>/dev/null
}

module_note() {
    echo "$1"
    logger -t k2-overrides "$1"
}

put_file() {
    cp "$1" "$2.tmp" && mv "$2.tmp" "$2" && return 0
    rm -f "${2:?}.tmp"
    return 1
}

# The version Klipper did not start with, one file per module.
module_failed_file() {
    case "$1" in
        dynamic_bed_mesh) echo "$CACHE_DIR/module_failed" ;;
        *) echo "$CACHE_DIR/module_failed_$1" ;;
    esac
}

MODULES_NEW=""
MODULES_UPDATED=""

install_module() {  # <module> <what it imports> <setting, '' = always> <regex as in module_wanted>
    MODULE_SRC="$STICK_ROOT/modules/$1"
    MODULE_DST="$EXTRAS_DIR/$1"

    if { [ -z "$3" ] || module_wanted "$3" "$4"; } && [ -f "$MODULE_SRC.py" ] && [ -f "$MODULE_SRC.cfg" ]; then
        if [ ! -d "$EXTRAS_DIR" ]; then
            module_note "WARNING: $1 not installed, there is no $EXTRAS_DIR"
        elif cmp -s "$MODULE_SRC.py" "$(module_failed_file "$1")"; then
            module_note "WARNING: $1 not installed, Klipper did not start with this version before"
        elif ! cmp -s "$MODULE_SRC.py" "$MODULE_DST.py" || ! cmp -s "$MODULE_SRC.cfg" "$MODULE_DST.cfg"; then
            if ! "$KLIPPER_PYTHON" -I -c "import sys, $2; compile(open(sys.argv[1]).read(), sys.argv[1], 'exec')" "$MODULE_SRC.py" 2>/dev/null; then
                module_note "WARNING: $1 not installed, Klipper's Python can't run it"
                return 0
            fi

            # A new section needs the restart below. A newer module alone doesn't: Klipper keeps the loaded one until power off.
            SECTION_CHANGED=1
            if cmp -s "$MODULE_SRC.cfg" "$MODULE_DST.cfg"; then SECTION_CHANGED=0; fi
            MODULE_KIND=""
            if [ ! -f "$MODULE_DST.cfg" ]; then
                MODULE_KIND="new"
            elif ! cmp -s "$MODULE_SRC.py" "$MODULE_DST.py"; then
                MODULE_KIND="updated"
            fi

            if put_file "$MODULE_SRC.py" "$MODULE_DST.py" && put_file "$MODULE_SRC.cfg" "$MODULE_DST.cfg"; then
                if [ "$SECTION_CHANGED" = "1" ]; then CHANGED=1; fi
                case "$MODULE_KIND" in
                    new) MODULES_NEW="$MODULES_NEW $1" ;;
                    updated) MODULES_UPDATED="$MODULES_UPDATED $1" ;;
                esac
                logger -t k2-overrides "Installed the $1 module"
            else
                module_note "WARNING: could not copy the $1 module to $EXTRAS_DIR"
            fi
        fi
    elif [ -f "$MODULE_DST.cfg" ]; then
        # The module stays: Klipper may restart into a printer.cfg that names it. Without its section it is never loaded.
        rm -f "${MODULE_DST:?}.cfg"
        CHANGED=1
        logger -t k2-overrides "$1 is off in the settings, removed its section"
    fi
}

install_module dynamic_bed_mesh numpy dynamic_bed_mesh '1([.]0*)?([^0-9.]|$)'
install_module k2_macro_cache jinja2 macro_cache "[\"']on[\"']"

# k2_config changes the settings file with the same code that checks it here: first that file, then the module.
USER_CONFIG_PY="$EXTRAS_DIR/k2_user_config.py"
if [ -d "$EXTRAS_DIR" ] && [ -f "$STICK_ROOT/modules/k2_config.py" ] && ! cmp -s "$SCRIPT_DIR/user_config.py" "$USER_CONFIG_PY"; then
    if put_file "$SCRIPT_DIR/user_config.py" "$USER_CONFIG_PY"; then
        if [ -f "$EXTRAS_DIR/k2_config.cfg" ] && cmp -s "$STICK_ROOT/modules/k2_config.py" "$EXTRAS_DIR/k2_config.py"; then
            MODULES_UPDATED="$MODULES_UPDATED k2_config"
        fi
    fi
fi
if cmp -s "$SCRIPT_DIR/user_config.py" "$USER_CONFIG_PY"; then
    install_module k2_config "ast, configparser" ''
fi

# A .cfg that an earlier bootstrap installed but that is no longer one of ours
# (gone from the stick, renamed, retired, or now ignored) would otherwise stay
# included forever, stale macros and all. The manifest lists what we installed,
# so files someone else put into custom/ are never touched.
MANIFEST="$CACHE_DIR/installed.list"
PREVIOUS=$(cat "$MANIFEST" 2>/dev/null || true)
for name in $PREVIOUS; do
    case "$name" in
        */*) ;;  # hooks/<file>: always retired
        *) if is_current_cfg "$name"; then continue; fi ;;
    esac
    pattern="^[[:space:]]*\[include custom/$(echo "$name" | sed 's/\./[.]/g')\]"
    if grep -q "$pattern" "$PRINTER_CFG" 2>/dev/null; then
        grep -v "$pattern" "$PRINTER_CFG" > "$PRINTER_CFG.tmp3" || true
        mv "$PRINTER_CFG.tmp3" "$PRINTER_CFG"
        CHANGED=1
        logger -t k2-overrides "Removed include of retired $name"
    fi
    if [ -f "$CUSTOM_DIR/$name" ]; then
        rm -f "$CUSTOM_DIR/$name"
        CHANGED=1
        logger -t k2-overrides "Removed retired custom/$name"
    fi
done
rmdir "$CUSTOM_DIR/hooks" 2>/dev/null || true
echo "$CURRENT_CFGS" > "$MANIFEST"

# printer.cfg includes only k2_overrides.cfg, which includes the rest (a
# wildcard [include custom/*.cfg] would break every SAVE_CONFIG). Includes of
# our other files (one per file in older versions) are dropped. If anything differs,
# the block is rewritten in front of the SAVE_CONFIG trailer (nothing may follow it).
WANTED="[include custom/k2_overrides.cfg]
"
OURS_RE=$(our_includes_re)
HAVE=$(grep -E "$OURS_RE" "$PRINTER_CFG" 2>/dev/null | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' || true)

if [ "$HAVE" != "$(printf '%s' "$WANTED")" ]; then
    OURS_RE="$OURS_RE" WANTED="$WANTED" awk '
        $0 ~ ENVIRON["OURS_RE"] { next }
        /^[[:space:]]*$/ { blanks++; next }
        !done && /^#\*# <---.*SAVE_CONFIG/ { printf "\n%s\n", ENVIRON["WANTED"]; done = 1; blanks = 0 }
        { while (blanks > 0) { print ""; blanks-- }; print }
        END { if (!done) printf "\n%s", ENVIRON["WANTED"] }
    ' "$PRINTER_CFG" > "$PRINTER_CFG.tmp"
    mv "$PRINTER_CFG.tmp" "$PRINTER_CFG"
    CHANGED=1
    logger -t k2-overrides "Rewrote the include of custom/k2_overrides.cfg"
fi

# Creality's forced_leveling makes the printer measure a full mesh before every
# print, whatever the slicer says, which defeats the soak and the mesh cache (a
# firmware update was seen switching it on). Only an existing "true" under
# [virtual_sdcard] is set to false: firmware without the option is left alone,
# an option Klipper doesn't know would stop it from starting.
if awk '
    /^[[:space:]]*\[/ { sec = $0 }
    sec ~ /^[[:space:]]*\[virtual_sdcard\]/ && /^[[:space:]]*forced_leveling[[:space:]]*[:=][[:space:]]*([Tt]rue|1)([[:space:]#;].*)?$/ {
        print "forced_leveling: false"; hit = 1; next
    }
    { print }
    END { exit hit ? 0 : 1 }
' "$PRINTER_CFG" > "$PRINTER_CFG.tmp4"; then
    mv "$PRINTER_CFG.tmp4" "$PRINTER_CFG"
    CHANGED=1
    logger -t k2-overrides "Set [virtual_sdcard] forced_leveling to false (it forces a full mesh before every print)"
else
    rm -f "$PRINTER_CFG.tmp4"
fi

# Cache teardown.sh (and its common.sh dependency) locally -- the stick is
# no longer mounted when it's removed.
cp "$SCRIPT_DIR/teardown.sh" "$CACHE_DIR/teardown.sh"
cp "$SCRIPT_DIR/common.sh" "$CACHE_DIR/common.sh"
chmod +x "$CACHE_DIR/teardown.sh"

if [ "$PRINT_UNKNOWN" = "1" ]; then
    logger -t k2-overrides "No restart and no SET_OVERRIDE_ACTIVE: Moonraker never answered, a print may be running"
    exit 1
fi

if [ "$CHANGED" = "1" ]; then
    logger -t k2-overrides "Config changed, triggering firmware restart"
    restart_klipper
    sleep 3
    READY=0
    wait_klippy_ready || READY=1
    # Modules installed just now: take their sections out again one by one, that decides which one was the reason.
    for name in $MODULES_NEW; do
        [ "$READY" = "1" ] || break
        rm -f "${EXTRAS_DIR:?}/${name:?}.cfg"
        restart_klipper
        sleep 3
        if wait_klippy_ready; then
            READY=0
            cp "$STICK_ROOT/modules/$name.py" "$(module_failed_file "$name")"
            module_note "WARNING: Klipper did not start with the $name module, removed it again (klippy.log says why)"
        fi
    done
    if [ "$READY" = "1" ]; then
        msg=$(http_get "/printer/info" | grep -o '"state_message": *"[^"]*"' | head -1)
        logger -t k2-overrides "WARNING: Klipper not ready after restart: ${msg:-no answer}"
        exit 1
    fi
    if [ -n "$KLIPPY_ERROR_SEEN" ]; then
        logger -t k2-overrides "WARNING: Klipper recovered from an error during restart: ${KLIPPY_ERROR_SEEN}"
    fi
fi

gcode_call "SET_OVERRIDE_ACTIVE VALUE=1"
# Shows a rejected user config in the console and K2_STATUS; without REJECTED= it clears that.
gcode_call "_K2_USER_CONFIG_CHECK${REJECTED:+ REJECTED='$REJECTED'}"
if [ -n "$VARS_RESTORED" ]; then
    gcode_call "_K2_DATA_RESTORED FROM=$VARS_RESTORED"
fi
for name in $MODULES_UPDATED; do
    gcode_call "_K2_MODULE_UPDATED NAME=$name"
done
logger -t k2-overrides "Overrides active"
