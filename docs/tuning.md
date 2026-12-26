# Tuning and leveling

## Tuning the settings for your printer

The defaults are cautious starting values. Beds differ (plate, mounting, a warped
"taco" bed), so the right soak time and check tolerances do too.
`K2_HEAT_SOAK_CALIBRATE BED_TEMP=<temp>` measures them on your printer. Run it **once for each
bed temperature you print at**. Below Creality's `default_bed_temp` (50 °C on the
K2 Plus) it is refused: a print that cool still soaks and meshes at that
temperature, so the result would never be used.

### Running K2_HEAT_SOAK_CALIBRATE

1. Start with a **cold** printer, plate on, nozzle clean, nothing printing. A warm
   bed (above 35 °C) is refused; `FORCE=1` skips that check, but the suggestions
   get less reliable.
2. It moves on its own for about an hour, with the nozzle off: keep the door
   closed and your hands out. `K2_CALIBRATE_STOP` cancels it, but not during the final
   part (steps 4 and 5, about 20 minutes).
3. It homes, probes the bed middle 10 times (probe noise), heats the bed and
   probes the middle every minute (corners and edge middles every 5 minutes) until the bed
   stops moving, at most `MAX_MINUTES=` (default 45).
4. It runs the print start's mesh check five times: home Z and probe 9 points
   (3 times each, as a print does), then a full mesh, then four more rounds of
   home Z and the 9 points. How far those rounds differ from the first sets
   `mesh_check_tolerance`.
5. The bed turns off, and the suggestions are printed and kept (`K2_STATUS` shows
   them again). There are two sets: **good** (shorter soak, the cache is used
   more often) and **best** (the bed has fully settled, strictest checks, more
   re-measuring). The line `Settling at minute ...` shows how far the corners
   and the middle still moved at the end, next to the limits for "settled". If
   a run stops at `MAX_MINUTES` not settled, it tells you whether it missed by a
   little or the bed was still clearly moving.

### Using the results

You don't have to copy anything. With `tune_profile` set to `good` (the default)
or `best`, every print at a tuned bed temperature uses these values, and the
`Plan:` line says so. They replace `mesh_check_tolerance`,
`mesh_stable_tolerance` and `soak_stable_mm_per_min` from your configuration,
with these exceptions:

- **The soak:** `soak_minutes` stays the maximum, so a long suggestion never
  surprises you. It is shown in the `Plan:` line and `K2_STATUS`, e.g.
  `soak 10.0 min (config, K2_HEAT_SOAK_CALIBRATE good 50C suggests 15)` if you set 10; raise
  `soak_minutes` if you want it. With the defaults (PLA 15, PETG 25, ABS and ASA
  35 minutes) the suggestion mostly fits below them, so it shortens the soak.
- **A run that didn't settle:** if it stopped at `MAX_MINUTES` before the bed was
  still, prints ignore both soak values (`soak_minutes` and
  `soak_stable_mm_per_min`) and use your configuration. The mesh check values
  still apply.
- **Checks you turned off:** a `mesh_check_tolerance` or `mesh_stable_tolerance`
  of `0` stays off.
