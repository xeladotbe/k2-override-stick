# K2 Plus Override Stick

Klipper macro tweaks for the **Creality K2 Plus** that live on a USB stick, so
they can be set up again after a firmware update or factory reset.

- **Z-offset per material and build plate**: e.g. PETG on the textured plate
  gets a different offset than PLA on the smooth one.
- **Heat soak before the print**: the bed heats up, then waits a configurable
  time so it is thermally settled. The print is paused meanwhile, so
  **cancelling works at any time**.
- **Bed mesh cache**: the mesh is measured once per bed temperature and plate and
  reused afterwards, instead of probing before every print.
- **Small prints**: skip the soak and optionally probe only the area around the
  print.
- **Tuned for your bed**: `K2_TUNE` measures how your bed behaves when it heats
  up and sets the soak and the mesh checks from that, automatically.
- **Firmware updates**: everything lives on the stick, the printer only keeps
  two small trigger scripts. The update from V1.1.6.4 to V1.1.7.0 kept those
  scripts, so re-plugging the stick was enough to redo the changes the update
  had reverted. Whether future updates behave the same is unknown; if the
  scripts are gone, one SSH command sets everything up again.

Everything is configured in one file on the stick. Pull the stick and the
printer behaves exactly like stock again.

> **Status: beta.** Developed and tested on a K2 Plus with firmware
> **V1.1.6.4** and **V1.1.7.0**. A user reported it working on a **K2 Pro**
> (V1.1.6.4). Other firmware versions or the K2 may work but are untested.

> **Use at your own risk.** This project changes the printer's Klipper
> configuration and renames Creality's stock macros. It comes without any
> warranty (see [LICENSE](LICENSE)); you are responsible for your printer and
> your prints.

