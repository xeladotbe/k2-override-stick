#!/bin/sh /etc/rc.common
# Copyright (c) 2026 Alexander Martin, MIT License
# https://github.com/xeladotbe/k2-override-stick
#
# Boot counterpart of /etc/hotplug.d/block/95-k2-overrides. Coldplug may fire
# before Klipper is up, or not at all, so once the system is up: apply the
# stick if it is there, else the printer's own copy (repairs what a firmware
# update reset, installs modules that were switched on). Runs in the background.
START=99

STICK_BOOTSTRAP="/mnt/exUDISK/k2-overrides/scripts/bootstrap.sh"
PRINTER_BOOTSTRAP="/mnt/UDISK/.k2-overrides/source/scripts/bootstrap.sh"

boot_apply() {
    tries=0
    while [ $tries -lt 20 ]; do
        mount | grep -q "/mnt/exUDISK" && break
        sleep 2
        tries=$((tries + 1))
    done

    if [ -f "$STICK_BOOTSTRAP" ]; then
        logger -t k2-overrides "Boot: stick found, applying it"
        sh "$STICK_BOOTSTRAP"
    elif [ -f "$PRINTER_BOOTSTRAP" ]; then
        logger -t k2-overrides "Boot: applying the printer's copy"
        sh "$PRINTER_BOOTSTRAP"
    fi
}

start() {
    boot_apply >/dev/null 2>&1 &
}
