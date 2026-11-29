# How it works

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

## Bed mesh cache

For each combination of bed temperature and plate, the first print measures the
bed and saves the mesh as a profile, e.g. `bed_mesh_70c_0c_textured_pei_plate`
(bed 70 °C, chamber 0 °C). Later prints with the same combination load it
instead of probing the whole bed. First they probe up to 9 of its points over the
print area (about 30 seconds). If the bed has moved since, it gets measured again
and the cache is replaced. This happens, for example, right after a long print,
when the whole machine is warm (seen: 0.04–0.05 mm lower than after a short
warm-up). Small prints skip this check. Clear the cache after a nozzle change, a Z calibration or
when a plate looks different: see `K2_CLEAR_MESH_CACHE` under
[Console commands](commands.md#console-commands). A manual bed calibration (`G29`, or from
the display) always measures fresh and is not cached, and doesn't replace the
cache for the next print. When the app measures while preparing a print ("Print
Calibration"), that print uses the app's fresh mesh instead, without a soak.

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
