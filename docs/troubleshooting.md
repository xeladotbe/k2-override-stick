# Troubleshooting

**Check the log first:**

```sh
ssh root@<printer-ip> "logread | grep k2-overrides"
```

**Asking for help:** run [`K2_REPORT`](commands.md#status) with the material, plate and bed
temperature of the print in question, and paste its output in a code block, together with your printer model and
firmware version.

## Stick and installation

| Problem | What to do |
|---|---|
| The stick isn't recognized after pulling and re-plugging it (the display shows it empty) | The previous unplug didn't unmount it cleanly. Restart the printer with the stick plugged in. |
| Nothing happens when plugging in the stick | Is the folder called exactly `k2-overrides` and on the root of the stick? Is the stick mounted (`ssh root@<printer-ip> "mount \| grep exUDISK"`)? Was the bootstrap run once by hand ([quick start, step 2](quick-start.md#2-plug-it-in-and-run-the-bootstrap-once)), and again after the last firmware update? |
| The log says `A print is running` | The bootstrap changes nothing during a print, since its Klipper restart would end it. Plug the stick in again afterwards, or add `-f` to run it anyway (a Klipper that has shut down doesn't count as printing). |
| Klipper shows an error after plugging in | The log shows `Klipper not ready after restart: ...` with the reason; `klippy.log` (Fluidd → logs) has the details. To get back to stock quickly, see [Uninstalling](#uninstalling). |
| `Unknown command ..._STOCK` | A stock macro wasn't renamed, e.g. a firmware update restored Creality's `gcode_macro.cfg`. Stick installation: run `ssh root@<printer-ip> "rm /mnt/UDISK/.k2-overrides/version"` and the bootstrap again. [Manual installation](manual-installation.md): redo step 3. |
| Something behaves oddly after a firmware update | Stick installation: [uninstall completely](#uninstalling), then run the bootstrap again ([quick start, step 2](quick-start.md#2-plug-it-in-and-run-the-bootstrap-once)). That rebuilds everything from scratch, but the cached meshes and `K2_HEAT_SOAK_CALIBRATE` results are gone (the uninstall deletes their backup too). |

## Settings and prints

| Problem | What to do |
|---|---|
| `00_user_config.cfg on the stick was not applied` | The named setting or heading isn't written correctly: spelling, `on` before the plate, a dot in numbers; in the advanced notation quotes, commas, braces, indentation (see [Configuration](configuration.md#configuration)). A `[k2_settings ...]` heading must not sit between `[gcode_macro USER_CONFIG]` and its `gcode:` line (put it after the whole block), and a heading has exactly one `[` and one `]`. The log says what is wrong. Fix it and plug the stick in again. |
| No `[K2_OVERRIDES]` lines at the print start although the stick is plugged in | Does `K2_STATUS` show `Override active: 0`? The log shows `Stick removed` when the stick briefly dropped off the USB bus; a stick that is back within 15 s keeps the overrides on. Check that it sits firmly, re-plug it, or run `SET_OVERRIDE_ACTIVE VALUE=1`. |
| Z-offset or soak ignore the material/plate | Does the `Plan:` line show your material and plate? If not, check the [slicer setup](quick-start.md#3-set-up-the-slicer). Plate names must match exactly, including upper/lower case. |
| A setting shows `0` unexpectedly | In the advanced notation, your file lists the setting without a `'default'` (it replaces the default completely), or an outer `'default'` per plate lacks its own `'default'`. |
| The print stays paused after the soak with an error | The start sequence stopped (e.g. a probing error). **Resume** runs it again; cancel the print if it keeps failing. |
| `ERROR: ...` lines at the print start | A `K2_` parameter or `MATERIAL`/`BED_TYPE` value was rejected; the line says why. |
| A full mesh before every print, even with "Print Calibration" off | Check `printer.cfg` → `[virtual_sdcard]` → `forced_leveling`: it must be `false` (the `Plan:` line and `K2_STATUS` warn when it's on). The stick installation sets it on every boot; a manual installation has to do it by hand. Also check the slicer's start G-code: a profile made for another firmware may call `BED_MESH_CALIBRATE` itself. |
| Fluidd shows no temperatures, macros or limits | A setting with an invalid value, e.g. `variable_tune_profile: {'best'}` instead of `'best'`, got onto the printer (manual installation, or an older version of the stick). Fix it and restart Klipper (stick installation: plug the stick in again). |

## Updating and firmware updates

**Changed a setting:** see [Changing settings later](configuration.md#changing-settings-later).

**Got a new version of this project:** run the
[installer](quick-start.md#the-short-way-the-installer) again, with the stick in
the printer and while nothing is printing. Your `00_user_config.cfg` stays as it is.

**The same by hand:** download the ZIP again
([quick start, step 1](quick-start.md#1-prepare-the-usb-stick)), pull the stick,
copy the new `k2-overrides` folder onto it and plug it back in. Your
`00_user_config.cfg` isn't in the download, so it stays as it is. The printer
applies the new files on its own and restarts Klipper only if something changed.
If a new version renames or removes files, delete the old ones from the stick as
well; the printer-side copies are cleaned up automatically.

With the stick left in the printer, the same works over the network (`scp` needs
`-O` because the printer has no SFTP server):

```sh
scp -O -r k2-overrides root@<printer-ip>:/mnt/exUDISK/
ssh root@<printer-ip> "sh /mnt/exUDISK/k2-overrides/scripts/bootstrap.sh"
```

**After a firmware update or factory reset:** before the next print, make sure the
bootstrap ran once.

- **The trigger scripts survived** (the update to V1.1.7.0 kept them and the
  printer's config, but replaced Creality's `gcode_macro.cfg`): reboot with the
  stick plugged in, or re-plug it. The bootstrap notices and reinstalls the
  overrides (the log shows `gcode_macro.cfg is stock again`). Whether future
  updates behave the same is unknown.
- **Everything was wiped** (factory reset): run the bootstrap once by hand
  ([quick start, step 2](quick-start.md#2-plug-it-in-and-run-the-bootstrap-once)).

Cached meshes that are gone get measured again on the first prints.

The update to V1.1.8.0 deleted `custom/.variables.cfg`, which holds the
`K2_HEAT_SOAK_CALIBRATE` results and the mesh cache records. The bootstrap therefore keeps a
copy of it, on the printer and as `.variables.cfg.bak` in the stick's
`k2-overrides` folder, refreshed at every restart and plug-in. If the file has
lost that data, the bootstrap puts the copy back and says so in the console. A
`K2_HEAT_SOAK_CALIBRATE` run after the last restart or plug-in isn't in the copy yet. A manual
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

**Temporarily:** pull the stick; the printer behaves like stock about 15 s later.
`SET_OVERRIDE_ACTIVE VALUE=0` does the same at once, but with the stick plugged in
only until the next restart or re-plug.

**Completely:** with the stick plugged in and nothing printing, run

```sh
ssh root@<printer-ip> "sh /mnt/exUDISK/k2-overrides/scripts/uninstall.sh"
```

It removes the trigger scripts, the includes and files in the printer's config,
the cached mesh profiles (`bed_mesh_*`) and the stored `K2_HEAT_SOAK_CALIBRATE` results, the
`dynamic_bed_mesh` module with its calibration, gives
the stock macros their names back and restarts Klipper. Afterwards the stick does
nothing anymore, even when plugged in. A factory reset removes everything as well.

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