- **Per print:** `K2_*` parameters on the `START_PRINT` line still win, and
  `K2_TUNE_PROFILE=` picks the profile
  ([per-print overrides](configuration.md#per-print-overrides)).

Prints at other temperatures use your configuration, and `K2_STATUS` lists the
temperatures still missing a run. `tune_profile: off` ignores the results; you
can then copy single values into your configuration.

### Tuning again

After changing the plate or the bed's mounting, run `K2_HEAT_SOAK_CALIBRATE` again from cold. The
new result replaces the old one for that temperature only. Results are stored per
bed temperature, not per plate, and are separate from the mesh cache:
`K2_CLEAR_MESH_CACHE` doesn't touch them, and `K2_HEAT_SOAK_CALIBRATE` doesn't add to or clear
the cache.

## Dynamic bed mesh (experimental)

With `dynamic_bed_mesh: 1` a print uses either the heat soak or a fresh mesh that
moves along with the warming bed. For that the `dynamic_bed_mesh` module has to know how
your bed moves: `K2_DYNAMIC_BED_MESH_CALIBRATE BED_TEMP=<temp>` measures it.
[How it works](how-it-works.md#dynamic-bed-mesh) explains the maths.

The module is a small addition to Klipper itself, installed by the bootstrap:

- Put `dynamic_bed_mesh: 1` into the `00_user_config.cfg` **on the stick**, for all
  prints or for one material. Editing the printer's copy in Fluidd or Mainsail doesn't
  install the module, and the next bootstrap overwrites it with the stick's file.
- Then let the bootstrap run: plug the stick in again, or restart the printer with the
  stick plugged in. If you edit the stick in the printer over the network, run it
  [by hand](configuration.md#changing-settings-later). During a print it
  installs nothing.

Until the module is calibrated, prints keep the heat soak. After an update of the module,
switch the printer off and on once.

1. Run it **once, at the highest bed temperature you print at**. It covers all lower
   ones too. Without `BED_TEMP=` it uses 70 °C.
2. Start with a **cold** printer, plate on, nozzle clean, nothing printing. A bed
   above 35 °C is refused.
3. It homes, heats the bed and measures one full mesh after another. After each one
   the module decides whether it has seen enough. That takes about 30 minutes, 45 at
   most. A bed hotter than 70 °C moves further and needs more meshes: at 100 °C about
   45 minutes, 60 at most. With more mesh points than 9x9 it takes longer, with 13x13
   about 50 minutes at 70 °C. `K2_CALIBRATE_STOP` cancels it after the mesh being measured.
4. If your bed hardly moves (less than 0.02 mm), the module has nothing to do. With
   `dynamic_bed_mesh: 1` prints up to that temperature then start without a heat soak
   and use the mesh cache as usual.
5. If the module still can't predict your bed by then, the measurement is not
   used. A calibration from before stays; without one, prints keep the heat soak.

If the first layer is still uneven somewhere, let the bed soak a few minutes before the
mesh: `dynamic_bed_mesh_soak_minutes: 10`, for all prints or
[per material](configuration.md).

The correction that `DYNAMIC_BED_MESH` shows in the console can keep rising for hours. It
only matters for the lower part of a print: Klipper fades every mesh out with height,
on the K2 Plus from 5 mm to 50 mm (`fade_start` and `fade_end` under `[bed_mesh]` in
`printer.cfg`). Above that the mesh no longer changes the print.

By default the module moves no point by more than 0.5 mm. To change that, create a file
`dynamic_bed_mesh.cfg` next to `printer.cfg` and restart Klipper:

```
[dynamic_bed_mesh]
max_correction: 0.4
```

**Tell us how it went:** [`K2_REPORT`](commands.md#console-commands) also writes
`dynamic_bed_mesh_report.json` with your calibration and the last full meshes. Download
it in Fluidd or Mainsail and attach it to your
[GitHub discussion](https://github.com/xeladotbe/k2-override-stick/discussions). It
contains no names of printed files, no serial number and no network address, and nothing
is sent on its own.

Run it again after changing the plate or the bed's mounting. It is independent of
`K2_HEAT_SOAK_CALIBRATE`, which is still worth running: whenever the module can't
follow the bed, the print soaks as usual.

## Leveling the bed screws

Only for beds whose corners can be adjusted with screws or knobs (e.g. an
aftermarket plate on springs). `K2_SCREWS_TILT` runs `Z_TILT_ADJUST` first (the
left/right tilt is the printer's job, only what remains is the screws'), then
probes the bed middle, each corner and the middle again, and prints how far to
turn each screw: clockwise (CW) or counter-clockwise (CCW) as seen from below,
in minutes on a clock face (60 minutes = one turn):

```
K2_SCREWS_TILT (after Z_TILT, relative to the corners' mean, tolerance 0.03 mm):
  front left: -0.185, CCW 16 min seen from below (loosen)
  front right: -0.267, CCW 23 min seen from below (loosen)
  back left: +0.159, CW 14 min seen from below (tighten)
  back right: +0.292, CW 25 min seen from below (tighten)
Turn the screws, then measure again
```

In Fluidd/Mainsail the result also opens as a popup with a *Measure again*
button. Turn the screws and measure again until every corner says `ok`.

- Each corner is compared with the mean of all corners, not with the middle: a
  heated bed domes, and no screw can fix that, since raising every corner lifts
  the middle along with them. The dome is shown as a note and left to the mesh.
- Cold is the best choice: quick and repeatable. Warm works too, but only after a
  full soak. A bed that is still cooling down (heater off, above 30 °C) or still
  heating gets a note: don't turn the screws on those results.
- Give the springs some preload first: if the knobs only just touch, tighten all
  four by the same amount (e.g. one turn); that lowers the whole plate evenly and
  leaves room to turn either way.
- Changing a screw's direction first takes up the thread's backlash, so the first
  few minutes after a reversal move the corner less.
- A twisted bed carrier can't be fixed by moving the plate as a whole; the screws
  handle it only because each corner sits on its own spring.

These settings have no heading in the simple notation, they use the
[advanced notation](configuration.md#advanced-notation). Both can be in one file:

```
[k2_settings PETG]
soak_minutes: 21

[gcode_macro USER_CONFIG]
variable_screw_pitch: [0.5, 0.7, 0.5, 0.5]
```

The defaults below are those of the latest release. The ones that apply to your
printer are in `00_defaults.cfg` on your stick.

| Setting | Default | Meaning |
|---|---|---|
| `screw_positions` | `{}` | Probe point `[X, Y]` next to each screw, e.g. `{'front left': [20, 20], ...}`. `{}` = the four corners of `[bed_mesh]`. |
| `screw_pitch` | `0.7` | Thread pitch in mm per turn (M4 `0.7`, M3 `0.5`): one number, or `[back left, back right, front left, front right]` seen from the front, e.g. `[0.5, 0.7, 0.5, 0.5]`. With your own screw names: `{'name': 0.5, ...}`. |
| `screw_loosen_raises` | `1` | `1` = loosening a screw raises its corner (spring under the plate), `0` = tightening does. |
| `screw_tolerance` | `0.03` | A corner within this many mm of the corners' mean counts as level. |