**Quick start:**
1. Copy the `k2-overrides` folder to a USB stick and plug it in (details under
   [Installation](#installation)). It works right away with cautious defaults.
2. For the best results, run `K2_TUNE BED_TEMP=<temp>` once per bed temperature
   you print at (e.g. 50 for PLA, 70 for PETG), each time with a cold printer
   (about an hour). Prints at that temperature then use the measured check
   tolerances on their own (`tune_profile`, default `'good'`; `'best'` for the
   strictest checks). The soak stays your `soak_minutes`; `K2_TUNE` only shortens it.
3. Set your Z-offset per material and plate ([Configuration](#configuration)).

---

## Contents

- [How it works](#how-it-works)
- [How a print runs](#how-a-print-runs)
- [Requirements](#requirements)
- [Installation](#installation)
- [Manual installation (without stick or SSH)](#manual-installation-without-stick-or-ssh)
- [Slicer setup](#slicer-setup)
- [Configuration](#configuration)
- [Per-print overrides](#per-print-overrides)
- [Per-filament Z-offset](#per-filament-z-offset)
- [Console commands](#console-commands)
- [Leveling the bed screws](#leveling-the-bed-screws)
- [What you see during a print](#what-you-see-during-a-print)
- [Updating and firmware updates](#updating-and-firmware-updates)
- [Troubleshooting](#troubleshooting)
- [Uninstalling](#uninstalling)
- [Known limitations](#known-limitations)

---

## How it works

A firmware update on the K2 Plus can reset the printer configuration, and a
factory reset wipes it completely. This project keeps all of its files on a USB
stick instead. From the stick, `bootstrap.sh` sets the printer up:

1. installs two tiny trigger scripts on the printer: one reacts when the stick
   is plugged in or removed, the other runs at every boot,
2. copies the `.cfg` files into the printer's config (`printer_data/config/custom/`)
   and adds one line to `printer.cfg`: `[include custom/k2_overrides.cfg]`,
   which includes the rest,
3. renames the stock macros it extends (e.g. `START_PRINT` becomes
   `START_PRINT_STOCK`; a backup of the original `gcode_macro.cfg` is kept),
4. restarts Klipper if anything changed and switches the overrides on.

It runs automatically whenever the stick is plugged in or the printer boots;
only the very first time (and after a factory reset) you start it by hand.
When the stick is removed, the overrides are switched off. The files stay on the
printer but pass everything straight through to the stock macros.

## How a print runs

```mermaid
flowchart TD
    start(["START_PRINT from the slicer"]) --> plan["<b>Plan</b><br/>material, plate, bed temperature;<br/>settings from the config, K2_TUNE and K2_* params"]
    plan --> soakq{"Heat soak?"}

    soakq -->|"no: the app just measured,<br/>small print, or soak_minutes 0"| stock
    soakq -->|yes| heat["Bed heats up<br/>(the print shows as paused)"]
    heat --> soak["Heat soak: soak_minutes,<br/>or until the bed has settled"]
    soak -->|"time up, bed settled,<br/>or Resume pressed"| stock

    stock["Stock start: home, clean the nozzle"] --> meshq{"Bed mesh?"}

    meshq -->|"the app just measured"| appmesh["Use the app's mesh"]
    meshq -->|"small print"| adaptive["Measure only around the print"]
    meshq -->|"cached for this<br/>temperature and plate"| check["Probe up to 9 of its points"]
    meshq -->|"none yet, used in 20 prints,<br/>or last measured on a moving bed"| full

    check -->|matches| load["Load the cached mesh"]
    check -->|"bed changed"| full["Measure the full mesh,<br/>then probe the middle again"]

    full --> moving{"Bed moved<br/>while measuring?"}
    moving -->|no| cache["Cache the mesh"]
    moving -->|yes| once["Use it for this print only"]
    cache --> drift["Part of the drift<br/>onto this print's Z-offset"]
    once --> drift

    appmesh --> z
    adaptive --> z
    load --> z
    drift --> z

    z["Z-offset for material and plate<br/>(the filament profile may set its own)"] --> print(["Stock START_PRINT, the print runs"])
```

Every message along the way starts with `[K2_OVERRIDES]`, see
[What you see during a print](#what-you-see-during-a-print).

## Requirements

- Creality K2 Plus (tested with firmware V1.1.6.4 and V1.1.7.0); K2 Pro
  reported working (V1.1.6.4)
- Root access to the printer via SSH (enable it in the printer's settings menu;
  Creality's default root password is `creality_2024`)
- A USB stick formatted as FAT32 or exFAT (it can hold your print files too)
- A computer with `ssh` (built into Windows 10/11, macOS and Linux)
- A slicer that lets you edit the machine start G-code (Creality Print, OrcaSlicer)

## Installation

### 1. Prepare the USB stick

1. Download
   [`k2-overrides.zip`](https://github.com/xeladotbe/k2-override-stick/releases/latest/download/k2-overrides.zip)
   from the latest [release](https://github.com/xeladotbe/k2-override-stick/releases)
   and unpack it on your computer.
2. Copy the unpacked `k2-overrides` folder to the **root** of the stick. Its
   name must stay `k2-overrides`: that is how the printer recognizes the stick.
3. Optionally create your own settings (see [Configuration](#configuration)).
   You can also do that later; without them the defaults apply.

The stick then looks like this (`00_user_config.cfg` appears after the first
bootstrap if you didn't create it yourself):

```
<stick>/
└── k2-overrides/
    ├── scripts/
    │   ├── bootstrap.sh
    │   ├── teardown.sh
    │   ├── uninstall.sh
    │   ├── common.sh
    │   ├── user_config.py      ← checks and translates your settings file
    │   └── printer/            ← trigger scripts, installed on the printer by bootstrap.sh
    ├── 00_defaults.cfg         ← all settings with their defaults, don't edit
    ├── 00_state.cfg
    ├── 00_user_config.cfg      ← your settings
    ├── 00_user_config.cfg.example  ← template for the above
    ├── 00_user_config.advanced.example  ← every setting explained, advanced notation
    ├── 00_version.cfg          ← the release, shown by K2_STATUS
    ├── 10_print_plan.cfg
    ├── 20_bed_mesh.cfg
    ├── 30_print_flow.cfg
    ├── 40_print_hooks.cfg
    ├── 50_tune.cfg
    ├── 60_screws.cfg
    └── k2_overrides.cfg        ← includes all of the above, the one line in printer.cfg points here
```

### 2. Plug it in and run the bootstrap once

Plug the stick into the printer, then run (replace `<printer-ip>` with your
printer's IP address):

```sh
ssh root@<printer-ip> "sh /mnt/exUDISK/k2-overrides/scripts/bootstrap.sh; logread | grep k2-overrides"
```

It takes up to a minute and restarts Klipper once. The log should end with
`Overrides active`, and the Fluidd/Mainsail console shows
`[K2_OVERRIDES] Override active: 1`. From now on, plugging in the stick or
booting the printer does this automatically.

While a print runs, the bootstrap changes nothing (its Klipper restart would
end the print). A Klipper that has shut down doesn't count as printing. To run
it anyway, add `-f`: `sh /mnt/exUDISK/k2-overrides/scripts/bootstrap.sh -f`.

### 3. Set up the slicer

See the next section. Without it, everything still works, but without material-
and plate-specific values.

## Manual installation (without stick or SSH)

Everything the bootstrap does can also be done by hand in Fluidd or Mainsail,
without a stick and without SSH. The catch: **nothing repairs itself.** A
firmware update that resets Creality's files leaves the printer unable to
start a print until you redo step 3 (see below). These steps do exactly what the
bootstrap does on the printer, but haven't been walked through by hand yet;
feedback is welcome.

1. **Download**
   [`k2-overrides.zip`](https://github.com/xeladotbe/k2-override-stick/releases/latest/download/k2-overrides.zip)
   from the latest release and unpack it on your computer.
2. **Upload the files.** In Fluidd/Mainsail open the configuration files, create
   a folder `custom` and upload into it every `.cfg` file from the
   `k2-overrides` folder. The `scripts` folder isn't needed. To change
   settings, also upload `00_user_config.advanced.example` and rename it to
   `00_user_config.cfg`; it explains every setting. Without it, the defaults
   apply. The `[k2_settings ...]` headings don't work here: Klipper doesn't know
   them and would not start.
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
   If your firmware has no such line, leave it out. (The stick installation does
   this step itself.)
7. **Restart.** Save and run `FIRMWARE_RESTART` in the console. The next print
   starts with a `[K2_OVERRIDES] Plan:` line in the console.

Then set up the slicer as below.

**Changing settings:** edit `custom/00_user_config.cfg` in Fluidd/Mainsail and
run `FIRMWARE_RESTART`.

**New version:** upload the new `.cfg` files over the old ones (not your
`00_user_config.cfg`) and run `FIRMWARE_RESTART`. Check the release notes for renamed macros.

**After every firmware update:** before the next print, open `gcode_macro.cfg`
and check that the six `_STOCK` names from step 3 are still there,
`printer.cfg` for the include from step 4 and `forced_leveling` from step 6. If the update restored Creality's
files, redo those steps. Otherwise the print stops with
`Unknown command "START_PRINT_STOCK"`.

**Uninstalling:** run `K2_CLEAR_MESH_CACHE` in the console, remove the
include from `printer.cfg`, rename the six sections back (or restore your
backup of `gcode_macro.cfg`), delete the `custom` folder's files from this
project (and `custom/.variables.cfg`), then `FIRMWARE_RESTART`.

Don't mix both ways: once a stick with `k2-overrides` is plugged in, the
bootstrap takes over and overwrites the files in `custom/` with the stick's.

## Slicer setup

The printer only learns the material and the build plate from the slicer. In
**Printer settings → Machine G-code → Machine start G-code**, extend the
`START_PRINT` line with `MATERIAL=` and `BED_TYPE=`:

```
START_PRINT EXTRUDER_TEMP=[nozzle_temperature_initial_layer] BED_TEMP=[bed_temperature_initial_layer_single] MATERIAL={filament_type[initial_tool]} BED_TYPE="{curr_bed_type}"
```

Keep the quotes around `BED_TYPE`, plate names contain spaces. A printer without
the stick simply ignores the extra parameters.

**"Print Calibration" in the print dialog:** when it is enabled, the printer runs
Creality's own fresh bed calibration before the print, and this project stays
out of the way (no soak, no mesh cache; the Z-offset is still applied). Leave it
off to use the mesh cache.

## Configuration

Your settings go into `k2-overrides/00_user_config.cfg` on the stick. List only
what you want to change, everything else keeps its default from
`00_defaults.cfg`. The bootstrap creates the file from
`00_user_config.cfg.example` if it is missing.

There are two ways to write it:

- [**Headings**](#headings-stick-installation) like `[k2_settings PETG]`: plain
  `name: value` lines. Stick installation only.
- [**Advanced notation**](#advanced-notation): Klipper's own `variable_` maps.
  Works with and without the stick, and is the only way for the `screw_*`
  settings. `00_user_config.advanced.example` explains every setting in it.

An existing `00_user_config.cfg` keeps working as it is. Both notations may be
used in one file, but not for the same setting of the same material and plate.

The bootstrap checks the file and doesn't apply one with a mistake: the previous
settings stay (without any, the defaults apply), and the console and `K2_STATUS`
say where it is. A manual installation has no such check.

Keep backups of the file under a name that doesn't end in `.cfg`, e.g.
`00_user_config_old.txt`. A second `.cfg` whose name starts with
`00_user_config` is read after the real one and its values would win, so the
bootstrap ignores it and says so in the log. `00_user_config.cfg` isn't part of
the download, so a new version never overwrites it.

### Headings (stick installation)

```
[k2_settings default]
tune_profile: good
soak_minutes: 10

[k2_settings default on High Temp Plate]
z_offset: 0.045

[k2_settings PETG]
soak_minutes: 15

[k2_settings PETG on Textured PEI Plate]
z_offset: 0.02
```

| Heading | Applies to |
|---|---|
| `[k2_settings default]` | every print |
| `[k2_settings default on <plate>]` | every print on this plate |
| `[k2_settings <material>]` | every print with this material |
| `[k2_settings <material> on <plate>]` | this material on this plate |

The more specific heading wins: material on plate, then material, then
`default` on plate, then `default`. What you don't set keeps the value from
`00_defaults.cfg`. A setting under `[k2_settings default]` (without a plate)
replaces the shipped one for every material: with `soak_minutes: 8` there, ABS
gets 8 as well, unless you give ABS its own heading.

The material is your slicer's filament type (upper or lower case). Write plate
names exactly as the slicer calls them, upper and lower case included. Values
are plain numbers with a dot; `tune_profile` is `off`, `good` or `best` and only
possible under `[k2_settings default]`. The names are those of the
[table](#settings).

The bootstrap translates the headings into the advanced notation.
`custom/00_user_config.cfg` on the printer holds the translation, `K2_STATUS`
with `MATERIAL=` and `BED_TYPE=` shows what applies to a print.

### Advanced notation

To write it yourself, start it with the section header and end it with an empty
`gcode:`:

```
[gcode_macro USER_CONFIG]
variable_z_offset: {
    'default': 0.05,
    'PETG': 0.03,
    }

gcode:
```

Numbers use a dot, text goes in quotes (`'best'`, not `{'best'}`).

A setting you list here replaces its default **completely**: with
`variable_soak_minutes: {'PETG': 8}` every other material gets no soak, since
the `'default': 5` is gone as well. Copy the whole setting from
`00_defaults.cfg` and change what you need.

Unless the [table](#settings) says otherwise, each setting can be

- **one number for everything:**

  ```
  variable_soak_minutes: 5
  ```

- **per material** (the material name in upper case, as your slicer's filament
  type), with `'default'` for all other materials:

  ```
  variable_soak_minutes: {
      'default': 5,
      'ABS': 10,
      'ASA': 10,
      }
  ```

- **per material and build plate** (the plate name exactly as the slicer calls
  it, upper/lower case matters):

  ```
  variable_z_offset: {
      'default': 0.05,
      'PETG': {'Textured PEI Plate': 0.02, 'default': 0.03},
      }
  ```

A plate that isn't listed uses the material's `'default'`, otherwise the outer
`'default'`. If the outer `'default'` is itself per plate, give it its own
`'default'` too, or plates it doesn't list get `0`.

### Settings

| Setting | Default | Meaning |
|---|---|---|
| `z_offset` | `0` | Z-offset in mm, applied at the end of the start sequence. Larger = nozzle farther from the bed. |
| `min_z_offset` | `-0.05` | Lowest Z-offset ever applied: `K2_FILAMENT_Z_OFFSET` clamps to it, and the drift correction of a fresh mesh stops there. |
| `soak_minutes` | `5` (ABS `10`) | Minutes to wait once the bed has reached its temperature. `0` = no soak. Always the maximum: `tune_profile` and `soak_stable_mm_per_min` can only shorten it. |
| `small_print_coverage_pct` | `0` (PLA `15`) | A print is "small" if its objects cover less than this percentage of the bed. `0` = never small. Small prints skip the soak. |
| `small_print_adaptive_mesh` | `1` | For small prints: `1` = probe only around the print (no cache); `0` = use the cached full-bed mesh (the soak is only skipped if that mesh already exists). |
| `mesh_check_tolerance` | `0.025` | Before a cached mesh is used, up to 9 of its points over the print area (3x3) are probed. If they differ by more than this many mm on average, or any single point by more than it, the bed is measured again and the cache replaced (about 4.5 minutes). `0` = load without checking. |
| `mesh_max_uses` | `20` | After a cached mesh was used in this many prints, it is measured again (the check only probes a few points). `0` = never. |
| `mesh_stable_tolerance` | `0.03` | Checks a freshly measured mesh for bed movement: its middle (measured first, right after Z was homed there) must read about 0, and the middle probed again after the mesh (about 4.5 minutes later) must not differ by more than this many mm. Otherwise the bed was still rising or sinking (not soaked through, or the soak was skipped with resume): the print goes ahead with that mesh, but it isn't cached, so the next print measures again. No second mesh. `0` = no check. |
| `mesh_drift_correction` | `0.5` | How much of the movement measured while the mesh was probed (middle before vs. after) goes onto this print's Z-offset. The middle is probed first and printed last, and the bed keeps rising a little until the first layer, so without it the middle ends up slightly too close. `0.5` = half, `0` = off. Only from 0.005 mm of movement (below that it's probe noise and less than one Z step), only for this print, at most `mesh_stable_tolerance`, never below `min_z_offset`. |
| `soak_stable_mm_per_min` | `0` | Dynamic soak: `> 0` probes the middle of the bed every minute of the soak and the four corners every 5 minutes, and starts the print as soon as the middle rises and each corner moves against the middle at most this many mm per minute (after 7 minutes at the earliest, so only with `soak_minutes` above 7; after `soak_minutes` at the latest), so a bed that settles quickly doesn't wait for nothing. Some beds look quiet for the first minutes and deform later (seen on a K2 Plus with a 5 mm aluminium plate at 70 °C); there it would stop too early. `K2_TUNE` checks your bed for that and suggests `0` if it happens, `tune_profile` uses the suggestion. `0` = always the full `soak_minutes`. |
| `tune_profile` | `'good'` | `'off'`, `'good'` or `'best'`: take the `mesh_*` tolerances and `soak_stable_mm_per_min` from the [`K2_TUNE`](#tuning-the-settings-for-your-printer) result for the print's bed temperature. Its soak is only used if it is shorter than `soak_minutes`; a longer one is shown as a suggestion in the `Plan:` line and in `K2_STATUS` (e.g. `soak 5.0 min (config, K2_TUNE good 50C suggests 15)`), raise `soak_minutes` yourself if you want it. One value for all prints (not per material). A `mesh_check_tolerance` or `mesh_stable_tolerance` you set to `0` stays off. No result for that temperature: the values above, and the `Plan:` line and `K2_STATUS` tell you to run `K2_TUNE` for it. `K2_TUNE_PROFILE=` on the `START_PRINT` line picks it per print, and other `K2_*` there still win. |

After editing, copy the file to the stick and apply it (see
[Updating](#updating-and-firmware-updates)).

### Bed mesh cache

For each combination of bed temperature and plate, the first print measures the
bed and saves the mesh as a profile, e.g. `bed_mesh_70c_0c_textured_pei_plate`
(bed 70 °C, chamber 0 °C). Later prints with the same combination load it
instead of probing the whole bed. First they probe up to 9 of its points over the
print area (about 30 seconds). If the bed has moved since, it gets measured again
and the cache is replaced. This happens, for example, right after a long print,
when the whole machine is warm (seen: 0.04–0.05 mm lower than after a short
warm-up). Small prints skip this check. Clear the cache after a nozzle change, a Z calibration or
when a plate looks different: see `K2_CLEAR_MESH_CACHE` under
[Console commands](#console-commands). A manual bed calibration (`G29`, or from
the display) always measures fresh and is not cached, and doesn't replace the
cache for the next print. When the app measures while preparing a print ("Print
Calibration"), that print uses the app's fresh mesh instead, without a soak.

### Tuning the settings for your printer

The defaults are cautious starting values. Beds differ (plate, mounting, a
warped "taco" bed), so the right soak time and check tolerances do too.
`K2_TUNE BED_TEMP=<temp>` measures them on your printer. Use the bed
temperature you actually print at; below Creality's `default_bed_temp` (50 °C
on the K2 Plus) it is refused, because a print that cool still soaks and meshes
at that temperature, so the result would never be used.

1. Start it with a **cold** printer (bed at room temperature), plate on, nozzle
   clean. Nothing may be printing. It moves on its own for about an hour:
   keep the door closed and your hands out. A warm bed (>35°C) is refused with an
   error asking you to let it cool down first; `FORCE=1` skips that check, but
   the settling curve is then incomplete and the suggestions less reliable.
2. It homes, probes the bed middle 10 times (probe noise), heats the bed and
   then probes the middle every minute (the corners every 5 minutes) until the
   bed stops moving (at most `MAX_MINUTES=`, default 45).
3. Then it measures a full mesh, repeats the cached-mesh check against it
   three times and homes Z five times to see how exactly the middle reads 0.
4. At the end the bed turns off and the suggested values are printed and kept:
   `K2_STATUS` shows them again later, per bed temperature. There are two
   sets: **good** (shorter soak, the cache is used more often) and **best**
   (the bed has fully settled, strictest checks, more re-measuring).

You don't have to copy anything: set `tune_profile` to `good` or `best`
(see [Configuration](#configuration)) and every print at a tuned bed temperature
uses those values; the `Plan:` line says so. The soak is the exception: `soak_minutes`
stays the maximum, so a long suggested soak never surprises you. If you want
it, raise `soak_minutes` (per material or plate). Run `K2_TUNE` once for each bed temperature
you print at. Prints at other temperatures keep the normal settings, and
`K2_STATUS` lists the temperatures still missing a `K2_TUNE` run. You can still copy single values into the config instead. The nozzle stays
off throughout. `K2_TUNE_STOP` cancels it, except during the final mesh.

To re-tune a temperature (e.g. after changing the plate or the bed's
mounting), run `K2_TUNE` again at that temperature, from cold. The new result
replaces the old one for that temperature only; other temperatures keep
theirs. Results are stored per bed temperature, not per plate, and are
separate from the mesh cache: `K2_CLEAR_MESH_CACHE` doesn't touch them, and
`K2_TUNE` doesn't add to or clear the cache.

### Changing settings later

The copy on the stick is the one that counts. Change it, then let the bootstrap
apply it. It restarts Klipper, so during a print it does nothing; apply the
change after the print.

- **Stick out:** pull the stick, edit `k2-overrides/00_user_config.cfg` on your
  computer and plug it back in. Plugging in runs the bootstrap automatically.
- **Stick in, over SSH:** edit the file on the stick and run the bootstrap:

  ```sh
  ssh root@<printer-ip>
  vi /mnt/exUDISK/k2-overrides/00_user_config.cfg
  sh /mnt/exUDISK/k2-overrides/scripts/bootstrap.sh
  ```

- **Stick in, edited on your computer:** copy the file over and run the bootstrap:

  ```sh
  scp -O k2-overrides/00_user_config.cfg root@<printer-ip>:/mnt/exUDISK/k2-overrides/
  ssh root@<printer-ip> "sh /mnt/exUDISK/k2-overrides/scripts/bootstrap.sh"
  ```

With a stick installation, don't edit `custom/00_user_config.cfg` in Fluidd or in the printer's config
folder: that is only a copy (with headings, a translated one), and the next
bootstrap overwrites it with the one from the stick. To try a value for a single print, use a
[per-print override](#per-print-overrides) instead.

### Other Klipper settings

`00_user_config.cfg` is included after Creality's `printer.cfg`, so a Klipper
section in it overrides single options of the stock one. For example, a
tighter `Z_TILT_ADJUST` (it runs after every Klipper restart and in G29; stock
accepts up to 0.1 mm difference between left and right):

```
[z_tilt]
retry_tolerance: 0.05
```

In the advanced notation, put it after the `gcode:` line of
`[gcode_macro USER_CONFIG]`; with headings, anywhere between them. Not below about
0.04: the probe scatters by about ±0.02 mm, and after 10 failed retries
`Z_TILT_ADJUST` stops with an error, and G29 or the print start with it.

## Per-print overrides

Any setting can be overridden for a single print by adding a `K2_` parameter
to the `START_PRINT` line in the slicer, e.g. in the filament's or process's
start G-code:

```
START_PRINT ... MATERIAL=PETG BED_TYPE="High Temp Plate" K2_SOAK_MINUTES=10 K2_Z_OFFSET=0.02
```

Names are `K2_` + the setting in upper case, optionally followed by a material
and a plate (upper case, spaces and `-` become `_`):

| Parameter | Applies to |
|---|---|
| `K2_Z_OFFSET=0.02` | this print |
| `K2_Z_OFFSET_PETG=0.02` | this print, if the material is PETG |
| `K2_Z_OFFSET_PETG_HIGH_TEMP_PLATE=0.02` | this print, if PETG on the High Temp Plate |

The most specific one wins; all of them win over `00_user_config.cfg`. Values
must be plain numbers. Wrong names or values are reported in the console and
ignored.

One exception takes a word: `K2_TUNE_PROFILE=off|good|best` picks the
`tune_profile` for this print (one value, no material or plate variants). Handy
as two printer profiles in the slicer, e.g. a quick one with
`K2_TUNE_PROFILE=off` (your normal soak) and one for prints where the first
layer matters with `K2_TUNE_PROFILE=best`. A `K2_SOAK_MINUTES=…` on the same
line sets the soak as given, also above the tuned one.

## Per-filament Z-offset

The slicer only passes the material type (`PETG`), so all PETGs share one
Z-offset in `00_user_config.cfg`. Brands and variants (e.g. Hyper PETG vs. a
standard PETG) can still need different values, mostly because of different
print temperatures and flow. Calibrate the filament's flow ratio first; then
set the filament's own Z-offset in the **filament profile's start G-code** in
the slicer:

```
K2_FILAMENT_Z_OFFSET Z=0.045
```

It runs after the start sequence, right before the first layer, and replaces
the material's Z-offset for this print. The drift correction of a freshly measured mesh
(`mesh_drift_correction`) is added on top (a plain `SET_GCODE_OFFSET Z=` would drop it). Small negative
values are fine (e.g. `Z=-0.005`); if the result would be below `min_z_offset`
(default -0.05), it is set to that instead. Profiles without
the line use the material's value. Find the value with a Z-offset test print
of that filament.

Only the first call of a print counts, and only before the first layer. The
slicer repeats the filament start G-code at every filament change (CFS
multi-color prints); a new Z-offset there would shift all following layers, so
those calls are ignored (with a console note if the value differs). A
multi-filament print uses the Z-offset of the filament it starts with.

The value lives in the slicer profile, so keep your slicer profiles in sync on
every computer you print from (e.g. by exporting and importing them); the same
goes for the printer profile's `START_PRINT` line.

## Console commands

Type these in the Fluidd/Mainsail console:

| Command | What it does |
|---|---|
| `SET_OVERRIDE_ACTIVE VALUE=0` | Switch the overrides off without pulling the stick (`VALUE=1` switches them on again). |
| `APPLY_MATERIAL_Z_OFFSET MATERIAL=PETG BED_TYPE="High Temp Plate"` | Shows and applies the Z-offset for that combination (only outside a print). |
| `K2_STATUS` | Shows the installed version (e.g. `k2-overrides v0.4.0 (9c70d4b)`; `dev` = copied from the repository), whether the overrides are active, the cached meshes with how many prints used them, and the last 10 mesh checks. In Fluidd/Mainsail also as a popup; `K2_STATUS POPUP=0` writes to the console only. |
| `K2_STATUS MATERIAL=PETG BED_TYPE="High Temp Plate" BED_TEMP=70` | The same, plus every setting as it resolves for that combination (outside a print). |
| `K2_CLEAR_MESH_CACHE` | Deletes all cached meshes (never the `default` profile). |
| `K2_CLEAR_MESH_CACHE FILTER=70c` | Deletes only the cached meshes whose name contains `70c`. |
| `K2_TUNE BED_TEMP=70` | Measures how *your* bed behaves at that temperature and suggests settings for it (see [Tuning the settings for your printer](#tuning-the-settings-for-your-printer)). |
| `K2_TUNE_STOP` | Cancels a running `K2_TUNE` (not during its final mesh). |
| `K2_FILAMENT_Z_OFFSET Z=0.045` | Sets this print's Z-offset, keeping a fresh mesh's drift correction (meant for the filament profile's start G-code, see [Per-filament Z-offset](#per-filament-z-offset)). |
| `K2_SCREWS_TILT` | Tells you how far to turn each bed leveling screw (see [Leveling the bed screws](#leveling-the-bed-screws)). |

## Leveling the bed screws

Only for beds whose corners can be adjusted with screws or knobs (e.g. an
aftermarket plate on springs). `K2_SCREWS_TILT` runs `Z_TILT_ADJUST`
first (the left/right tilt is the printer's job, only what remains is the
screws'), then probes the bed middle, each corner and the middle again, and
prints how far to turn each screw: clockwise (CW) or counter-clockwise (CCW)
as seen from below, where the knobs are, in minutes on a clock face (60
minutes = one turn):

```
K2_SCREWS_TILT (after Z_TILT, relative to the corners' mean, tolerance 0.03 mm):
  front left: -0.185, CCW 16 min seen from below (loosen)
  front right: -0.267, CCW 23 min seen from below (loosen)
  back left: +0.159, CW 14 min seen from below (tighten)
  back right: +0.292, CW 25 min seen from below (tighten)
Turn the screws, then measure again
```

Each corner is compared with the mean of all corners, not with the middle: a
heated bed domes (the middle rises above the corners), and no screw can fix
that, since raising every corner lifts the middle along with them. The dome
is shown as a note and left to the mesh.

In Fluidd/Mainsail the result also opens as a popup with a *Measure again*
button. Turn the screws, measure again, until every corner says `ok`.

- It measures the bed as it is. Cold is the best choice: quick and
  repeatable. Warm works too (the dome drops out), but only after a full soak,
  or the bed is still changing shape while it probes. A bed that is still
  cooling down (heater off, above 30 °C) or still heating gets a note saying
  so: don't turn the screws on those results.
- Give the springs some preload first: if the knobs only just touch, tighten
  all four by the same amount (e.g. one turn); that lowers the whole plate
  evenly and leaves room to turn either way.
- Changing a screw's direction first takes up the thread's backlash, so the
  first few minutes after a reversal move the corner less.
- A twisted bed carrier can't be fixed by moving the plate as a whole; the
  screws handle it only because each corner sits on its own spring.

Settings in `00_user_config.cfg`:

| Setting | Default | Meaning |
|---|---|---|
| `screw_positions` | `{}` | Probe point `[X, Y]` next to each screw, e.g. `{'front left': [20, 20], ...}`. `{}` = the four corners of `[bed_mesh]`. |
| `screw_pitch` | `0.7` | Thread pitch of the screws in mm per turn (M4 `0.7`, M3 `0.5`). One number for all screws, or one per corner as `[back left, back right, front left, front right]` seen from the front, e.g. `[0.5, 0.7, 0.5, 0.5]` for M3 everywhere but an M4 back right. With your own `screw_positions` names: `{'name': 0.5, ...}`. |
| `screw_loosen_raises` | `1` | `1` = loosening a screw raises its corner (spring under the plate), `0` = tightening does. |
| `screw_tolerance` | `0.03` | A corner within this many mm of the middle counts as level. |

## What you see during a print

All messages start with `[K2_OVERRIDES]`. A typical start:

```
[K2_OVERRIDES] Plan: PETG on High Temp Plate, bed 70C, mesh load bed_mesh_70c_0c_high_temp_plate, soak 5.0 min, Z-offset 0.007
[K2_OVERRIDES] Heat soak: bed to 70C, then 5.0 min, print paused meanwhile
[K2_OVERRIDES] Bed at 70C, soaking 5.0 min
[K2_OVERRIDES] Heat soak: 4 min left
...
[K2_OVERRIDES] Loading cached mesh: bed_mesh_70c_0c_high_temp_plate
[K2_OVERRIDES] Z-offset for PETG on High Temp Plate: 0.007
```

The `Plan:` line sums up everything decided for this print. During the soak
the printer shows the print as **paused**; that is intended.

- **Cancel** works at any time during the soak and takes effect within about
  a second.
- **Resume** (touchscreen, slicer or Fluidd) during the soak skips the rest of
  it: the printer starts homing and probing right away and continues the print.
  The touchscreen and the slicer show a spinner until the print runs.

## Updating and firmware updates

**Changed a setting:** see [Changing settings later](#changing-settings-later).

**Got a new version of this project:** download the ZIP again as in
[installation step 1](#1-prepare-the-usb-stick), pull the stick, copy the new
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
  in [installation step 2](#2-plug-it-in-and-run-the-bootstrap-once).

Cached meshes that are gone get measured again on the first prints.

## Troubleshooting

**Check the log first:**

```sh
ssh root@<printer-ip> "logread | grep k2-overrides"
```

| Problem | What to do |
|---|---|
| The stick isn't recognized after pulling and re-plugging it (the display shows it empty) | The previous unplug didn't unmount it cleanly. Restart the printer with the stick plugged in. |
| No `[K2_OVERRIDES]` lines at the print start although the stick is plugged in | `K2_STATUS` shows `Override active: 0`? The log shows `Stick removed` when the stick briefly dropped off the USB bus; a stick that is back within 15 s keeps the overrides on. Check that it sits firmly, re-plug it, or `SET_OVERRIDE_ACTIVE VALUE=1`. |
| Nothing happens when plugging in the stick | Is the folder called exactly `k2-overrides` and on the root of the stick? Is the stick mounted (`ssh root@<printer-ip> "mount \| grep exUDISK"`)? Was the bootstrap run once by hand ([installation step 2](#2-plug-it-in-and-run-the-bootstrap-once)), and again after the last firmware update? |
| Klipper shows an error after plugging in | The log shows `Klipper not ready after restart: ...` with the reason; `klippy.log` (Fluidd → logs) has the details. To get back to stock quickly, see [Uninstalling](#uninstalling). |
| `Unknown command ..._STOCK` | A stock macro wasn't renamed, e.g. a firmware update restored Creality's `gcode_macro.cfg`. Stick installation: run `ssh root@<printer-ip> "rm /mnt/UDISK/.k2-overrides/version"` and the bootstrap again. Manual installation: redo [step 3](#manual-installation-without-stick-or-ssh). |
| Z-offset or soak ignore the material/plate | Does the `Plan:` line show your material and plate? If not, check the [slicer setup](#slicer-setup). Plate names must match exactly, including upper/lower case. |
| A setting shows `0` unexpectedly | In the advanced notation, your `00_user_config.cfg` lists the setting without a `'default'` (it replaces the default completely), or an outer `'default'` per plate lacks its own `'default'`. See [Configuration](#configuration). |
| `00_user_config.cfg on the stick was not applied` | The named setting or heading isn't written correctly (see [Configuration](#configuration): spelling, `on` before the plate, a dot in numbers; advanced notation: quotes, commas, braces, indentation). The log says what is wrong. Fix it on the stick and plug it in again. |
| Fluidd shows no temperatures, macros or limits | A setting with an invalid value, e.g. `variable_tune_profile: {'best'}` instead of `'best'`, got onto the printer (manual installation, or an older version of the stick). Fix it and restart Klipper (stick installation: plug the stick in again). |
| `ERROR: ...` lines at the print start | A `K2_` parameter or `MATERIAL`/`BED_TYPE` value was rejected; the line says why. |
| A full mesh before every print, even with "Print Calibration" off | Check `printer.cfg` → `[virtual_sdcard]` → `forced_leveling`: it must be `false` (the `Plan:` line and `K2_STATUS` warn when it's on). The stick installation sets it on every boot; a manual installation has to, see [step 6](#manual-installation-without-stick-or-ssh). Also check the slicer's start G-code: a profile made for another firmware may call `BED_MESH_CALIBRATE` itself. |
| Something behaves oddly after a firmware update | Stick installation: run `sh /mnt/UDISK/.k2-overrides/source/scripts/uninstall.sh`, then the bootstrap again ([installation step 2](#2-plug-it-in-and-run-the-bootstrap-once)); that rebuilds everything from scratch. |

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

---

Background, design decisions and firmware findings: [docs/DESIGN.md](docs/DESIGN.md).

Licensed under the [MIT License](LICENSE). Not affiliated with Creality.
