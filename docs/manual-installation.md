# Manual installation (without SSH)

If you can use SSH, take the [installer](quick-start.md#1-install), it doesn't need a
stick either. Everything it does can also be done by hand in Fluidd or Mainsail,
without SSH. The catch: **nothing repairs itself.** A
firmware update that resets Creality's files leaves the printer unable to
start a print until you redo step 3 (see below). These steps do exactly what the
bootstrap does on the printer, but haven't been walked through by hand yet;
feedback is welcome.

1. **Download**
   [`k2-overrides.zip`](https://github.com/xeladotbe/k2-override-stick/releases/latest/download/k2-overrides.zip)
   from the latest release and unpack it on your computer.
2. **Upload the files.** In Fluidd/Mainsail open the configuration files, create
   a folder `custom` and upload into it every `.cfg` file from the
   `k2-overrides` folder. The `scripts` and `modules`
   folders aren't needed (for the experimental modules see
   [dynamic bed mesh](#dynamic-bed-mesh-by-hand) and
   [macro cache](#macro-cache-by-hand) below, for `K2_SET` and `K2_SAVE`
   [Changing settings from the console](#changing-settings-from-the-console)). To change
   settings, also upload `00_user_config.advanced.example` and rename it to
   `00_user_config.cfg`; it explains every setting. Without it, the defaults
   apply. The simple notation (`[k2_settings ...]` headings) doesn't work here:
   Klipper doesn't know them and would not start.
3. **Rename six stock macros.** Download `gcode_macro.cfg` once as a backup,
   then open it and change only these six section headers:

   | Before | After |
   |---|---|
   | `[gcode_macro START_PRINT]` | `[gcode_macro START_PRINT_STOCK]` |
   | `[gcode_macro PRINT_PREPARE_CLEAR]` | `[gcode_macro PRINT_PREPARE_CLEAR_STOCK]` |
   | `[gcode_macro BED_MESH_CALIBRATE_START_PRINT]` | `[gcode_macro BED_MESH_CALIBRATE_START_PRINT_STOCK]` |
   | `[gcode_macro END_PRINT]` | `[gcode_macro END_PRINT_STOCK]` |
   | `[gcode_macro RESUME_EXTERNAL_PROCESS]` | `[gcode_macro RESUME_EXTERNAL_PROCESS_STOCK]` |
   | `[gcode_macro PRINT_TEMP_SET]` | `[gcode_macro PRINT_TEMP_SET_STOCK]` |

   Don't rename anything else, in particular not `CANCEL_PRINT` or `RESUME`.
4. **Include the files.** Open `printer.cfg` and add this line right above the
   `#*# <---------------------- SAVE_CONFIG ---------------------->` line (or at
   the end of the file if there is none):

   ```
   [include custom/k2_overrides.cfg]
   ```

   `k2_overrides.cfg` includes all the other files in the right order.
5. **Switch on.** Create the file `custom/.variables.cfg` with this content
   (without it, the printer behaves like stock):

   ```
   [Variables]
   override_active = 1
   ```

   Fluidd/Mainsail may hide files starting with a dot; they show up with
   "show hidden files". Instead of creating the file you can also run
   `SET_OVERRIDE_ACTIVE VALUE=1` in the console after step 7, which writes it.
6. **Turn off forced leveling.** In `printer.cfg`, under `[virtual_sdcard]`,
   set `forced_leveling: false` if it says `true`. With `true` the printer
   measures a full mesh before every print, whatever the slicer says, and the
   soak and mesh cache can't help (a firmware update was seen switching it on).
   If your firmware has no such line, leave it out. (The installer does
   this step itself.)
7. **Restart.** Save and run `FIRMWARE_RESTART` in the console. The next print
   starts with a `[K2_OVERRIDES] Plan:` line in the console.

Then [set up the slicer](quick-start.md#2-set-up-the-slicer).

**Changing settings:** edit `custom/00_user_config.cfg` in Fluidd/Mainsail and
run `FIRMWARE_RESTART`.

**New version:** upload the new `.cfg` files over the old ones (not your
`00_user_config.cfg`) and run `FIRMWARE_RESTART`. Check the release notes for renamed macros.
A [pre-release](troubleshooting.md#trying-a-pre-release) goes on and off the same way.

**After every firmware update:** before the next print, open `gcode_macro.cfg`
and check that the six `_STOCK` names from step 3 are still there,
`printer.cfg` for the include from step 4 and `forced_leveling` from step 6. If the update restored Creality's
files, redo those steps. Otherwise the print stops with
`Unknown command "START_PRINT_STOCK"`. The update to V1.1.8.0 also deleted
`custom/.variables.cfg` (`K2_HEAT_SOAK_CALIBRATE` results, mesh cache records): save it before
an update and put it back afterwards, then `FIRMWARE_RESTART`. The
installer's version does this on its own.

**Uninstalling:** run `K2_CLEAR_MESH_CACHE` in the console, remove the
include from `printer.cfg`, rename the six sections back (or restore your
backup of `gcode_macro.cfg`), delete the `custom` folder's files from this
project (and `custom/.variables.cfg`), then `FIRMWARE_RESTART`.

Once you run the installer, it takes over: it replaces the files in `custom/`, but
keeps your `00_user_config.cfg`.

## Dynamic bed mesh by hand

The experimental dynamic bed mesh needs a Klipper module, which can only be copied over
SSH: see [Dynamic bed mesh, manual installation](dynamic-bed-mesh.md#manual-installation).

## Macro cache by hand

The experimental macro cache makes Klipper start faster: it keeps the compiled macros of
this project on the printer. It needs a Klipper module too, so SSH is required:

1. In the unpacked `k2-overrides` folder on your computer, copy both files to the printer:

   ```
   scp -O modules/k2_macro_cache.py modules/k2_macro_cache.cfg root@<printer-ip>:/usr/share/klipper/klippy/extras/
   ```

2. Run `FIRMWARE_RESTART`. `k2_overrides.cfg` finds the module by itself. The setting
   `macro_cache` is only for the installer's version, here the copied files decide.

The first start still compiles everything and saves it, the next one is faster.
`klippy.log` then has a line `k2_macro_cache: ... macros from the cache`.

**New version:** copy both files again, then switch the printer off and on: Klipper keeps
the loaded module across a `FIRMWARE_RESTART`.

**After a firmware update** the module may be gone. Klipper then starts as slowly as
without it, copy the files again.

**Switching it off:** delete `k2_macro_cache.cfg` from that folder on the printer, then
`FIRMWARE_RESTART`. When uninstalling, also delete `k2_macro_cache.py` there and
`/mnt/UDISK/.k2-overrides/macro_cache.bin`.

## Changing settings from the console

[`K2_SET` and `K2_SAVE`](configuration.md#from-the-console) need a Klipper module as well, so SSH is
required:

1. In the unpacked `k2-overrides` folder on your computer, copy these files to the printer.
   The second command gives the last one a new name:

   ```
   scp -O modules/k2_config.py modules/k2_config.cfg root@<printer-ip>:/usr/share/klipper/klippy/extras/
   scp -O scripts/user_config.py root@<printer-ip>:/usr/share/klipper/klippy/extras/k2_user_config.py
   ```

2. Run `FIRMWARE_RESTART`.

`K2_SAVE` then writes to `custom/00_user_config.cfg` and creates it if it isn't there.

**New version:** copy all three files again, then switch the printer off and on. **After a
firmware update** they may be gone, copy them again. **When uninstalling,** delete
`k2_config.cfg`, `k2_config.py` and `k2_user_config.py` from that folder.
