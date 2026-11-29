# Troubleshooting

**Check the log first:**

```sh
ssh root@<printer-ip> "logread | grep k2-overrides"
```

| Problem | What to do |
|---|---|
| The stick isn't recognized after pulling and re-plugging it (the display shows it empty) | The previous unplug didn't unmount it cleanly. Restart the printer with the stick plugged in. |
| No `[K2_OVERRIDES]` lines at the print start although the stick is plugged in | `K2_STATUS` shows `Override active: 0`? The log shows `Stick removed` when the stick briefly dropped off the USB bus; a stick that is back within 15 s keeps the overrides on. Check that it sits firmly, re-plug it, or `SET_OVERRIDE_ACTIVE VALUE=1`. |
| Nothing happens when plugging in the stick | Is the folder called exactly `k2-overrides` and on the root of the stick? Is the stick mounted (`ssh root@<printer-ip> "mount \| grep exUDISK"`)? Was the bootstrap run once by hand ([installation step 2](quick-start.md#2-plug-it-in-and-run-the-bootstrap-once)), and again after the last firmware update? |
| Klipper shows an error after plugging in | The log shows `Klipper not ready after restart: ...` with the reason; `klippy.log` (Fluidd → logs) has the details. To get back to stock quickly, see [Uninstalling](#uninstalling). |
| `Unknown command ..._STOCK` | A stock macro wasn't renamed, e.g. a firmware update restored Creality's `gcode_macro.cfg`. Stick installation: run `ssh root@<printer-ip> "rm /mnt/UDISK/.k2-overrides/version"` and the bootstrap again. Manual installation: redo [step 3](manual-installation.md#manual-installation-without-stick-or-ssh). |
| Z-offset or soak ignore the material/plate | Does the `Plan:` line show your material and plate? If not, check the [slicer setup](quick-start.md#slicer-setup). Plate names must match exactly, including upper/lower case. |
| A setting shows `0` unexpectedly | In the advanced notation, your `00_user_config.cfg` lists the setting without a `'default'` (it replaces the default completely), or an outer `'default'` per plate lacks its own `'default'`. See [Configuration](configuration.md#configuration). |
| `00_user_config.cfg on the stick was not applied` | The named setting or heading isn't written correctly (see [Configuration](configuration.md#configuration): spelling, `on` before the plate, a dot in numbers; advanced notation: quotes, commas, braces, indentation). The log says what is wrong. Fix it on the stick and plug it in again. |
| Fluidd shows no temperatures, macros or limits | A setting with an invalid value, e.g. `variable_tune_profile: {'best'}` instead of `'best'`, got onto the printer (manual installation, or an older version of the stick). Fix it and restart Klipper (stick installation: plug the stick in again). |
| `ERROR: ...` lines at the print start | A `K2_` parameter or `MATERIAL`/`BED_TYPE` value was rejected; the line says why. |
| A full mesh before every print, even with "Print Calibration" off | Check `printer.cfg` → `[virtual_sdcard]` → `forced_leveling`: it must be `false` (the `Plan:` line and `K2_STATUS` warn when it's on). The stick installation sets it on every boot; a manual installation has to, see [step 6](manual-installation.md#manual-installation-without-stick-or-ssh). Also check the slicer's start G-code: a profile made for another firmware may call `BED_MESH_CALIBRATE` itself. |
| Something behaves oddly after a firmware update | Stick installation: run `sh /mnt/UDISK/.k2-overrides/source/scripts/uninstall.sh`, then the bootstrap again ([installation step 2](quick-start.md#2-plug-it-in-and-run-the-bootstrap-once)); that rebuilds everything from scratch. |

## Updating and firmware updates

**Changed a setting:** see [Changing settings later](configuration.md#changing-settings-later).

**Got a new version of this project:** download the ZIP again as in
[installation step 1](quick-start.md#1-prepare-the-usb-stick), pull the stick, copy the new
`k2-overrides` folder onto it and plug it back in. Your `00_user_config.cfg`
isn't in the download, so it stays as it is. The
printer applies them automatically and only restarts Klipper if something
actually changed. If a new version renames or removes files, delete the old ones
from the stick as well; the printer-side copies are cleaned up automatically.

With the stick left in the printer, the same works over the network:

```sh
scp -O -r k2-overrides root@<printer-ip>:/mnt/exUDISK/
ssh root@<printer-ip> "sh /mnt/exUDISK/k2-overrides/scripts/bootstrap.sh"
```

(`scp` needs `-O` because the printer has no SFTP server.)

**After a firmware update or factory reset:** before the next print, make sure
the bootstrap ran once:

- **The trigger scripts survived** (the update to V1.1.7.0 kept them, and the
  printer's config too, but replaced Creality's `gcode_macro.cfg`): reboot with
  the stick plugged in, or re-plug it. The bootstrap notices that
  `gcode_macro.cfg` is Creality's original again and reinstalls the overrides
  (`logread | grep k2-overrides` shows `gcode_macro.cfg is stock again`).
- **Everything was wiped** (factory reset): run the bootstrap once by hand, as
  in [installation step 2](quick-start.md#2-plug-it-in-and-run-the-bootstrap-once).

Cached meshes that are gone get measured again on the first prints.

## Uninstalling

**Temporarily:** pull the stick (or `SET_OVERRIDE_ACTIVE VALUE=0`). The printer
behaves like stock about 15 s later.

**Completely:** with the stick plugged in and no print running, run

```sh
ssh root@<printer-ip> "sh /mnt/exUDISK/k2-overrides/scripts/uninstall.sh"
```

It removes the trigger scripts, the cached mesh profiles (`bed_mesh_*`), the
includes and files in the printer's config and gives the stock macros their
names back, then restarts Klipper. Afterwards the stick does nothing anymore,
even when plugged in; delete the `k2-overrides` folder from it whenever you
like. A factory reset removes everything as well.

## Known limitations

- Only tested on the K2 Plus with firmware V1.1.6.4 and V1.1.7.0. A user
  reported it working on a K2 Pro with V1.1.6.4. The K2 uses the same Klipper
  firmware family and might work, but is untested; feedback is welcome. If the stock macros differ, the bootstrap stops with a warning in
  the log and the printer stays stock.
- Creality's calibration always overwrites the `default` mesh profile as well;
  that is firmware behavior.
- The chamber temperature is part of the mesh profile name but is currently
  always `0` unless your start G-code sets a chamber target.
