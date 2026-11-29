# Configuration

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

## Headings (stick installation)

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

## Advanced notation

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

## Settings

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
| `tune_profile` | `'good'` | `'off'`, `'good'` or `'best'`: take the `mesh_*` tolerances and `soak_stable_mm_per_min` from the [`K2_TUNE`](tuning.md#tuning-the-settings-for-your-printer) result for the print's bed temperature. Its soak is only used if it is shorter than `soak_minutes`; a longer one is shown as a suggestion in the `Plan:` line and in `K2_STATUS` (e.g. `soak 5.0 min (config, K2_TUNE good 50C suggests 15)`), raise `soak_minutes` yourself if you want it. One value for all prints (not per material). A `mesh_check_tolerance` or `mesh_stable_tolerance` you set to `0` stays off. No result for that temperature: the values above, and the `Plan:` line and `K2_STATUS` tell you to run `K2_TUNE` for it. `K2_TUNE_PROFILE=` on the `START_PRINT` line picks it per print, and other `K2_*` there still win. |

After editing, copy the file to the stick and apply it (see
[Updating](troubleshooting.md#updating-and-firmware-updates)).

## Changing settings later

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

## Other Klipper settings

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
