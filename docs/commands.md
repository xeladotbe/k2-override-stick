# Console commands

Type these in the Fluidd/Mainsail console:

| Command | What it does |
|---|---|
| `SET_OVERRIDE_ACTIVE VALUE=0` | Switch the overrides off without pulling the stick (`VALUE=1` switches them on again). With the stick plugged in, the next restart or re-plug switches them on again. |
| `APPLY_MATERIAL_Z_OFFSET MATERIAL=PETG BED_TYPE="High Temp Plate"` | Shows and applies the Z-offset for that combination (only outside a print). `FILAMENT_PROFILE="…"` adds a [filament profile's own settings](configuration.md#per-filament-settings). |
| `K2_STATUS` | Shows the installed version (`dev` = copied from the repository), whether the overrides are active, the cached meshes with how many prints used them, the last 10 mesh checks, the `K2_TUNE` results and a settings file that was not applied. In Fluidd/Mainsail also as a popup; `K2_STATUS POPUP=0` writes to the console only. |
| `K2_STATUS MATERIAL=PETG BED_TYPE="High Temp Plate" BED_TEMP=70` | The same, plus every setting as it resolves for that combination (outside a print), with `FILAMENT_PROFILE="…"` for one filament profile. |
| `K2_REPORT MATERIAL=PETG BED_TYPE="High Temp Plate" BED_TEMP=70` | Writes everything a question or bug report needs into the console as one block: version, the relevant `printer.cfg` values, the settings for that combination, the `K2_TUNE` results, the cached meshes and the last 10 mesh checks with every point and how long the bed soaked. No file names. Copy it into your [GitHub discussion](https://github.com/xeladotbe/k2-override-stick/discussions) together with your printer model and firmware version. Without `MATERIAL=` etc. it leaves out the settings. |
| `K2_CLEAR_MESH_CACHE` | Deletes all cached meshes (never the `default` profile). |
| `K2_CLEAR_MESH_CACHE FILTER=70c` | Deletes only the cached meshes whose name contains `70c`. |
| `K2_TUNE BED_TEMP=70` | Measures how *your* bed behaves at that temperature and suggests settings for it (see [Tuning the settings for your printer](tuning.md#tuning-the-settings-for-your-printer)). With the experimental bed following module installed it measures full meshes for 45 minutes and calibrates the module too (about 65 minutes in total); `FOLLOW=0` runs it as without the module. |
| `K2_TUNE_STOP` | Cancels a running `K2_TUNE` (not during its final part, about 20 minutes of mesh, checks and homing). |
| `K2_FILAMENT_Z_OFFSET Z=0.045` | Sets this print's Z-offset, keeping a fresh mesh's drift correction (meant for the filament profile's start G-code, see [Z-offset in the filament profile](configuration.md#z-offset-in-the-filament-profile)). |
| `K2_SCREWS_TILT` | Tells you how far to turn each bed leveling screw (see [Leveling the bed screws](tuning.md#leveling-the-bed-screws)). |
| `K2_MAINTENANCE` | Run after cleaning and greasing the rods, rails and lead screws: lowers the bed, drives the toolhead 5 times around the whole bed plus both diagonals, centers it and moves Z 3 times over almost its full travel, which spreads the fresh grease (about 5 minutes on the K2 Plus). Homes first if needed. `ROUNDS=` sets the number of laps (1 to 20). Not during a print or a `K2_TUNE` run. |
