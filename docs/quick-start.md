# Quick start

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
3. Optionally create your own settings (see [Configuration](configuration.md#configuration)).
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
