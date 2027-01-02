# Troubleshooting

**Check the log first:**

```sh
ssh root@<printer-ip> "logread | grep k2-overrides"
```

**Asking for help:** run [`K2_REPORT`](commands.md#status) with the material, plate and bed
temperature of the print in question, and paste its output in a code block, together with your printer model and
firmware version.

## Installation and stick

| Problem | What to do |
|---|---|
| The stick isn't recognized after pulling and re-plugging it (the display shows it empty) | The previous unplug didn't unmount it cleanly. Restart the printer with the stick plugged in. |
| Nothing happens when plugging in the stick | Is the folder called exactly `k2-overrides` and on the root of the stick? Is the stick mounted (`ssh root@<printer-ip> "mount \| grep exUDISK"`)? Was this project installed once ([quick start, step 1](quick-start.md#1-install)), and again after the last firmware update? |
| The printer suddenly runs an older version | A stick with an old `k2-overrides` folder was plugged in, its version counts. Run the [installer](quick-start.md#1-install) with the stick plugged in (it updates both), or delete the folder from the stick and run the installer again. |
| The log says `A print is running` | The bootstrap changes nothing during a print, since its Klipper restart would end it. Run the installer again or plug the stick in again afterwards, or run the bootstrap with `-f` anyway (a Klipper that has shut down doesn't count as printing). |
| Klipper shows an error after the installation | The log shows `Klipper not ready after restart: ...` with the reason; `klippy.log` (Fluidd → logs) has the details. To get back to stock quickly, see [Uninstalling](#uninstalling). |
| `Unknown command ..._STOCK` | A stock macro wasn't renamed, e.g. a firmware update restored Creality's `gcode_macro.cfg`. Run `ssh root@<printer-ip> "rm /mnt/UDISK/.k2-overrides/version"`, then switch the printer off and on. [Manual installation](manual-installation.md): redo step 3. |
| Something behaves oddly after a firmware update | [Uninstall completely](#uninstalling), then [install again](quick-start.md#1-install). That rebuilds everything from scratch, but the cached meshes, `K2_HEAT_SOAK_CALIBRATE` results and, without a stick, your settings are gone. |

## Settings and prints

| Problem | What to do |
|---|---|
| `00_user_config.cfg was not applied` | The named setting or heading isn't written correctly: spelling, `on` before the plate, a dot in numbers; in the advanced notation quotes, commas, braces, indentation (see [Configuration](configuration.md#configuration)). A `[k2_settings ...]` heading must not sit between `[gcode_macro USER_CONFIG]` and its `gcode:` line (put it after the whole block), and a heading has exactly one `[` and one `]`. The log says what is wrong. With a stick, fix the file on it and plug it in again. Without one, your file is now called `custom/00_user_config_rejected.txt` and the previous settings are back: fix it there and switch the printer off and on, or delete it. |
| No `[K2_OVERRIDES]` lines at the print start | Does `K2_STATUS` show `Override active: 0`? Then they are switched off: run `SET_OVERRIDE_ACTIVE VALUE=1`. Up to v0.8, pulling the stick switched them off. |
| Z-offset or soak ignore the material/plate | Does the `Plan:` line show your material and plate? If not, check the [slicer setup](quick-start.md#2-set-up-the-slicer). Plate names must match exactly, including upper/lower case. |
| A setting shows `0` unexpectedly | In the advanced notation, your file lists the setting without a `'default'` (it replaces the default completely), or an outer `'default'` per plate lacks its own `'default'`. |
| The print stays paused after the soak with an error | The start sequence stopped (e.g. a probing error). **Resume** runs it again; cancel the print if it keeps failing. |
| `ERROR: ...` lines at the print start | A `K2_` parameter or `MATERIAL`/`BED_TYPE` value was rejected; the line says why. |
| A full mesh before every print, even with "Print Calibration" off | Check `printer.cfg` → `[virtual_sdcard]` → `forced_leveling`: it must be `false` (the `Plan:` line and `K2_STATUS` warn when it's on). The bootstrap sets it at every start; a manual installation has to do it by hand. Also check the slicer's start G-code: a profile made for another firmware may call `BED_MESH_CALIBRATE` itself. |
| Fluidd shows no temperatures, macros or limits | A setting with an invalid value, e.g. `variable_tune_profile: {'best'}` instead of `'best'`, got onto the printer (manual installation, or edited on the printer). Fix it and run `FIRMWARE_RESTART`. If you used the installer, switching the printer off and on brings back the previous settings. |

## Updating and firmware updates

**Changed a setting:** see [Changing settings later](configuration.md#changing-settings-later).

**Got a new version of this project:** run the
[installer](quick-start.md#1-install) again while nothing is printing. If you use a
stick, leave it plugged in, so it gets the new version too. Your settings stay as they are.

**The same by hand:** download the ZIP again and repeat
[the two commands](quick-start.md#install-by-hand). Or pull the stick,
copy the new `k2-overrides` folder onto it and plug it back in. Your
`00_user_config.cfg` isn't in the download, so it stays as it is. The printer
applies the new files on its own and restarts Klipper only if something changed.

**After a firmware update or factory reset:** before the next print, switch the
printer off and on once.

- **The printer's copy survived** (the update to V1.1.7.0 kept it and the
  printer's config, but replaced Creality's `gcode_macro.cfg`): the printer notices
  at the start and repairs itself (the log shows `gcode_macro.cfg is stock again`).
  Whether future updates behave the same is unknown.
- **Everything was wiped** (factory reset, `K2_STATUS` is an unknown command):
  [install it again](quick-start.md#1-install). With a stick plugged in, your settings
  and calibrations come back from it. Without one they are gone.

Cached meshes that are gone get measured again on the first prints.

The update to V1.1.8.0 deleted `custom/.variables.cfg`, which holds the
`K2_HEAT_SOAK_CALIBRATE` results and the mesh cache records. The bootstrap therefore keeps a
copy of it, on the printer and, if there is a stick, as `.variables.cfg.bak` in its
`k2-overrides` folder, refreshed at every start and plug-in. If the file has
lost that data, the bootstrap puts the copy back and says so in the console. A
`K2_HEAT_SOAK_CALIBRATE` run after the last start or plug-in isn't in the copy yet. A manual
installation has no copy: save `custom/.variables.cfg` before a firmware update
(in Fluidd, enable hidden files to see it).

## Trying a pre-release

Some changes come out as a pre-release first, so they can be tested on more
printers before everyone gets them. You find them on the
[releases page](https://github.com/xeladotbe/k2-override-stick/releases), marked
"Pre-release" and with a version like `v0.9.0-beta.1`. The download links in
these docs always lead to the last final version.

- **Installing:** download `k2-overrides.zip` from the pre-release and install it
  like any [new version](#updating-and-firmware-updates). Or download
  `install.ps1` or `install.sh` from the pre-release and add the version:
  `powershell -ExecutionPolicy Bypass -File install.ps1 -Version v0.9.0-beta.1` or
  `sh install.sh <printer-ip> v0.9.0-beta.1`.
- **Feedback:** "works on my printer" already helps, leave a line in the
  [discussions](https://github.com/xeladotbe/k2-override-stick/discussions). If
  something broke, open an
  [issue](https://github.com/xeladotbe/k2-override-stick/issues) with the output
  of [`K2_REPORT`](commands.md#status), it names the version you run.
- **Going back:** install the last final version the same way. Did you add a
  setting that only the pre-release has? Remove it from your
  `00_user_config.cfg` first, otherwise the printer doesn't apply the file and
  the console names the setting.

## Uninstalling

**Temporarily:** run `SET_OVERRIDE_ACTIVE VALUE=0` in the console. The printer then
behaves like stock until you run `SET_OVERRIDE_ACTIVE VALUE=1` or install a new
version, also after a restart. Pulling the stick changes nothing (it did up to v0.8).

**Completely:** with nothing printing, run

```sh
ssh root@<printer-ip> "sh /mnt/UDISK/.k2-overrides/source/scripts/uninstall.sh"
```

Without a stick this also deletes your settings. To keep them, download
`custom/00_user_config.cfg` first.

It removes the trigger scripts, the includes and files in the printer's config,
the cached mesh profiles (`bed_mesh_*`) and the stored `K2_HEAT_SOAK_CALIBRATE` results, the
`dynamic_bed_mesh` module with its calibration, gives
the stock macros their names back and restarts Klipper. A stick keeps its files, but
plugging it in does nothing anymore. A factory reset removes everything as well.

One change stays: if the bootstrap turned `forced_leveling` off in
`printer.cfg` (`[virtual_sdcard]`), set it back to `true` yourself if you want
Creality's full mesh before every print again.

## Known limitations

- Developed and tested on the K2 Plus with firmware V1.1.6.4, V1.1.7.0 and
  V1.1.8.0. Users report it working on the K2 Pro with V1.1.6.4 and V1.1.8.3.
  The K2 uses the same Klipper firmware family and might work, but is untested;
  feedback is welcome. If the stock macros differ, the bootstrap
  stops with a warning in the log and the printer stays stock.
- Creality's calibration always overwrites the `default` mesh profile as well;
  that is firmware behavior.
- The chamber temperature is part of the mesh profile name but is currently always
  `0` unless your start G-code sets a chamber target.
