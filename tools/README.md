# Measure how your bed moves

A heated bed keeps bending long after it has reached its temperature.
`bed_movement.py` measures how much and where, on a **K2, K2 Pro or K2 Plus**. I
collect these measurements to find out whether the mesh can follow the bed during
a print, so that a long heat soak isn't needed any more
([#13](https://github.com/xeladotbe/k2-override-stick/issues/13)).

You don't need the K2 Override Stick for it, and nothing is installed on the
printer.

## What it does

1. Shows the printer's state and asks before it starts.
2. Homes, then heats the bed to 70 °C. The nozzle stays cold, no filament is used.
3. Measures full bed meshes back to back, for about 50 minutes in total.
4. Turns the bed off and saves one `.json` file on your computer.
5. Restarts Klipper once and checks that your old mesh is back.

The measurement replaces the active mesh (`default`), but only until that restart:
nothing is written to the printer's configuration. If the script can't restart
Klipper, it says so. Then restart the printer yourself.

> **Use at your own risk.** The script heats the bed and moves the printer. Stay
> nearby, as you would with a print. The script has measured one K2 Plus (firmware
> V1.1.8.0). The K2 and K2 Pro have only been tested with a simulated printer.

## Before you start

- The printer has been off or unheated for several hours, best overnight. The
  script refuses to start if the bed isn't cold.
- Your usual plate is on, empty and clean. The nozzle is clean.
- You have Python 3.8 or newer on your computer, see below.
- The computer stays on and connected for the whole time.

## Python

Open a terminal (on Windows: press the Windows key, type `cmd`, press Enter) and
run `python --version`, on macOS and Linux `python3 --version`. If it shows 3.8 or
newer, you are ready. If not:

- **Windows:** install Python 3 from the Microsoft Store, or from
  [python.org](https://www.python.org/downloads/) with **Add python.exe to PATH**
  ticked in the installer.
- **macOS:** use the installer from
  [python.org](https://www.python.org/downloads/).
- **Linux:** it is usually there already, otherwise install `python3` with your
  package manager.

Then open a new terminal. No extra packages are needed.

## Run it

Download [`bed_movement.py`](bed_movement.py), open a terminal in that folder and
use your printer's IP address:

```sh
python bed_movement.py 192.168.1.50
```

On macOS and Linux it is usually `python3`.

The bed is measured at 70 °C, because that should also tell how it moves at lower
temperatures, for example at 50 °C for PLA. So far I could only check that on my own
bed. If you want to help with that, measure again on another day, with a cold printer
and `--bed 50` at the end of the command. Any temperature from 50 to 100 works, and
measurements you have already made at 50 °C are useful too.

**To stop early**, press Ctrl+C once and leave the window open: the mesh in
progress is finished first (up to 5 minutes), then the bed goes off. If your
computer crashes or loses the connection, the printer turns the bed off itself
about 10 minutes after the last command. In that case restart the printer before
the next print.

## What's in the file

It is plain text, so you can open it in any editor before you share it. Shortened,
it looks like this:

```
{
  "script": 1,
  "time": "2026-12-20 09:58",
  "note": "K2 Plus, 1.1.8.0, High Temp Plate",
  "bed": 50,
  "x": [5.0, 47.5, 90.0, ...],
  "y": [5.0, 47.5, 90.0, ...],
  "axis_maximum": [352.5, 352.0, 360.0, 0.0],
  "start": 1787.527484018,
  "temps": [
    [1888.4, 50.08, 50.0, 24.75, 24.3],
    ...
  ],
  "meshes": [
    {
      "start": 1787.777911935,
      "end": 2027.764920091,
      "z": [[-0.038, -0.103, -0.08, ...], ...],
      "t": [[2001.6, 1998.7, 1995.8, ...], ...]
    },
    ...
  ],
  "log": []
}
```

| Field | Meaning |
|---|---|
| `script` | version of the script |
| `time` | date and time of the start, from your computer |
| `note` | exactly what you typed in |
| `bed` | bed temperature you chose |
| `x`, `y` | positions of the mesh points in mm |
| `axis_maximum` | how far the axes can move, shows the size of the printer |
| `start` | when the bed was hot, in seconds on the printer's internal clock |
| `temps` | every 5 seconds: time, bed, bed target, chamber, nozzle |
| `meshes` | for each mesh: start, end, height of every point in mm (`z`) and when it was probed (`t`) |
| `log` | Klipper error messages during the measurement, normally empty |

There is no IP address, printer name, serial number or print file name in it.
