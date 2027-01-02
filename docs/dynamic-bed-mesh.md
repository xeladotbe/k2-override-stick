# Dynamic bed mesh

**Experimental, off by default.** Instead of waiting for the bed to settle (heat soak),
a print measures a fresh mesh and starts at once. While the bed keeps warming up, the
`dynamic_bed_mesh` module moves the mesh along with it. For that it has to measure once
how your bed moves.

![A fixed mesh and a dynamic bed mesh during the first layer, while the printer warms up](images/dynamic-bed-mesh.svg)

On this page: [set it up](#set-it-up) · [check that it works](#check-that-it-works) ·
[when it isn't used](#when-it-isnt-used) · [adjust it](#adjust-it) ·
[switch it off](#switch-it-off) · [feedback](#feedback) ·
[how it works](#how-it-works)

## Set it up

You need a working installation ([Quick start](quick-start.md)). Without a stick, do
[steps 1 and 2 by hand](#without-a-stick), then go on with step 3.

### 1. Switch it on

Add this to `k2-overrides/00_user_config.cfg` **on the stick**, for all prints:

```
[k2_settings default]
dynamic_bed_mesh: 1
```

Or only for one material:

```
[k2_settings PLA]
dynamic_bed_mesh: 1
```

If the heading is already in your file, add only the second line below it. Editing the
printer's copy in Fluidd or Mainsail doesn't install the module, and the next bootstrap
overwrites it with the stick's file.

### 2. Let the bootstrap install the module

With nothing printing, plug the stick in again, or restart the printer with the stick
plugged in. If you edit the stick in the printer over the network, run the bootstrap
[by hand](configuration.md#changing-settings-later). It copies the module and restarts
Klipper.

Then type `K2_STATUS` in the console. A line that starts with
`dynamic_bed_mesh module:` means the module is there. After a later *update* of the module, switch
the printer off and on once.

### 3. Calibrate

Until this is done, prints keep the heat soak.

1. Let the printer get **cold**. A bed above 35 °C is refused. Plate on, nozzle clean,
   nothing printing.
2. Run this **once, with the highest bed temperature you print at**. It covers all lower
   ones too. Without `BED_TEMP=` it uses 70 °C.

   ```
   K2_DYNAMIC_BED_MESH_CALIBRATE BED_TEMP=70
   ```

It homes, heats the bed and measures one full mesh after another until the module has
seen enough. `K2_CALIBRATE_STOP` cancels it after the mesh being measured.

| Bed | Usually | At most |
|---|---|---|
| up to 70 °C | 30 minutes | 45 minutes |
| 100 °C | 45 minutes | 60 minutes |

With more mesh points than 9x9 it takes longer, with 13x13 about 50 minutes at 70 °C.

At the end the console shows one of these:

| Message | Meaning |
|---|---|
| `done, valid up to 73C bed temperature` | Ready, the next print uses it. It counts for 3 °C more than you measured. |
| `done, this bed hardly moves up to 73C …` | Less than 0.02 mm, there is nothing to follow. Prints up to that temperature start without a heat soak and use the mesh cache as usual. |
| `not usable (…)` | The module can't predict your bed from this. A calibration from before stays; without one, prints keep the heat soak. Please [send the measurement](#feedback) before you calibrate again, it may be a bug in the module. |

Calibrate again after changing the bed's mounting, for example its screws or springs, or
when the correction no longer fits after some time. The module compares the meshes of
your prints with its prediction where it can, and [asks for a new
calibration](#when-it-isnt-used) itself. Another plate doesn't need a new calibration:
every print measures its own mesh, and the module doesn't compare the meshes of two
different plates. For that the slicer has to send `BED_TYPE`, see
[Quick start](quick-start.md).

A new run replaces the old calibration, they aren't combined. So don't measure every
temperature: after 70 °C, a run at 50 °C would leave only prints up to 53 °C covered.

[`K2_HEAT_SOAK_CALIBRATE`](tuning.md#tuning-the-settings-for-your-printer) is
independent of this and still worth running: whenever the module can't follow the bed,
the print soaks as usual.

## Check that it works

At the print start the `Plan:` line says `mesh dynamic`, usually with `soak none`:

```
[K2_OVERRIDES] Plan: PLA on High Temp Plate, bed 50C, mesh dynamic (fresh around the print, moved along with the bed), soak none, Z-offset 0.015
```

During the print, `K2_STATUS` in the console shows what the module does right now and up
to which temperature it is calibrated:

```
dynamic_bed_mesh module: on, following; calibrated up to 73C, last check none yet
  middle +0.054 mm, largest 0.061 mm, mesh 9.8 min old, 81 of 81 probe times, unknown past up to 0.001 mm
```

- `following`: the mesh is being moved. `middle` is the correction in the middle of the bed,
  `largest` the biggest one anywhere.
- `waiting: the bed has moved less than 0.01 mm`: all is well, there is nothing to correct
  yet. Normal in the first minutes and on a bed that has been warm for long.

The correction can keep rising for hours. It only matters for the lower part of a
print: Klipper fades every mesh out with height, on the K2 Plus from 5 mm to 50 mm
(`fade_start` and `fade_end` under `[bed_mesh]` in `printer.cfg`). Above that the mesh no
longer changes the print.

## When it isn't used

Then the print soaks as usual, and the console says why:

| `Dynamic bed mesh not used: …` | What to do |
|---|---|
| `the dynamic_bed_mesh module is not installed` | Repeat [step 2](#2-let-the-bootstrap-install-the-module). If it stays like this, `ssh root@<printer-ip> "logread \| grep k2-overrides"` says why. |
| `dynamic_bed_mesh has no calibration` | Do [step 3](#3-calibrate). |
| `dynamic_bed_mesh is calibrated up to 73C` | This print's bed is hotter. Calibrate at that temperature. |
| `dynamic_bed_mesh does not know the past of the bed yet` | Nothing. It can happen after the printer was switched off with a warm bed, and passes once the bed has cooled down. |

Prints that don't soak anyway, such as small ones, keep the mesh they would use
without the module.

If the bed moves clearly differently than predicted twice in a row, the module switches
itself off and asks for a new calibration.

## Adjust it

**First layer still uneven somewhere?** Let the bed soak a few minutes before the
mesh. It moves most at the beginning, so the module has less left to predict:

```
[k2_settings default]
dynamic_bed_mesh: 1
dynamic_bed_mesh_soak_minutes: 10
```

This also works for [one material or plate](configuration.md#simple-notation).

**First layer worse when the bed is still warm from the last print?** Let the printer
measure the full mesh then, about 4 minutes on a K2 Plus. After a cold start it still
probes only around the print. [Why this can help](#how-it-works).

```
[k2_settings default]
dynamic_bed_mesh: 1
dynamic_bed_mesh_warm_start: full
```

This one counts for all prints, so it only works under `[k2_settings default]`.

**Largest correction:** by default the module moves no point by more than 0.5 mm. To
change that (0.05 to 1 mm):

```
[k2_settings default]
dynamic_bed_mesh: 1
dynamic_bed_mesh_max_correction: 0.4
```

## Switch it off

- **For one print:** `K2_DYNAMIC_BED_MESH=0` on the
  [`START_PRINT` line](configuration.md#per-print-overrides).
- **For good:** set `dynamic_bed_mesh` to `0` on the stick (everywhere it is `1`) and let
  the bootstrap run. Klipper then no longer loads the module. Your calibration stays, in
  case you switch it on again.

## Feedback

Results from other beds are welcome, good or bad.

[`K2_REPORT`](commands.md) also writes `dynamic_bed_mesh_report.json` with your
calibration, the measurement behind it and the last full meshes. After a calibration that
was `not usable` it holds that measurement, so the calculation can be repeated and checked.
The next calibration overwrites it. Download it in Fluidd or Mainsail and attach it to
your [GitHub discussion](https://github.com/xeladotbe/k2-override-stick/discussions). It
contains no names of printed files, no serial number and no network address, and nothing
is sent on its own.

## Without a stick

The module belongs outside the configuration folder, so Fluidd and Mainsail can't upload
it: this part needs SSH access.

If you can put a USB stick into the printer, the stick installation is easier: copy the
whole `k2-overrides` folder onto it
[with `scp`](troubleshooting.md#updating-and-firmware-updates) and run the bootstrap. It
installs the module too, and puts it back after a firmware update.

Otherwise, on top of the [manual installation](manual-installation.md):

1. With nothing printing, run this from the unpacked `k2-overrides` folder:

   ```sh
   scp -O modules/dynamic_bed_mesh.py modules/dynamic_bed_mesh.cfg root@<printer-ip>:/usr/share/klipper/klippy/extras/
   ```

   Copy both files: the `.cfg` switches the module on, without it Klipper ignores the
   `.py`. Nothing has to be added to `printer.cfg`.
2. Switch it on in `custom/00_user_config.cfg`, in the
   [advanced notation](configuration.md#advanced-notation): under
   `[gcode_macro USER_CONFIG]`, above the `gcode:` line, add

   ```
   variable_dynamic_bed_mesh: 1
   ```

3. Switch the printer off and on, then [calibrate](#3-calibrate).

If a firmware update removes the module, Klipper starts without it and prints soak as
usual; copy the two files again.

## How it works

This is the maths behind it, you don't need it to use the module.

The sensor says 50 °C long before the whole bed is warm. The rest warms up over hours,
and the bed keeps changing its shape meanwhile. The `dynamic_bed_mesh` module estimates
how warm the bed is inside and moves each point of a freshly measured mesh accordingly.

The whole printer warms up, not just the bed: frame and gantry move too. The probe only
measures the distance between nozzle and bed, so it can't tell which part moved. The
module doesn't need to know that, it follows the sum. When these docs say "the bed
moves", they mean this distance.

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
saw, and never more than
`dynamic_bed_mesh_max_correction` (0.5 mm).

**An example.** One K2 Plus, bed at 50 °C, started cold. At the mesh `x1` was 27 °C and
`x2` 23 °C. In the middle of the bed all `a` add up to 0.0053 and all `b` to 0.0058. Once
everything has reached 50 °C, the middle should have risen by

```
0.0053 * (50 - 27) + 0.0058 * (50 - 23) = 0.28 mm
```

After 85 minutes the module was at 0.21 mm. That bed isn't a stock one, so expect other numbers
on yours.

**Why the mesh around the print is enough.** Every point that is probed has its real,
measured height, in a full mesh as well as in a small one. Only the movement after that is
calculated, in the same way for both. So the printer probes only around the print, also on
a bed that is still warm from the last one.

A full mesh has one advantage: it shows the whole dome of the bed, and from that the module
can tell how warm the bed is inside, so how much movement is still to come. A mesh around a
larger print usually shows enough of the dome too. A few centimeters look almost the same cold and
warm, there the module relies on the bed temperatures it has recorded. After a cold start
these are right anyway. After a long print or a pause they can be a little off: on my bed
that made 0.005 to 0.008 mm in about half an hour, not worth 4 minutes of probing to me.
I don't know yet how much it is on other beds. If your first layer is worse in a print
started on a warm bed than after a cold start, try
[`dynamic_bed_mesh_warm_start: full`](#adjust-it) and [tell me](#feedback).

The full mesh is still measured if the print reaches beyond the probed points, if the file
doesn't contain the outline of every object, if its name contains `#`, `*` or `;`, or for
every print with [`small_print_adaptive_mesh: 0`](configuration.md#settings).

**What is uncertain.** A calibration sees the first 30 to 60 minutes; everything after
that is calculated, not measured. If the bed was already warm for long at the mesh, or is
cooling, the module also compares the shape it measured with the one it expected and
corrects its estimate of `x2`, as long as the mesh shows enough of the dome. When it can't tell how warm the bed is inside, it does nothing and the print
soaks as usual.

The calibration only measures while the bed warms up. Going from a hot bed to a much
cooler one, for example PLA right after ABS, hasn't been tested yet.
