# Configuration

The easiest way is the console: [`K2_SET` and `K2_SAVE`](#from-the-console). They
change the settings file for you, `00_user_config.cfg`. Where it is:

- **With a USB stick:** `k2-overrides/00_user_config.cfg` on the stick.
- **Without one:** `custom/00_user_config.cfg` on the printer, in Fluidd or Mainsail.
  It uses the [advanced notation](#advanced-notation).

List only what you want to change, everything else keeps the value from `00_defaults.cfg`.
The bootstrap creates the file if it is missing, and a new version never
overwrites it.

**Which part do I need?** The first three are usually enough.

| I want to | Read |
|---|---|
| change a setting for everything, a material or a plate | [Simple notation](#simple-notation) |
| know which settings there are | [Settings](#settings) |
| get a change onto the printer | [Changing settings later](#changing-settings-later) |
| give one brand of filament its own values | [Per-filament settings](#per-filament-settings) |
| change something for a single print | [Per-print overrides](#per-print-overrides) |
| edit the file without a stick, or set the bed screws | [Advanced notation](#advanced-notation) |
| change one of Creality's Klipper options | [Other Klipper settings](#other-klipper-settings) |

## Simple notation

Plain `name: value` lines under a heading that says what they apply to.

> **Only for the file on the stick.** If you edit the one on the printer (Fluidd,
> Mainsail), use the [advanced notation](#advanced-notation): Klipper doesn't know
> these headings and would not start.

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

[k2_settings PETG with profile eSUN PETG]
z_offset: 0.03
```

| Heading | Applies to |
|---|---|
| `[k2_settings default]` | every print |
| `[k2_settings default on <plate>]` | every print on this plate |
| `[k2_settings <material>]` | every print with this material |
| `[k2_settings <material> on <plate>]` | this material on this plate |
| `[k2_settings <material> with profile <profile>]` | this filament profile, see [per filament](#per-filament-settings) |
| `[k2_settings <material> with profile <profile> on <plate>]` | this filament profile on this plate |

- **The more specific heading wins:** material with profile on plate, then
  material with profile, then material on plate, then material, then `default`
  on plate, then `default`. A filament profile beats the plate.
- **Variants use their base material:** what a filament type like PLA-CF,
  PLA-Silk or PETG-CF doesn't set itself comes from the part before the hyphen
  (PLA, PETG), and only then from `default`. Give it its own heading, e.g.
  `[k2_settings PLA-CF]`, to change that. The console shows such values as
  `(from PLA)`.
- **What you don't set** keeps the value from `00_defaults.cfg`. A setting under
  `[k2_settings default]` replaces the shipped one for every material: with
  `soak_minutes: 8` there, ABS gets 8 too, unless you give ABS its own heading.
- **Material** is your slicer's filament type, upper or lower case. **Plate
  names** are written exactly as the slicer shows them, case included.
- **Values** are plain numbers with a dot. `macro_cache` is `off` or `on`,
  `tune_profile` is `off`, `good` or `best`, `dynamic_bed_mesh_warm_start` is `adaptive`
  or `full`, all three only under `[k2_settings default]`.
- **Bed screw settings** (`screw_*`) have no heading. Add them to the same file in
  the advanced notation, see
  [Leveling the bed screws](tuning.md#leveling-the-bed-screws).

A file with a mistake is not applied: the previous settings stay (without any,
the defaults apply), and the console and `K2_STATUS` say where it is. The
printer's `custom/00_user_config.cfg` holds a translation into the
[advanced notation](#advanced-notation);
`K2_STATUS MATERIAL=… FILAMENT_PROFILE="…" BED_TYPE="…"` shows what applies to a print.

## Settings

The defaults below are those of the latest release. The ones that apply to your
printer are in `custom/00_defaults.cfg` (Fluidd, Mainsail). A material's default also covers
its variants, e.g. ABS-GF.

| Setting | Default | Meaning |
|---|---|---|
| `z_offset` | `0` | Z-offset in mm, applied at the end of the start sequence. Larger = nozzle farther from the bed. |
| `min_z_offset` | `-0.05` | Lowest Z-offset ever applied. |
| `soak_minutes` | `15` (PETG `25`, ABS and ASA `35`) | [Heat soak](how-it-works.md#heat-soak) once the bed is at temperature, `0` = none. Always the maximum: a [`K2_HEAT_SOAK_CALIBRATE`](tuning.md#tuning-the-settings-for-your-printer) result shortens it where your bed settles sooner. |
| `soak_stable_mm_per_min` | `0` | [Dynamic soak](how-it-works.md#dynamic-soak): start once the bed rises no faster than this, `0` = off. Needs `soak_minutes` above 7. |
| `small_print_coverage_pct` | `0` (PLA `15`) | A print covering less than this % of the bed is [small](how-it-works.md#small-prints) and skips the soak, `0` = never. |
| `small_print_max_size` | `150` | A small print must also be at most this many mm wide and deep, all objects and the prime tower together, `0` = no limit. |
| `small_print_adaptive_mesh` | `1` | Small prints: `1` = mesh only around the print, `0` = use the cached full mesh. With `dynamic_bed_mesh` also for larger prints: `0` = always a full fresh mesh. |
| `dynamic_bed_mesh` | `0` | `1` = no heat soak where the experimental `dynamic_bed_mesh` module (installed at the next start once this is `1` in your settings) can follow the bed: each print gets a fresh mesh that the module moves along with the warming bed. Needs a [`K2_DYNAMIC_BED_MESH_CALIBRATE`](dynamic-bed-mesh.md#3-calibrate) at this bed temperature or higher; otherwise soak and cache as usual. |
| `dynamic_bed_mesh_soak_minutes` | `0` | Only with `dynamic_bed_mesh`: soak this many minutes before the fresh mesh. The bed moves most at the beginning, so the module has less left to predict. `0` = start at once. Never longer than `soak_minutes`, which stays the soak for prints the module can't follow. |
| `dynamic_bed_mesh_warm_start` | `adaptive` | Only with `dynamic_bed_mesh`: the mesh if the bed was warm for long or is cooling, for example right after another print. `adaptive` = only around the print, as after a cold start, `full` = the whole bed. One value for all prints. |
| `dynamic_bed_mesh_max_correction` | `0.5` | Only with `dynamic_bed_mesh`: the module moves no point of the mesh further than this many mm (`0.05` to `1`). |
| `mesh_check_tolerance` | `0.025` | How many mm a [cached mesh](how-it-works.md#bed-mesh-cache) may be off before it is measured again, `0` = no check. |
| `mesh_max_uses` | `20` | Measure a cached mesh again after this many prints, `0` = never. |
| `mesh_stable_tolerance` | `0.03` | How many mm the bed may [move while a mesh is measured](how-it-works.md#a-bed-that-is-still-moving) for it to be cached, `0` = no check. |
| `mesh_drift_correction` | `0.5` | Part of that movement added to the print's Z-offset, `0` = off. |
| `tune_profile` | `'good'` | `off`, `good` or `best`: [use the `K2_HEAT_SOAK_CALIBRATE` results](tuning.md#using-the-results). One value for all prints. |
| `macro_cache` | `off` | `on` = Klipper starts faster (experimental): the bootstrap installs a small Klipper module that keeps the compiled macros of this project on the printer instead of compiling them at every start. The first start after an update is as slow as before. One value for all prints. Needs a new start after saving ([manual installation](manual-installation.md#macro-cache-by-hand)). |

The `screw_*` settings of `K2_SCREWS_TILT` are listed under
[Leveling the bed screws](tuning.md#leveling-the-bed-screws).

## Changing settings later

### From the console

`K2_SET` changes any setting without editing a file, `K2_SAVE` keeps it:

```
K2_SET Z_OFFSET=0.0175 MATERIAL=PETG PLATE="High Temp Plate"
K2_SET SOAK_MINUTES=20 SMALL_PRINT_COVERAGE_PCT=10 MATERIAL=PETG
K2_SAVE
```

- **What it applies to:** `MATERIAL`, `PLATE` and `PROFILE` (filament profile) are
  optional and work like the [headings](#simple-notation). `PROFILE` needs `MATERIAL`.
  Without any of them it's the value under `[k2_settings default]`.
- **From when:** from the next print on. Only a Z-offset is used at once if it is meant for
  the running print (material, plate, profile). It isn't while the print is paused, if the
  Z-offset comes from the slicer, or if it changes by more than 0.1 mm, which is probably a
  typo. The console tells you.
- **How long:** without `K2_SAVE` the change is gone after the next restart. `K2_STATUS`
  lists what isn't saved yet.
- **Where it is saved:** in the settings file on the printer, and in the one on the stick
  if one is plugged in. Your comments stay, and the previous version is kept next to it as
  `00_user_config.bak`. If you pulled the stick, it gets the change when you plug it in again,
  unless you changed the same setting on it meanwhile.
- **A restart is still needed** for `macro_cache`, and for `dynamic_bed_mesh` if its module
  isn't installed yet: save, then switch the printer off and on.

**Keep a Z-offset you set on the display:** adjust it during the print and run `K2_SAVE`,
during the print or after it (before the next one ends). It is saved only for this material
on this plate, or for the filament profile on this plate if the profile has its own Z-offset.
If you use both the display and `K2_SET`, the last one counts. A Z-offset that comes from the
slicer (`K2_Z_OFFSET=`, `K2_FILAMENT_Z_OFFSET`) can't be saved this way, change it in the slicer.

### In the file

Applying a changed file restarts Klipper, so do it while nothing is printing.

**Without a stick:** edit `custom/00_user_config.cfg` in Fluidd or Mainsail and run
`FIRMWARE_RESTART`. If Klipper doesn't start because of a typo, switch the printer off
and on: the previous settings come back, and your file is kept as
`custom/00_user_config_rejected.txt`. Klipper modules (`dynamic_bed_mesh`,
`macro_cache`) are only installed or removed when the printer is switched off and on.

**With a stick,** the copy on the stick is the one that counts:

- **Stick out:** pull it, edit `k2-overrides/00_user_config.cfg` on your computer
  and plug it back in.
- **Stick in, over SSH:**

  ```sh
  ssh root@<printer-ip>
  vi /mnt/exUDISK/k2-overrides/00_user_config.cfg
  sh /mnt/exUDISK/k2-overrides/scripts/bootstrap.sh
  ```

- **Stick in, edited on your computer:**

  ```sh
  scp -O k2-overrides/00_user_config.cfg root@<printer-ip>:/mnt/exUDISK/k2-overrides/
  ssh root@<printer-ip> "sh /mnt/exUDISK/k2-overrides/scripts/bootstrap.sh"
  ```

With a stick, don't edit `custom/00_user_config.cfg` on the printer: the next start
or plug-in overwrites it with the stick's. If there is no settings file on the stick, it
gets a copy of the printer's. Keep backups under a name that doesn't end in `.cfg`, e.g.
`00_user_config_old.txt`: a second `00_user_config*.cfg` would win over the real
one, so the bootstrap ignores it.

## Per-print overrides

A `K2_` parameter on the `START_PRINT` line changes a setting for one print, e.g.
10 minutes of soak and a Z-offset of 0.02. Add it to the end of the `START_PRINT`
line you already have in the slicer's machine start G-code:

```
K2_SOAK_MINUTES=10 K2_Z_OFFSET=0.02
```

It has to be on that same line, not on one of its own. It stays there for every print
until you remove it again.

The name is `K2_` + the setting in upper case, optionally followed by a material,
a [filament profile](#per-filament-settings) and a plate (upper case, spaces and
`-` become `_`):

| Parameter | Applies to |
|---|---|
| `K2_Z_OFFSET=0.02` | this print |
| `K2_Z_OFFSET_PETG=0.02` | this print, if the material is PETG |
| `K2_Z_OFFSET_PETG_HIGH_TEMP_PLATE=0.02` | this print, if PETG on the High Temp Plate |
| `K2_Z_OFFSET_PETG_ESUN_PETG=0.02` | this print, if PETG with the profile eSUN PETG |
| `K2_Z_OFFSET_PETG_ESUN_PETG_HIGH_TEMP_PLATE=0.02` | this print, if PETG with the profile eSUN PETG on the High Temp Plate |

The most specific one wins (the profile beats the plate), and all of them win over
`00_user_config.cfg`. The material has to match exactly: `K2_Z_OFFSET_PETG` doesn't
apply to PETG-CF, `K2_Z_OFFSET_PETG_CF` does.
Values are plain numbers; wrong names or values are reported in the console and
ignored.

`K2_TUNE_PROFILE=off|good|best` picks the `tune_profile` for this print (no
material or plate variants). Handy as two printer profiles in the slicer, a quick
one with `off` and one with `best` for prints where the first layer matters. A
`K2_SOAK_MINUTES=` on the same line sets the soak as given, even above the tuned
one.

## Per-filament settings

`MATERIAL=` is only the filament type, so all your PETGs share one Z-offset. If a
brand or variant needs its own (calibrate its flow ratio first), give it
settings under the name of its filament profile in the slicer:

1. Add `FILAMENT_PROFILE=` to the `START_PRINT` line of the
   [slicer setup](quick-start.md#2-set-up-the-slicer), after `BED_TYPE="..."`.
   Creality Print fills in the filament profile's name:

   ```
   FILAMENT_PROFILE="{filament_settings_id[initial_tool]}"
   ```

2. Start a print with that filament. The console's `Plan:` line shows the
   profile, e.g. `Plan: PETG with profile eSUN PETG on High Temp Plate, ...`.
3. Put its settings under that name:

   ```
   [k2_settings PETG with profile eSUN PETG]
   z_offset: 0.03

   [k2_settings PETG with profile eSUN PETG on High Temp Plate]
   z_offset: 0.01
   ```

- The name counts without `@` and what follows it (printer and nozzle), so one
  heading covers every nozzle. Upper or lower case doesn't matter, and a name
  pasted with its `@` part works too.
- Names hold letters, digits, spaces and `_ . + -` only. A profile with other
  characters is reported in the console and gets its material's settings:
  rename it in the slicer.
- Rename a profile in the slicer and its heading needs the new name too.
- The plate starts after the last ` on ` of a heading. A profile named e.g.
  `Glow on Dark` therefore needs a plate (`... with profile Glow on Dark on High
  Temp Plate`) or the [advanced notation](#advanced-notation).
- Every setting except `tune_profile`, `macro_cache` and
  `dynamic_bed_mesh_warm_start` works per profile.
- A filament without settings of its own uses its material's, and so does a
  print without `FILAMENT_PROFILE=`.

### Z-offset in the filament profile

Put this into the **filament profile's start G-code**:

```
K2_FILAMENT_Z_OFFSET Z=0.045
```

- It runs right before the first layer and replaces the Z-offset for this print.
  The [drift correction](how-it-works.md#a-bed-that-is-still-moving) is added on
  top (a plain `SET_GCODE_OFFSET Z=` would drop it).
- Small negative values are fine; below `min_z_offset` the value is raised to it.
- Only the first call of a print counts. The slicer repeats the filament start
  G-code at every filament change, and a new offset there would shift all
  following layers. A multi-color print uses the offset of the filament it starts
  with.
- The value lives in the slicer profile, so keep your profiles in sync on every
  computer you print from.

## Advanced notation

Klipper's own `variable_` maps. It works with and without the stick, and it is
the only way to set the `screw_*` settings.
`00_user_config.advanced.example` explains every setting in it. Both notations
may be used in one file, but not for the same setting of the same material,
filament profile and plate.

Start the file with the section header and end it with an empty `gcode:`:

```
[gcode_macro USER_CONFIG]
variable_z_offset: {
    'default': 0.05,
    'PETG': 0.03,
    }

gcode:
```

A setting is

- **one number for everything:**

  ```
  variable_soak_minutes: 5
  ```

- **per material** (upper case), with `'default'` for all others:

  ```
  variable_soak_minutes: {
      'default': 5,
      'ABS': 10,
      'ASA': 10,
      }
  ```

- **per material and build plate:**

  ```
  variable_z_offset: {
      'default': 0.05,
      'PETG': {'Textured PEI Plate': 0.02, 'default': 0.03},
      }
  ```

- **per [filament profile](#per-filament-settings)**, inside its material and
  always in braces of its own, even for one value:

  ```
  variable_z_offset: {
      'default': 0.05,
      'PLA': {'Hyper PLA': {'Textured PEI Plate': 0.01, 'default': 0.03}, 'default': 0.05},
      }
  ```

Rules:

- A setting you list replaces its default **completely**: with
  `variable_soak_minutes: {'PETG': 8}` every other material gets no soak, since
  the `'default': 15` is gone too. Copy it from `00_defaults.cfg` and change what
  you need.
- What a material like `'PLA-CF'` doesn't list comes from `'PLA'` (the part before
  the hyphen), then from `'default'`.
- A plate that isn't listed uses the material's `'default'`, otherwise the outer
  `'default'`. If the outer `'default'` is itself per plate, give it its own
  `'default'`, or unlisted plates get `0`. A filament profile's unlisted plate
  uses the profile's `'default'`, otherwise the material's value for that plate.
- Numbers use a dot, text goes in quotes (`'best'`, not `{'best'}`).
  `tune_profile`, `macro_cache`, `dynamic_bed_mesh_warm_start` and the `screw_*`
  settings are not per material.
- The bootstrap doesn't apply a file with a syntax or type mistake. A
  [manual installation](manual-installation.md) has no such check.

## Other Klipper settings

`00_user_config.cfg` is included after Creality's `printer.cfg`, so a Klipper
section in it overrides single options of the stock one. For example, a tighter
`Z_TILT_ADJUST` (it runs after every Klipper restart and in G29; stock accepts up
to 0.1 mm difference between left and right):

```
[z_tilt]
retry_tolerance: 0.05
```

In the simple notation it can go anywhere between the headings; in the advanced
notation, after the
`gcode:` line. Not below about 0.04: the probe scatters by about ±0.02 mm, and
after 10 failed retries `Z_TILT_ADJUST` stops with an error, and G29 or the print
start with it.
