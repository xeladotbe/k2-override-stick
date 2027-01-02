<h1 align="center">
  <img src="docs/images/logo.svg" alt="k2-toolkit" width="300">
</h1>

[![Release](https://img.shields.io/github/v/release/xeladotbe/k2-override-stick?display_name=tag)](https://github.com/xeladotbe/k2-override-stick/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Klipper](https://img.shields.io/badge/Klipper-macros-5a9e5a.svg)](https://www.klipper3d.org/)
![Tested on K2 Plus](https://img.shields.io/badge/tested-K2%20Plus-00a1ff.svg)
![Reported on K2 Pro](https://img.shields.io/badge/reported-K2%20Pro-7aa7c7.svg)
[![Issues](https://img.shields.io/github/issues/xeladotbe/k2-override-stick.svg)](https://github.com/xeladotbe/k2-override-stick/issues)
[![Discussions](https://img.shields.io/github/discussions/xeladotbe/k2-override-stick.svg)](https://github.com/xeladotbe/k2-override-stick/discussions)

Klipper macro tweaks for the **Creality K2 series** (developed on the K2 Plus)
for better first layers. Creality's own macros stay on the printer, one command
switches back to them. A USB stick is optional: it keeps a copy for the time after
a firmware update or factory reset.
Until v0.8 this project was called K2 Override Stick.

![Overview: Z-offset and heat soak for every material and plate, the mesh cache, small prints, and settings from the console](docs/images/overview.svg)

- **Z-offset per material and build plate**, set in one file.
- **Change settings from the console** with `K2_SET` and keep them with `K2_SAVE`,
  also a Z-offset you set on the display during a print.
- **Heat soak before the print.** The print is paused meanwhile, so cancelling
  works at any time.
- **Bed mesh cache:** measured once per bed temperature and plate, and checked
  before it is used again.
- **Small prints** skip the soak and can mesh only the area around the print.
- **Tuned for your bed:** `K2_HEAT_SOAK_CALIBRATE` measures how your bed behaves when it heats
  up, sets the mesh checks from that and can shorten the soak.

**Experimental, off by default:**

- **[Dynamic bed mesh](docs/dynamic-bed-mesh.md):** print without the heat soak.
  A Klipper module moves the mesh along while the printer warms up. It needs one
  calibration of about 30 minutes first.

  [![A fixed mesh and a dynamic bed mesh during the first layer, while the printer warms up](docs/images/dynamic-bed-mesh.svg)](docs/dynamic-bed-mesh.md)

- **Faster start:** `macro_cache: on` keeps the compiled macros on the printer,
  so Klipper doesn't compile them at every start. On my K2 Plus it was ready
  about 20 seconds sooner (see [Settings](docs/configuration.md#settings)).

> **Status: beta.** Developed and tested on a **K2 Plus** with firmware
> **V1.1.6.4**, **V1.1.7.0** and **V1.1.8.0**. Users report it working on the
> **K2 Pro** with **V1.1.6.4** and **V1.1.8.3**. The K2 and other firmware
> versions may work but are untested.

> **Use at your own risk.** This project changes the printer's Klipper
> configuration and renames Creality's stock macros. It comes without any
> warranty (see [LICENSE](LICENSE)); you are responsible for your printer and
> your prints.

## Quick installation

You need root access enabled on the printer. Then run one line on your computer:

**Windows (PowerShell):**

```powershell
irm https://github.com/xeladotbe/k2-override-stick/releases/latest/download/install.ps1 | iex
```

**macOS, Linux:**

```sh
curl -fsSL https://github.com/xeladotbe/k2-override-stick/releases/latest/download/install.sh | sh
```

It asks for the printer's IP address and root password, installs the latest
release and restarts Klipper once, so don't run it during a print. If a USB stick
is plugged in, it gets a copy of everything, your settings included.
You can read the scripts first: [`install.ps1`](installer/install.ps1),
[`install.sh`](installer/install.sh).

Before the first print, [set up the slicer](docs/quick-start.md#2-set-up-the-slicer).

## Documentation

**New here? Start with the [Quick start](docs/quick-start.md).** It takes you
from the download to the first print.

| Page | What's in it |
|---|---|
| [Quick start](docs/quick-start.md) | installation, slicer setup, first settings |
| [Configuration](docs/configuration.md) | simple and advanced notation, every setting, per print and per filament |
| [Tuning and leveling](docs/tuning.md) | `K2_HEAT_SOAK_CALIBRATE`, leveling the bed screws |
| [Dynamic bed mesh](docs/dynamic-bed-mesh.md) | experimental: print without the heat soak, a Klipper module moves the mesh along with the warming bed |
| [Console commands](docs/commands.md) | all commands at a glance |
| [How it works](docs/how-it-works.md) | print start, heat soak, mesh cache, console messages |
| [Troubleshooting](docs/troubleshooting.md) | problems, updates, pre-releases, firmware updates, uninstalling, limitations |
| [Manual installation](docs/manual-installation.md) | without SSH |
| [Design notes](docs/DESIGN.md) | for developers: decisions and firmware findings |

---

Licensed under the [MIT License](LICENSE). Not affiliated with Creality.
