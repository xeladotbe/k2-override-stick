#!/bin/sh
# Copyright (c) 2026 Alexander Martin, MIT License
# https://github.com/xeladotbe/k2-override-stick
#
# Plugging in a stick with k2-overrides installs what is on it. Pulling it changes nothing, the printer has its own copy.
# Any USB disk (sda, sdb, ...): a stick that wasn't cleanly unmounted can come back as sdb.
case "$DEVNAME" in
    sd*) ;;
    *) exit 0 ;;
esac

[ "$ACTION" = "add" ] || exit 0

for i in 1 2 3 4 5; do
    mount | grep -q "/mnt/exUDISK" && break
    sleep 1
done

BOOTSTRAP="/mnt/exUDISK/k2-overrides/scripts/bootstrap.sh"
if [ -f "$BOOTSTRAP" ]; then
    logger -t k2-overrides "Stick detected, applying it"
    # Background: at boot this can wait for Klipper, and must not block the hotplug handler.
    sh "$BOOTSTRAP" >/dev/null 2>&1 &
fi
