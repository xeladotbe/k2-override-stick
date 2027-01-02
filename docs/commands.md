# Console commands

Type these in the Fluidd/Mainsail console. For normal printing you need none of them.

| I want to | Commands |
|---|---|
| see what is going on or ask for help | [Status](#status) |
| change something by hand | [Settings and mesh cache](#settings-and-mesh-cache) |
| fit the settings to my bed or level it | [Calibration](#calibration) |
| spread fresh grease | [Maintenance](#maintenance) |

## Status

| Command | What it does |
|---|---|
| `K2_STATUS` | Shows the installed version (`dev` = copied from the repository), whether the overrides are active, the cached meshes with how many prints used them, the last 10 mesh checks, the `K2_HEAT_SOAK_CALIBRATE` results and a settings file that was not applied. In Fluidd/Mainsail also as a popup; `K2_STATUS POPUP=0` writes to the console only. |
| `K2_STATUS MATERIAL=PETG BED_TYPE="High Temp Plate" BED_TEMP=70` | The same, plus every setting as it resolves for that combination (outside a print), with `FILAMENT_PROFILE="…"` for one filament profile. |
| `K2_REPORT MATERIAL=PETG BED_TYPE="High Temp Plate" BED_TEMP=70` | Writes everything a question or bug report needs into the console as one block. |

**For a question or bug report,** run `K2_REPORT` with the values of the print in question
and copy the block into your
[GitHub discussion](https://github.com/xeladotbe/k2-override-stick/discussions), together
with your printer model and firmware version. It holds the installed version, the relevant
`printer.cfg` values, the settings for that combination (left out without `MATERIAL=` etc.),
the `K2_HEAT_SOAK_CALIBRATE` results, the cached meshes and the last 10 mesh checks with
every point and how long the bed soaked, but no file names. With the `dynamic_bed_mesh`
module it also writes `dynamic_bed_mesh_report.json` to attach (see
[Dynamic bed mesh](dynamic-bed-mesh.md)).

## Settings and mesh cache

| Command | What it does |
|---|---|
| `K2_SET Z_OFFSET=0.02 MATERIAL=PETG PLATE="High Temp Plate"` | Changes any [setting](configuration.md#settings) from the next print on, until the next restart. A Z-offset for the running print is used at once. `MATERIAL`, `PLATE` and `PROFILE` are optional (see [Changing settings later](configuration.md#from-the-console)). |
| `K2_SAVE` | Writes the changes by `K2_SET` to the settings file on the printer (and on the stick, if one is plugged in), and the Z-offset you set on the display during this or the last print. |
| `SET_OVERRIDE_ACTIVE VALUE=0` | Switches the overrides off, the printer then behaves like stock. They stay off after a restart too. `VALUE=1` or installing a new version switches them on again. |
| `APPLY_MATERIAL_Z_OFFSET MATERIAL=PETG BED_TYPE="High Temp Plate"` | Shows and applies the Z-offset for that combination (only outside a print). `FILAMENT_PROFILE="…"` adds a [filament profile's own settings](configuration.md#per-filament-settings). |
| `K2_FILAMENT_Z_OFFSET Z=0.045` | Sets this print's Z-offset, keeping a fresh mesh's drift correction (meant for the filament profile's start G-code, see [Z-offset in the filament profile](configuration.md#z-offset-in-the-filament-profile)). |
| `K2_CLEAR_MESH_CACHE` | Deletes all cached meshes (never the `default` profile). |
| `K2_CLEAR_MESH_CACHE FILTER=70c` | Deletes only the cached meshes whose name contains `70c`. |

## Calibration

These heat the bed or probe it: take prints and anything else off the bed first.

| Command | What it does |
|---|---|
| `K2_HEAT_SOAK_CALIBRATE BED_TEMP=70` | Measures how long *your* bed moves at that temperature and suggests the heat soak and the mesh check tolerances for it, about 1 hour (see [Tuning the settings for your printer](tuning.md#tuning-the-settings-for-your-printer)). Called `K2_TUNE` before v0.9.0, the old name still works. |
| `K2_DYNAMIC_BED_MESH_CALIBRATE BED_TEMP=70` | Only with the experimental `dynamic_bed_mesh` module: measures how your bed changes its shape while it warms up, so `dynamic_bed_mesh: 1` can replace the heat soak. About 30 minutes, 45 at most; at 100 °C 45 and 60 (see [Dynamic bed mesh](dynamic-bed-mesh.md)). |
| `K2_CALIBRATE_STOP` | Cancels either of the two. `K2_DYNAMIC_BED_MESH_CALIBRATE` stops after the mesh being measured; `K2_HEAT_SOAK_CALIBRATE` can't be cancelled during its final part, about 20 minutes of mesh, checks and homing. `K2_TUNE_STOP` still works too. |
| `K2_SCREWS_TILT` | Tells you how far to turn each bed leveling screw (see [Leveling the bed screws](tuning.md#leveling-the-bed-screws)). |

## Maintenance

> **Clear the printer first.** `K2_MAINTENANCE` drives the toolhead around the whole bed
> and raises the bed to 5 mm below the nozzle. Nothing may lie on the bed, under it or in
> the way of the toolhead: no print, no tools, no cloth, no hands.

| Command | What it does |
|---|---|
| `K2_MAINTENANCE` | Run after cleaning and greasing the rods, rails and lead screws, it spreads the fresh grease (about 5 minutes on the K2 Plus). Homes first if needed, lowers the bed, drives 5 laps around the bed plus both diagonals, centers the toolhead and moves Z 3 times over almost its full travel. `ROUNDS=` sets the number of laps (1 to 20). Not during a print or a calibration. |
