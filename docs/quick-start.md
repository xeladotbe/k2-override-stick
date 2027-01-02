# Quick start

From the download to the first print. No stick or SSH? See
[Manual installation](manual-installation.md).

## What you need

- Creality K2 Plus (V1.1.6.4, V1.1.7.0, V1.1.8.0) or K2 Pro (V1.1.6.4,
  V1.1.8.3); the K2 is untested (see
  [Known limitations](troubleshooting.md#known-limitations))
- Root access via SSH: enable it in the printer's settings menu (Creality's
  default root password is `creality_2024`)
- A USB stick formatted as FAT32 or exFAT (it can hold your print files too)
- A computer with `ssh` (built into Windows 10/11, macOS and Linux)
- A slicer that lets you edit the machine start G-code (Creality Print,
  OrcaSlicer)

New to these words?

| Word | Meaning |
|---|---|
| Klipper | the software that runs the printer; you reach it in the browser through Fluidd or Mainsail |
| Macro | a named list of commands the printer runs in one go, e.g. `START_PRINT` |
| Console | the page in Fluidd/Mainsail where the printer writes messages and you can type commands |
| Z-offset | a small correction of the distance between nozzle and bed in the first layer |
| Probing | the nozzle touches the bed to measure its height |
| Bed mesh | a height map from many probed points, so the first layer follows an uneven bed |
| Heat soak | waiting after the bed is hot, because it keeps changing its shape while it warms through |

## The short way: the installer

It replaces steps 1 and 2. Plug the stick into the printer (it may be empty),
open a terminal on your computer and run one line:

- **Windows (PowerShell):**

  ```powershell
  irm https://github.com/xeladotbe/k2-override-stick/releases/latest/download/install.ps1 | iex
  ```

- **macOS, Linux:**

  ```sh
  curl -fsSL https://github.com/xeladotbe/k2-override-stick/releases/latest/download/install.sh | sh
  ```

You can read the scripts first: [`install.ps1`](https://github.com/xeladotbe/k2-override-stick/blob/main/installer/install.ps1),
[`install.sh`](https://github.com/xeladotbe/k2-override-stick/blob/main/installer/install.sh).

It asks for the printer's IP address and the root password. Press Enter for the
value in brackets, Creality's default password. Then it downloads the latest
release, copies it to the stick and runs the bootstrap, which restarts Klipper
once. When it says `Done`, go on with [step 3](#3-set-up-the-slicer).

Did it stop with an error? The message says why; steps 1 and 2 do the same by hand.

## 1. Prepare the USB stick

1. Download
   [`k2-overrides.zip`](https://github.com/xeladotbe/k2-override-stick/releases/latest/download/k2-overrides.zip)
   from the latest [release](https://github.com/xeladotbe/k2-override-stick/releases/latest)
   and unpack it.
2. Copy the `k2-overrides` folder to the **root** of the stick. Keep the name:
   that is how the printer recognizes the stick.

## 2. Plug it in and run the bootstrap once

Plug the stick into the printer and run, with your printer's IP address:

```sh
ssh root@<printer-ip> "sh /mnt/exUDISK/k2-overrides/scripts/bootstrap.sh; logread | grep k2-overrides"
```

It takes up to a minute and restarts Klipper once. The log should end with
`Overrides active`, and the Fluidd/Mainsail console shows
`[K2_OVERRIDES] Override active: 1`. From now on, plugging in the stick or
booting the printer does this on its own.

## 3. Set up the slicer

In **Printer settings → Machine G-code → Machine start G-code**, find
the line that starts with `START_PRINT` and replace it with this one (it adds
`MATERIAL=` and `BED_TYPE=`). Leave all other lines as they are:

```
START_PRINT EXTRUDER_TEMP=[nozzle_temperature_initial_layer] BED_TEMP=[bed_temperature_initial_layer_single] MATERIAL={filament_type[initial_tool]} BED_TYPE="{curr_bed_type}"
```

The parts in `[ ]` and `{ }` are placeholders that the slicer fills in. They are
written for Creality Print; if your slicer names them differently, the `Plan:` line
in [step 5](#5-check-it-with-a-print) shows a wrong or missing material or plate.
Keep the quotes around `BED_TYPE`, plate names contain spaces. Without this line
everything still works, only without material- and plate-specific values.
Settings for a single filament need one more parameter, see
[Per-filament settings](configuration.md#per-filament-settings).

Leave **"Print Calibration"** in the print dialog off. When it is on, the printer
runs Creality's own bed calibration and this project stays out of the way (no
soak, no mesh cache; the Z-offset is still applied).

## 4. Add your settings (optional)

The defaults work as they are. To change something, pull the stick, open
`k2-overrides/00_user_config.cfg` on your computer (the first bootstrap created
it), add what you need and plug the stick back in while nothing is printing:

```
[k2_settings default]
soak_minutes: 10

[k2_settings PETG on Textured PEI Plate]
z_offset: 0.02
```

More in [Configuration](configuration.md#configuration).

## 5. Check it with a print

At the print start, the console shows a line like this:

```
[K2_OVERRIDES] Plan: PETG on Textured PEI Plate, bed 70C, mesh calibrate bed_mesh_70c_0c_textured_pei_plate, soak 10.0 min, Z-offset 0.02
```

It should name your material, plate and values. During the soak the print shows
as **paused**; that is intended. No such line? See
[Troubleshooting](troubleshooting.md).

## Next step

Run [`K2_HEAT_SOAK_CALIBRATE`](tuning.md#tuning-the-settings-for-your-printer) once for each
bed temperature you print at. The mesh checks then fit your bed, and the soak is
shortened if your bed settles faster than `soak_minutes`.
