# Tuning and leveling

## Tuning the settings for your printer

The defaults are cautious starting values. Beds differ (plate, mounting, a
warped "taco" bed), so the right soak time and check tolerances do too.
`K2_TUNE BED_TEMP=<temp>` measures them on your printer. Use the bed
temperature you actually print at; below Creality's `default_bed_temp` (50 °C
on the K2 Plus) it is refused, because a print that cool still soaks and meshes
at that temperature, so the result would never be used.

1. Start it with a **cold** printer (bed at room temperature), plate on, nozzle
   clean. Nothing may be printing. It moves on its own for about an hour:
   keep the door closed and your hands out. A warm bed (>35°C) is refused with an
   error asking you to let it cool down first; `FORCE=1` skips that check, but
   the settling curve is then incomplete and the suggestions less reliable.
2. It homes, probes the bed middle 10 times (probe noise), heats the bed and
   then probes the middle every minute (the corners every 5 minutes) until the
   bed stops moving (at most `MAX_MINUTES=`, default 45).
3. Then it measures a full mesh, repeats the cached-mesh check against it
   three times and homes Z five times to see how exactly the middle reads 0.
4. At the end the bed turns off and the suggested values are printed and kept:
   `K2_STATUS` shows them again later, per bed temperature. There are two
   sets: **good** (shorter soak, the cache is used more often) and **best**
   (the bed has fully settled, strictest checks, more re-measuring).

You don't have to copy anything: set `tune_profile` to `good` or `best`
(see [Configuration](configuration.md#configuration)) and every print at a tuned bed temperature
uses those values; the `Plan:` line says so. The soak is the exception: `soak_minutes`
stays the maximum, so a long suggested soak never surprises you. If you want
it, raise `soak_minutes` (per material or plate). Run `K2_TUNE` once for each bed temperature
you print at. Prints at other temperatures keep the normal settings, and
`K2_STATUS` lists the temperatures still missing a `K2_TUNE` run. You can still copy single values into the config instead. The nozzle stays
off throughout. `K2_TUNE_STOP` cancels it, except during the final mesh.

To re-tune a temperature (e.g. after changing the plate or the bed's
mounting), run `K2_TUNE` again at that temperature, from cold. The new result
replaces the old one for that temperature only; other temperatures keep
theirs. Results are stored per bed temperature, not per plate, and are
separate from the mesh cache: `K2_CLEAR_MESH_CACHE` doesn't touch them, and
`K2_TUNE` doesn't add to or clear the cache.

## Leveling the bed screws

Only for beds whose corners can be adjusted with screws or knobs (e.g. an
aftermarket plate on springs). `K2_SCREWS_TILT` runs `Z_TILT_ADJUST`
first (the left/right tilt is the printer's job, only what remains is the
screws'), then probes the bed middle, each corner and the middle again, and
prints how far to turn each screw: clockwise (CW) or counter-clockwise (CCW)
as seen from below, where the knobs are, in minutes on a clock face (60
minutes = one turn):

```
K2_SCREWS_TILT (after Z_TILT, relative to the corners' mean, tolerance 0.03 mm):
  front left: -0.185, CCW 16 min seen from below (loosen)
  front right: -0.267, CCW 23 min seen from below (loosen)
  back left: +0.159, CW 14 min seen from below (tighten)
  back right: +0.292, CW 25 min seen from below (tighten)
Turn the screws, then measure again
```

Each corner is compared with the mean of all corners, not with the middle: a
heated bed domes (the middle rises above the corners), and no screw can fix
that, since raising every corner lifts the middle along with them. The dome
is shown as a note and left to the mesh.

In Fluidd/Mainsail the result also opens as a popup with a *Measure again*
button. Turn the screws, measure again, until every corner says `ok`.

- It measures the bed as it is. Cold is the best choice: quick and
  repeatable. Warm works too (the dome drops out), but only after a full soak,
  or the bed is still changing shape while it probes. A bed that is still
  cooling down (heater off, above 30 °C) or still heating gets a note saying
  so: don't turn the screws on those results.
- Give the springs some preload first: if the knobs only just touch, tighten
  all four by the same amount (e.g. one turn); that lowers the whole plate
  evenly and leaves room to turn either way.
- Changing a screw's direction first takes up the thread's backlash, so the
  first few minutes after a reversal move the corner less.
- A twisted bed carrier can't be fixed by moving the plate as a whole; the
  screws handle it only because each corner sits on its own spring.

Settings in `00_user_config.cfg`:

| Setting | Default | Meaning |
|---|---|---|
| `screw_positions` | `{}` | Probe point `[X, Y]` next to each screw, e.g. `{'front left': [20, 20], ...}`. `{}` = the four corners of `[bed_mesh]`. |
| `screw_pitch` | `0.7` | Thread pitch of the screws in mm per turn (M4 `0.7`, M3 `0.5`). One number for all screws, or one per corner as `[back left, back right, front left, front right]` seen from the front, e.g. `[0.5, 0.7, 0.5, 0.5]` for M3 everywhere but an M4 back right. With your own `screw_positions` names: `{'name': 0.5, ...}`. |
| `screw_loosen_raises` | `1` | `1` = loosening a screw raises its corner (spring under the plate), `0` = tightening does. |
| `screw_tolerance` | `0.03` | A corner within this many mm of the middle counts as level. |
