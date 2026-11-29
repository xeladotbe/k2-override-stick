# K2 Plus Override Stick

Klipper macro tweaks for the **Creality K2 Plus** that live on a USB stick, so
they can be set up again after a firmware update or factory reset.

- **Z-offset per material and build plate**: e.g. PETG on the textured plate
  gets a different offset than PLA on the smooth one.
- **Heat soak before the print**: the bed heats up, then waits a configurable
  time so it is thermally settled. The print is paused meanwhile, so
  **cancelling works at any time**.
- **Bed mesh cache**: the mesh is measured once per bed temperature and plate and
  reused afterwards, instead of probing before every print.
- **Small prints**: skip the soak and optionally probe only the area around the
  print.
- **Tuned for your bed**: `K2_TUNE` measures how your bed behaves when it heats
  up and sets the soak and the mesh checks from that, automatically.
- **Firmware updates**: everything lives on the stick, the printer only keeps
  two small trigger scripts. The update from V1.1.6.4 to V1.1.7.0 kept those
  scripts, so re-plugging the stick was enough to redo the changes the update
  had reverted. Whether future updates behave the same is unknown; if the
  scripts are gone, one SSH command sets everything up again.

Everything is configured in one file on the stick. Pull the stick and the
printer behaves exactly like stock again.

> **Status: beta.** Developed and tested on a K2 Plus with firmware
> **V1.1.6.4** and **V1.1.7.0**. A user reported it working on a **K2 Pro**
> (V1.1.6.4). Other firmware versions or the K2 may work but are untested.

> **Use at your own risk.** This project changes the printer's Klipper
> configuration and renames Creality's stock macros. It comes without any
> warranty (see [LICENSE](LICENSE)); you are responsible for your printer and
> your prints.

**Quick start:**
1. Copy the `k2-overrides` folder to a USB stick and plug it in (details under
   [Installation](docs/quick-start.md#installation)). It works right away with cautious defaults.
2. For the best results, run `K2_TUNE BED_TEMP=<temp>` once per bed temperature
   you print at (e.g. 50 for PLA, 70 for PETG), each time with a cold printer
   (about an hour). Prints at that temperature then use the measured check
   tolerances on their own (`tune_profile`, default `'good'`; `'best'` for the
   strictest checks). The soak stays your `soak_minutes`; `K2_TUNE` only shortens it.
3. Set your Z-offset per material and plate ([Configuration](docs/configuration.md#configuration)).

## Documentation

| Page | What's in it |
|---|---|
| [Quick start](docs/quick-start.md) | requirements, installation from a USB stick, slicer setup |
| [Configuration](docs/configuration.md) | writing your settings, every setting, per print and per filament |
| [Tuning and leveling](docs/tuning.md) | `K2_TUNE`, leveling the bed screws |
| [How it works](docs/how-it-works.md) | what happens at a print start, the mesh cache, console messages |
| [Troubleshooting](docs/troubleshooting.md) | problems, updates, firmware updates, uninstalling, limitations |
| [Console commands](docs/commands.md) | all commands at a glance |
| [Manual installation](docs/manual-installation.md) | without a stick and without SSH |

---

Background, design decisions and firmware findings: [docs/DESIGN.md](docs/DESIGN.md).

Licensed under the [MIT License](LICENSE). Not affiliated with Creality.
