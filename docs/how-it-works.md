# How it works

## The stick

A firmware update on the K2 Plus can reset the printer configuration, and a
factory reset wipes it completely. This project keeps all of its files on a USB
stick instead. From the stick, `bootstrap.sh` sets the printer up:

1. installs two tiny trigger scripts on the printer: one reacts when the stick
   is plugged in or removed, the other runs at every boot,
2. copies the `.cfg` files into the printer's config (`printer_data/config/custom/`)
   and adds one line to `printer.cfg`: `[include custom/k2_overrides.cfg]`,
   which includes the rest. Your settings file is checked on the way, and the
   [simple notation](configuration.md#simple-notation) is translated,
3. renames the stock macros it extends (e.g. `START_PRINT` becomes
   `START_PRINT_STOCK`; a backup of the original `gcode_macro.cfg` is kept),
4. sets Creality's `forced_leveling` in `printer.cfg` to `false` if it is on
   (it forces a full mesh before every print),
5. restarts Klipper if anything changed and switches the overrides on.

It runs automatically whenever the stick is plugged in or the printer boots;
only the very first time (and after a factory reset) you start it by hand.
When the stick is removed, the overrides are switched off. The files stay on the
printer but pass everything straight through to the stock macros.

## How a print runs

```mermaid
flowchart TD
    start(["START_PRINT from the slicer"]) --> plan["<b>Plan</b><br/>material, plate, bed temperature;<br/>settings from the config, K2_HEAT_SOAK_CALIBRATE and K2_* params"]
    plan --> soakq{"Heat soak?"}

    soakq -->|"no: the app just measured,<br/>small print, or soak_minutes 0"| stock
    soakq -->|yes| heat["Bed heats up<br/>(the print shows as paused)"]
    heat --> soak["Heat soak: soak_minutes,<br/>or until the bed has settled"]
    soak -->|"time up, bed settled,<br/>or Resume pressed"| stock

    stock["Stock start: home, clean the nozzle"] --> meshq{"Bed mesh?"}

    meshq -->|"the app just measured"| appmesh["Use the app's mesh"]
    meshq -->|"small print"| adaptive["Measure only around the print"]
    meshq -->|"cached for this<br/>temperature and plate"| check["Probe up to 10 of its points"]
    meshq -->|"none yet, used mesh_max_uses times,<br/>or last measured on a moving bed"| full

    check -->|matches| load["Load the cached mesh"]
    check -->|"bed changed"| full["Measure the full mesh,<br/>then probe the middle 3 times"]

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

When the app measures the bed while preparing a print ("Print Calibration"),
that print uses the app's fresh mesh, without a soak.

## Heat soak

Once the bed has reached its temperature, the printer waits `soak_minutes` so the
bed is thermally settled. The print is paused meanwhile.

- **Temperature:** below Creality's `default_bed_temp` (50 °C on the K2 Plus) the
  bed soaks and is meshed at that temperature; the print's own temperature is set
  afterwards.
- **Bed still hot** from the last print (more than 3 °C over): the printer first
  waits for it to come down, at most 10 minutes, then soaks anyway with a warning.
- **Cancel** works at any time and takes effect within about a second, a little
  longer while the printer is homing or probing.
- **Resume** (touchscreen, slicer or Fluidd) skips the rest of the soak: the
  printer starts homing and probing right away and continues the print. The
  touchscreen and the slicer show a spinner until the print runs. A bed that
  hasn't soaked through never replaces the cache: a cached mesh whose check
  passes is used, otherwise this print measures a mesh for itself only, and the
  cache stays as it was ("Soak cut short: fresh mesh for this print only").

### Dynamic soak

With `soak_stable_mm_per_min` above `0`, the printer probes the bed middle every
minute of the soak and the four corners every 5 minutes. It starts the print as
soon as the middle rises, and each corner moves against the middle, at most that
many mm per minute: after 7 minutes at the earliest (so it needs `soak_minutes`
above 7) and after `soak_minutes` at the latest.

Some beds look quiet for the first minutes and deform later (seen on a K2 Plus
with a 5 mm aluminium plate at 70 °C); there it would stop too early. `K2_HEAT_SOAK_CALIBRATE`
checks your bed for that and suggests `0` if it happens.

### Small prints

A print whose objects cover less than `small_print_coverage_pct` of the bed
skips the soak, as long as all objects together are at most
`small_print_max_size` (150 mm) wide and deep. Four small parts in the corners
or one long bar cover little of the bed, but they reach across the whole dome it
forms while heating, so they get the soak; the console then says
`Not a small print`. The prime tower of a multi-color print counts as well: a
small part in the middle of the bed with its tower in a corner gets the soak.

The size comes from the object outlines the slicer writes for **Exclude
Object**; if your G-code has none, no print counts as small. The prime tower
isn't one of these objects. It counts through the print size Creality Print
writes into the file; without that size only the objects count. With
`small_print_adaptive_mesh: 1` only the area around the print is probed (not
cached). With `0` it uses the cached full-bed mesh, and the soak is only skipped
if that mesh can be used.

## Bed mesh cache

For each combination of bed temperature and plate, the first print measures the
bed and saves the mesh as a profile, e.g. `bed_mesh_70c_0c_textured_pei_plate`
(bed 70 °C, chamber 0 °C). Later prints with the same combination load it
instead of probing the whole bed.

- **Reference points:** right before a mesh is measured, 9 points are probed
  (the corners, the middle of each edge and the bed middle, taken from
  `mesh_min`/`mesh_max` in `printer.cfg`, so they fit the K2, K2 Pro and K2 Plus).
  Each point is probed 3 times in a row and the middle value counts, so a single
  stray probe never ends up in the reference. They are saved with the mesh, if it
  gets cached. A full measurement takes about 2 minutes longer for that.
- **Check:** before a cached mesh is loaded, the same 9 points are probed again
  the same way, 3 times each (about 2 minutes), and compared with its reference
  points. If they differ by more than `mesh_check_tolerance` on average, or any
  single point does, the bed is measured again and the cache replaced (about 4.5
  minutes; the check's points become the new reference).
  This happens, for example, right after a long print, when the whole machine is
  warm (seen: 0.04–0.05 mm lower than after a short warm-up). Small prints skip
  the check. A mesh cached by a version before 0.8.0 has no reference points
  yet: the first checked print measures it again once.
- **Age:** after `mesh_max_uses` prints it is measured again, since the check only
  probes a few points.
- **Clearing:** do it after a nozzle change, a Z calibration or when a plate looks
  different, with [`K2_CLEAR_MESH_CACHE`](commands.md#console-commands).
- **Manual calibration** (`G29`, or from the display) always measures fresh, is
  not cached and doesn't replace the cache.

### A bed that is still moving

A fresh mesh is checked for bed movement. The bed middle is probed 3 times right
before the mesh (with the reference points) and 3 times
after it (about 4.5 minutes later). Each side counts with its middle value, so a
single stray probe can't decide it (about 15 seconds more per fresh mesh). The
middle right after Z was homed there must read about 0, and the middle after the
mesh must not differ from it by more than `mesh_stable_tolerance`. Otherwise the
bed was still rising or sinking (not soaked through, or the soak was skipped with
Resume): the print goes ahead with that mesh, but it isn't cached, so the next
print measures again. There is no second mesh. Without reference points (check
off) the mesh's own middle stands in for the probes before it.

The middle is probed first and printed last, and the bed keeps rising a little
until the first layer. So `mesh_drift_correction` puts that part of the measured
movement onto this print's Z-offset (`0.5` = half). It only acts from 0.005 mm of
movement (below that it's probe noise and less than one Z step), only for this
print, at most `mesh_stable_tolerance`, and never below `min_z_offset`.

## Dynamic bed mesh

Experimental, off by default; how to set it up is in
[Tuning](tuning.md#dynamic-bed-mesh-experimental). This is the maths behind it, you
don't need it to use it.

The sensor says 50 °C long before the whole bed is warm. The rest warms up over hours,
and the bed keeps changing its shape meanwhile. The `dynamic_bed_mesh` module estimates
how warm the bed is inside and moves each point of a freshly measured mesh accordingly.

A mesh only shows the distance between nozzle and bed. Part of the movement may come
from the printer's frame warming up, not from the bed. The correction is the same
either way.

**1. How warm is the bed inside?** Two temperatures are followed, every 5 seconds. `T`
is the bed sensor, `x1` follows it within minutes, `x2` follows `x1` and takes much
longer:

```
x1 += (T  - x1) * (1 - exp(-dt / fast))
x2 += (x1 - x2) * (1 - exp(-dt / slow))
```

**2. How far has a point moved since the mesh?** `a` and `b` are its millimeters per °C.
Every mesh point has its own, they come from your calibration:

```
dz = sum of  a * (x1 - x1 at the mesh)  +  b * (x2 - x2 at the mesh)
```

The sum runs over several pairs of time constants (`fast` 2 to 20 minutes, `slow` 20 to
300), those that fit your calibration best. One pair alone would claim to know the slow
part better than a short calibration can.

**3. Limits.** No point rises more than 25 % plus 0.01 mm beyond what the calibration
saw, and never more than `max_correction` (0.5 mm).

**An example.** One K2 Plus, bed at 50 °C, started cold. At the mesh `x1` was 27 °C and
`x2` 23 °C. In the middle of the bed all `a` add up to 0.0053 and all `b` to 0.0058. Once
everything has reached 50 °C, the middle should have risen by

```
0.0053 * (50 - 27) + 0.0058 * (50 - 23) = 0.28 mm
```

After 85 minutes the module was at 0.21 mm. That bed isn't a stock one, so expect other numbers
on yours.

**What is uncertain.** A calibration sees the first 30 to 60 minutes; everything after
that is calculated, not measured. If the bed was already warm at the mesh, the module
also compares the shape it measured with the one it expected and corrects its estimate
of `x2`. When it can't tell how warm the bed is inside, it does nothing and the print
soaks as usual.

The calibration only measures while the bed warms up. Going from a hot bed to a much
cooler one, for example PLA right after ABS, hasn't been tested yet.

## What you see during a print

All messages start with `[K2_OVERRIDES]`. A typical start:

```
[K2_OVERRIDES] tune_profile good: no K2_HEAT_SOAK_CALIBRATE result for 70C (run K2_HEAT_SOAK_CALIBRATE BED_TEMP=70), using the config
[K2_OVERRIDES] Plan: PETG on High Temp Plate, bed 70C, mesh load bed_mesh_70c_0c_high_temp_plate (check 0.025 mm), soak 5.0 min, Z-offset 0.007
[K2_OVERRIDES] Heat soak: bed to 70C, then 5.0 min, print paused meanwhile
[K2_OVERRIDES] Bed at 70C, soaking 5.0 min
[K2_OVERRIDES] Heat soak: 4 min left
...
[K2_OVERRIDES] Mesh check bed_mesh_70c_0c_high_temp_plate: middle +0.004, mean +0.004, max 0.004, spread 0.000 (tolerance 0.025): cache ok. X5 Y5 +0.004, ...
[K2_OVERRIDES] Z-offset for PETG on High Temp Plate: 0.007
```

The `Plan:` line sums up everything decided for this print. The first line only
appears while there is no [`K2_HEAT_SOAK_CALIBRATE`](tuning.md#tuning-the-settings-for-your-printer)
result for that bed temperature.
