# Design notes

How the override stick works inside, and the Klipper/firmware facts behind the
decisions. For installation see the [quick start](quick-start.md), for settings the [configuration](configuration.md) page.

- [Repository layout](#repository-layout)
- [Stick, bootstrap and boot](#stick-bootstrap-and-boot)
- [How a print runs](#how-a-print-runs)
- [Hooks into the stock macros](#hooks-into-the-stock-macros)
- [Settings resolution](#settings-resolution)
- [Klipper and firmware facts](#klipper-and-firmware-facts)
- [Development](#development)

## Repository layout

```
k2-override-stick/
├── k2-overrides/                 # what gets installed; on a stick it lies in the root, the folder name is the marker
│   ├── scripts/
│   │   ├── bootstrap.sh          # sets the printer up (installer, boot script, hotplug "add", manual)
│   │   ├── uninstall.sh          # undoes everything bootstrap.sh did, mesh cache included (manual)
│   │   ├── common.sh             # Moonraker HTTP helpers over nc (no curl/wget on the printer)
│   │   ├── user_config.py        # checks and translates 00_user_config.cfg, run by Klipper's Python
│   │   └── printer/              # installed onto the printer by bootstrap.sh
│   │       ├── hotplug.sh        # → /etc/hotplug.d/block/95-k2-overrides
│   │       └── init.sh           # → /etc/init.d/k2-overrides (procd rc.common, START=99)
│   ├── 00_defaults.cfg           # USER_CONFIG with every setting's default
│   ├── 00_state.cfg              # save_variables, SET_OVERRIDE_ACTIVE, per-print state _K2 + helpers
│   ├── 00_user_config.cfg        # the user's USER_CONFIG overrides (not in git, on the stick, created by bootstrap.sh)
│   ├── 00_user_config.cfg.example  # template for the above: [k2_settings] headings
│   ├── 00_user_config.advanced.example  # all settings in the variable_ notation, as comments
│   ├── 00_version.cfg            # _K2_VERSION: 'dev', the release workflow writes "<tag> (<commit>)" into the zip
│   ├── 10_print_plan.cfg         # _K2_RESOLVE (settings), _K2_PLAN (the print)
│   ├── 20_bed_mesh.cfg           # BED_MESH_CALIBRATE / BED_MESH_CALIBRATE_START_PRINT hooks, K2_CLEAR_MESH_CACHE
│   ├── 30_print_flow.cfg         # START_PRINT, soak, start sequence, Z-offset
│   ├── 40_print_hooks.cfg        # END_PRINT, PRINT_PREPARE_CLEAR, RESUME_EXTERNAL_PROCESS, PRINT_TEMP_SET
│   ├── 50_calibrate.cfg          # K2_CALIBRATE_STOP, the state both calibrations share, the old K2_TUNE names
│   ├── 51_heat_soak_calibrate.cfg # K2_HEAT_SOAK_CALIBRATE: measures the bed, suggests soak and tolerances
│   ├── 52_dynamic_bed_mesh_calibrate.cfg # K2_DYNAMIC_BED_MESH_CALIBRATE: measures the bed for the dynamic_bed_mesh module
│   ├── 60_screws.cfg             # K2_SCREWS_TILT: minutes per leveling screw
│   └── 70_maintenance.cfg        # K2_MAINTENANCE: moves that spread fresh grease
│   (modules/dynamic_bed_mesh.py + .cfg: the Klipper module and its section, installed on demand by bootstrap.sh)
├── installer/                    # install.ps1, install.sh: install over SSH, attached to each release
├── LICENSE
└── docs/DESIGN.md
```

## Stick, bootstrap and boot

A firmware update can wipe `/mnt/UDISK` (including `printer_data/config`) and
`/etc`; the V1.1.6.4 → V1.1.7.0 update instead kept `/mnt/UDISK` (our copies,
includes, mesh profiles, version file) and only replaced `gcode_macro.cfg`,
which undid our renames. Bootstrap handles both.

**Where the files are** (ADR-067, v0.9.0). The printer keeps a complete copy of
`k2-overrides` in `/mnt/UDISK/.k2-overrides/source` and starts from it. A stick is
optional. Up to v0.8 everything lived on the stick, and the printer switched the
overrides off when it was pulled: that made the stick a requirement, and twice a USB
dropout nobody caused left the next print stock (2026-11-01, 2026-11-29).

| Run from | When | Files | Settings |
|---|---|---|---|
| any folder, usually `/tmp` | installer, by hand | copied to the printer, and to the stick if one is mounted | as below |
| the stick | plugged in, or boot with it | copied to the printer if they differ | the stick's `00_user_config.cfg` |
| the printer's copy | boot without a stick | as they are | `custom/00_user_config.cfg` |

With a stick the stick always wins, older version or not: that keeps "copy a version
onto the stick and plug it in" working in both directions. So the installer has to update
the stick too, else the next boot would bring the old version back; it warns if the stick
can't be written. User files (`00_user_config*.cfg`, `*.bak`) are never part of the copy.

Klipper macros can't be unloaded at runtime, so the copied files stay on the
printer. On/off is the persistent `save_variables` key `override_active`, set
by `SET_OVERRIDE_ACTIVE`; with 0, every override passes straight through to
stock (`START_PRINT` checks it, all other hooks only act inside our own flow).

**Triggers.** The hotplug script waits on `add` of an `sd*` device for the mount at
`/mnt/exUDISK` and runs `bootstrap.sh` from the stick in the background; `remove` does
nothing. The boot script covers what hotplug can't: at power-on the "add" may fire before
Klipper/Moonraker are up (or not at all). It waits up to 40 s for the mount and runs the
stick's `bootstrap.sh`, or the printer's copy if there is none.

**On and off.** A run switches the overrides on, unless the user switched them off
(`override_active = 0` in `.variables.cfg`) and nothing new was installed. So
`SET_OVERRIDE_ACTIVE VALUE=0` survives a restart. A cached `teardown.sh` means that an
older version was in charge until now, whose 0 may come from pulling the stick: then on.

**`bootstrap.sh`**, in order:

1. Re-runs itself from a private copy in `/tmp/k2-overrides-run.<pid>` (removed
   on exit). A shell keeps its script open, and a stick with open files can't
   be unmounted when pulled: it then stays mounted as a dead `sda1` and the
   next plug-in comes up as `sdb` and isn't mounted at all (seen once on
   hardware 2026-09-29; a reboot clears it). Then the lock
   (`/tmp/k2-overrides.lock`, tmpfs, so a stale lock can't survive a reboot):
   hotplug, boot script and manual runs can overlap. It holds the folder the run started
   from: a second run from the same folder ends at once, one from another folder waits up
   to 3 min, or a stick plugged in while the printer's copy is being applied would be missed.
2. Installs `scripts/printer/hotplug.sh` and `init.sh` into `/etc` if missing or
   different (copy, `chmod`, atomic `mv`) and enables the boot script if
   `/etc/rc.d` has no link yet.
3. Waits until Klipper has left its startup phase, also when it is in `error`
   (so a broken config can still be repaired). Then stops if a print runs or
   is paused (the restart in step 11 would kill it).

   `print_running` answers in three states: running, none, or *unknown* when
   Moonraker gives no HTTP answer at all. Unknown used to count as "no print",
   which is the wrong direction for something that restarts Klipper (2026-11-13). The files are still written, since that can't disturb a
   print, but step 11 skips the restart and `SET_OVERRIDE_ACTIVE`, says so in
   the log and exits 1: the settings then apply at the next restart. An answer
   *without* `print_stats` (Klipper not connected) stays "no print", so a
   config that stops Klipper can still be repaired. `uninstall.sh` refuses on
   unknown, since it deletes things.
4. Backup of the pristine `gcode_macro.cfg` as `.k2-overrides/gcode_macro.cfg.orig`
   whenever it has no `_STOCK` section of ours (first run, or after a firmware
   update replaced it); in that case the migrations are replayed from 0 even if
   the version file survived.

   Then the save_variables (#11, v0.9.0): V1.1.8.0 deleted
   `custom/.variables.cfg`. Klipper writes a new one right at startup
   (`_K2_MIGRATE`, `SET_OVERRIDE_ACTIVE`), so a missing file can't be the sign;
   the sign is that none of our data keys (`k2_tune*`, `k2_mesh_*`) are in it.
   Then `.k2-overrides/variables.cfg.bak` comes back, or if that is gone too
   `.variables.cfg.bak` on a stick; the printer's copy first, since a stick
   may have been used on another printer. That forces the restart in step 11,
   and `_K2_DATA_RESTORED` says so in the console (an older format is then
   migrated, see Data migrations below). Not with Moonraker silent
   (`PRINT_UNKNOWN`): without the restart Klipper would write its in-memory
   variables over the file. A file with our data is copied to the
   printer's backup and a plugged-in stick whenever it differs (after step 6), so the backup is as old as the last bootstrap run.
5. Checks that `gcode_macro.cfg` has a section for each of the six macros we
   redefine, either under its own name or already as `X_STOCK`. If one is
   missing, nothing is written, the run ends with an error, and an include of
   our config already in `printer.cfg` is removed and Klipper restarted, so the
   printer runs stock instead of merging our macros into the stock ones of the
   same name. Without the check, `rename_stock_macro` returned 1 and `set -e`
   ended the run inside the migration: some sections renamed, no version file
   and no include, i.e. a printer without `START_PRINT`, and every later
   bootstrap stopped at the same place (2026-11-13).
6. Copies the files to `source/` if they differ (into `source.new`, then renamed), from the
   installer also to the stick, and works with `source/` from here on. If the printer's copy
   can't be written, the run ends with an error before anything is set up.

   **Migrations**: numbered, ordered renames of stock macro sections in
   `gcode_macro.cfg` (`[gcode_macro X]` → `[gcode_macro X_STOCK]`), tracked in
   `.k2-overrides/version`. A number, once shipped, is never redefined; a
   correction gets a new number (a stick already at that version would skip a
   redefined one). Each rename is idempotent.

   | # | Renamed |
   |---|---|
   | 1 | `START_PRINT`, `PRINT_PREPARE_CLEAR`, `BED_MESH_CALIBRATE_START_PRINT`, `END_PRINT`, `RESUME_EXTERNAL_PROCESS`, `PRINT_TEMP_SET` |

7. Syncs the `*.cfg` into `config/custom/` (only
   if the content differs). Two kinds are warned about and left out: a second
   `00_user_config*.cfg`, since `k2_overrides.cfg` includes that pattern and
   Klipper reads the matches sorted, so `00_user_config_old.cfg` (`_` sorts
   after `.`) quietly won over the real settings; and a name with a space,
   which the word-split manifest loop below could never retire (2026-11-13).

   `00_user_config.cfg` is the one file not copied as it is:
   `user_config.py`, run by the `python_path` from `/printer/info`, checks it
   and writes what goes into `custom/` (see Settings resolution). A rejected
   file isn't installed; the installed copy stays if Klipper can read it, else
   it is removed and the defaults apply. A stick without the file gets the printer's
   settings, or `00_user_config.cfg.example` if there are none.

   Without a stick the file is `custom/00_user_config.cfg` itself, as in a manual
   installation: the user edits it in Fluidd, `K2_SAVE` writes it, and the same check runs
   over it. `[k2_settings]` headings in it are translated (the original stays as
   `00_user_config.bak`). A rejected file becomes `00_user_config_rejected.txt`, because
   Klipper doesn't start with it, and `.k2-overrides/user_config.bak`, the last good one,
   comes back. The `.txt` is checked again at every run and used once it is correct. The
   backup also comes back if `custom/` was deleted. A new printer gets
   `00_user_config.advanced.example`, which explains every setting.

   After step 11,
   `_K2_USER_CONFIG_CHECK` shows the rejection in the console and keeps it for
   `K2_STATUS` (or clears it). Without a working Python (no interpreter, or any
   exit code other than 0 and 3) a file is installed unchecked, unless it has
   `[k2_settings]` headings, which would stop Klipper.
8. Removes retired files: a manifest (`.k2-overrides/installed.list`) lists
   what bootstrap installed; a file in it that is no longer one of ours (gone
   from the new version, or now ignored as above) loses its copy and its include.
   Files someone else put into `custom/` are never touched.
9. One line `[include custom/k2_overrides.cfg]` in `printer.cfg`, **before**
   the `#*# <---- SAVE_CONFIG ---->` trailer (see facts below). That file
   includes the others in order: `00_user_config.cfg` must be read after
   `00_defaults.cfg` (see Settings resolution). Includes of our other files
   (one per file up to v0.2.0) are removed. The simulator loads the files
   through `k2_overrides.cfg` and checks that it lists every `.cfg` once, in
   file name order.
10. Removes the cached `teardown.sh` and `common.sh` of older versions.
11. `FIRMWARE_RESTART` via Moonraker if anything changed, but not before
   `motor_control` reports `motor_ready` (at most 1 min): after each start
   Klipper writes the parameters of the motor boards for some seconds, and a
   restart shouldn't cut that off. Then waits for `ready` (logs Klipper's
   `state_message` if it doesn't come back), then `SET_OVERRIDE_ACTIVE VALUE=1` (see
    "On and off").

`uninstall.sh` reverses this (same `/tmp` copy and lock, refuses during a
print): triggers first, so a plugged-in stick can't set things up again, then
`K2_CLEAR_MESH_CACHE` while our macros are still loaded, then every
`[gcode_macro X_STOCK]` back to `X` (rather than restoring the `.orig` backup,
which may predate a firmware update), the manifest's includes and files,
`.variables.cfg`, `.k2-overrides/`, the `.variables.cfg.bak` on a plugged-in
stick (a reinstall would otherwise restore it), and a
`FIRMWARE_RESTART`.

Bootstrap logs through `logger` only: `logread | grep k2-overrides`.

**Data migrations** (v0.9.0) are a second numbering, separate from the
bootstrap's: they change what the macros saved in `.variables.cfg`, not the
stock config. `[delayed_gcode _K2_MIGRATE]` runs one second after every start,
in the macros rather than the bootstrap, so a manual install gets them too. It
runs `_K2_DATA_<n>` for every number above `k2_data_version`, then saves the
latest. Same rule as above: a shipped number is never redefined. Each one is a
no-op on data that doesn't have the old format, so empty data (fresh install,
or a file the firmware update deleted and no backup restored) just gets the version, and a
migration that dies halfway is simply replayed at the next start. Data with a
higher version than the stick knows (an older stick plugged in again) gives a
warning and stays untouched. Old formats are converted once here instead of
being handled wherever the data is read.

| # | Changed |
|---|---|
| 1 | `k2_tune` results from before the two tiers (v0.8.0): the flat `rec` becomes `rec.best` |

## How a print runs

Per-print state lives in `00_state.cfg`, split by how long it lives (v0.9.0;
before, all of it sat in `_K2` and two places reset it, so a forgotten line
carried a value into the next print):

- `_K2`: one print, cleared by `_K2_RESET`: `phase`, `plan` (written once by
  `_K2_PLAN`, only read afterwards), `idle_orig`, `mesh_shift`, `filament_z`.
- `_K2_JOB`: the app's marks while it prepares a job (`prepared`,
  `fresh_mesh`, `fresh_mesh_temp`), cleared by `_K2_JOB_CLEAR` when our
  `START_PRINT` consumes them or the print ends.
- `_K2_SOAK`: one soak (`wait_left`, `end`, `left`, `minute`, `probes`,
  `corners`, `dynamic`, `waited`, `cut`), reset by `_K2_SOAK_RESET` in
  `_K2_BEGIN`; `waited` and `cut` stay readable after the print.
- `_K2_CHECK`: one reference or check round (`points`, `reps`, `mids`), reset
  in `20_bed_mesh.cfg` when a round starts.
- `_K2_RESOLVE`: the last resolved settings (`settings`, `tune`), see below.

`phase`:

```
idle ─(app's Print Calibration)─> app_mesh ─┐
idle ─────────────── START_PRINT ───────────┴─> heating ─> soaking ─> starting ─> printing ─> idle
                                (no soak: straight to starting)      END_PRINT / any abort ─> idle
```

1. **`START_PRINT`** (stock renamed to `START_PRINT_STOCK`): with the stick off
   it runs the stock macro. Otherwise `_K2_RESOLVE {rawparams}`, `_K2_PLAN
   {rawparams}`, then `_K2_BEGIN`. Klipper renders each line only when it is
   dispatched, so each line already sees what the one before wrote; that is how
   "return values" work here.
2. **`_K2_RESOLVE`** (`10_print_plan.cfg`) validates `MATERIAL`/`BED_TYPE`/
   `FILAMENT_PROFILE` and the `K2_*` params, resolves every setting and the bed
   temperatures into `_K2_RESOLVE.settings` and reports parameter errors;
   nothing else. `K2_STATUS`, `K2_REPORT` and `APPLY_MATERIAL_Z_OFFSET` with
   `MATERIAL=` call only this (`RESOLVED=1` makes their second macro read it):
   before v0.9.0 they ran the whole plan, which overwrote `_K2.plan`, printed a
   `Plan:` line for a print that didn't exist and stored `k2_tune_missing`.
   **`_K2_PLAN`** then decides the print from those settings: whether the print is small (shoelace area over the
   `exclude_object` polygons against the probed area from `[bed_mesh]`
   `mesh_min`/`mesh_max`, plus the longer side of the rectangle around all
   objects against `small_print_max_size`: coverage alone let four 50 mm cubes
   in the corners, 9 % of the bed, skip the soak; a prime tower is no object,
   so the size in the file's header counts too, see Firmware behavior; if the
   bed size can't be read, no print counts as small, with a warning, since a
   guessed bed size would skip soaks on a smaller bed; the app emits
   `EXCLUDE_OBJECT_DEFINE` before `START_PRINT`), the mesh profile
   `bed_mesh_<bed>c_<chamber>c_<plate>`, the mesh action and the soak:
   - `stock`: the app measured while preparing this job (`_K2_JOB.fresh_mesh`,
     see Firmware behavior), or phase `app_mesh` on older firmware; no
     mesh step, no soak.
   - `adaptive`: small print with `small_print_adaptive_mesh: 1`; calibration
     with `GCODE_FILE=` around the print, no cache, no soak.
   - `dynamic` (ADR-038, called `follow` until 2026-12-24): `dynamic_bed_mesh: 1` and a print that would soak (`load`
     or `calibrate`); the `dynamic_bed_mesh` module is installed, calibrated up to
     `mesh_temp` (`up_to` in its status) and knows the bed's past (`unsure`
     <= 0.02). A plain `BED_MESH_CALIBRATE_STOCK` for this print only
     ('default'), no soak, no reference points, no drift check; the cache stays
     as it was (the mesh is of a bed that has not settled). `around` in the plan: it is
     only measured around the print (`GCODE_FILE=` as for `adaptive`), whatever the size,
     since nothing outside is used or cached. Also on a bed that was warm for long or is
     cooling (ADR-065): until 2027-01-02 that gave a full mesh, so that the module could read
     from its shape how warm the bed is (ADR-054). That changed the prediction by 0.005 to
     0.008 mm in about half an hour (my bed), for 4 minutes of probing at nearly every second
     print. A mesh around a larger print often still shows enough of the shape for it.
     `dynamic_bed_mesh_warm_start: full` (default `adaptive`) brings the full mesh back for such a bed,
     because other beds were not measured. One value for all prints: it depends on the bed, not on the material. Always full with an object without outline, `small_print_adaptive_mesh: 0`, or an older module
     without `long_warm` in its status (it only follows full meshes). If the
     print reaches points that were not probed, `_K2_MESH_REACHES` measures the full mesh
     right away instead of falling back to the soak. Otherwise
     `follow_why` says why, the console too, and the print soaks as usual.
     The module can still refuse the fresh mesh. `_K2_START_STOCK` (after the
     mesh) and `_K2_FINALIZE` (Creality's start can load a profile) check its
     status `ready` (ADR-047). If not, `_K2_NO_FOLLOW` puts the plan's `instead`
     (mesh, soak, checks as without the module) back and `_K2_SOAK_BEGIN` pauses
     for the usual soak. `_K2_BEGIN` must not call `_K2_CONTINUE` through
     `_K2_SOAK_BEGIN`: Klipper refuses recursive macros. In a print already paused
     by an error and resumed it can't soak, then it only warns.
     `dynamic_bed_mesh_soak_minutes` (ADR-051, default 0) puts a fixed soak before the
     mesh, never longer than the one in `instead`. If the module then refuses the
     mesh, the tick (`_K2_SOAK.tick`) goes back to soaking for the rest of `instead`
     and `_K2_SOAK_OVER` does not resume yet; after a pressed resume it only warns.
     `_K2_BEGIN` sends `DYNAMIC_BED_MESH ENABLE= PLATE= MAX_CORRECTION=` with the setting on every print, so
     with 1 the module also follows `stock` and `adaptive` meshes (if the print
     stays in the cells probed for it, ADR-046).
   - `load`: the profile exists and is still good (a small print then skips the
     soak; before, a profile that merely existed was enough, so a small print
     whose mesh was worn or marked unstable measured a full mesh on a bed that
     never soaked, got marked unstable again and measured again on the next
     small print). Unless
     the print is small or `mesh_check_tolerance` is 0, `mesh_check` is set:
     `_K2_MESH_PROBE` (`20_bed_mesh.cfg`) probes the 9 reference points and
     `_K2_MESH_CHECK_DONE` compares them with the ones saved for the profile
     (see "Reference points" below). It loads the profile if the mean and
     every single point are within `mesh_check_tolerance`. Otherwise it
     calibrates with `PROFILE=` (replacing the cache). Each print that uses a
     cached profile counts in save_variables (`k2_mesh_uses`); after
     `mesh_max_uses` (20) `_K2_PLAN` plans `calibrate` instead, because 9
     points miss local changes.

     **Reference points** (ADR-018, 2026-12-01). The check compares `PROBE`
     with `PROBE`, not `PROBE` with the cached mesh. Until 0.7.x it probed up
     to 9 grid points of the cached profile over the print area and compared
     them with the mesh values. Two things ate the tolerance there: the noise
     of a single mesh point (~0.007 per warm mesh; two warm meshes differ by
     std 0.0097), and a systematic difference between `PROBE` and Creality's
     mesh probing per position (17x17 test 2026-10-11: RMS 0.015, up to 0.055
     at the left edge; another K2 Plus at 100 °C: fixed per point, std 0.0064,
     up to 0.015). Good caches were rejected (2 of 6 checks, 22-29 Nov), and a
     real change could hide behind the offset. `PROBE` against `PROBE` on the
     same path has no such offset: the other K2 Plus repeated its 9 points
     within 0.006 on average (max 0.0105) over three rounds.
     The points come from `[bed_mesh]` `mesh_min`/`mesh_max` (`_K2_BED`:
     min, middle and max per axis), so they fit every K2 model; the middle is
     where stock `_HOME_Z` homes. They are probed right after the soak and the
     `G28 Z` (step 5), where the stock flow would calibrate: before every full
     mesh in our flow (`calibrate`, ~2 min more, see ADR-027 below) and as the check. A check that
     fails re-measures and its probes become the new reference, so that costs
     nothing extra. `_K2_MESH_VERIFY` keeps them as save_variables
     `k2_mesh_refs[profile]` (`[x, y, z]` each) only if the mesh is cached as
     stable; a moving bed or a mesh without probes (check off) drops the old
     reference. A passed check never replaces the reference, so it can't
     creep along with the bed. Since ADR-027 (2026-12-09) every round, the
     reference and the check alike, probes each point 3 times in a row and
     keeps the median (`_K2_MESH_PROBE`, ~4 s per probe, a round ~2 min
     instead of ~40 s; the middle's 3 are also ADR-024's *before* probes). A
     failed check's round is then a valid reference as it is. Single probes
     scatter: Creality's `z_compensation` alone varies 0.010-0.033 (once
     0.045/0.050). A single-probe reference kept such an outlier for every
     later check of that cache, a failed check made the probe that failed it
     the new reference, and the first real check (2026-12-09) failed on one
     point by 0.001 with a mean of +0.001, where the old reference was ~0.03
     off the 3 new probes. In a row, not 2 more after the round: the first
     version did that, and on 7 of 9 points the 2 later probes read
     0.006-0.026 lower than the round's, growing with the time between them,
     while probes seconds apart agreed within 0.0025 raw (homing, after the
     mesh, X345/Y345 4 s later). Three full rounds would have the same gap.
     The check takes ~80 s longer than with single probes; in exchange a
     stray probe neither fails it nor ends up in a reference. Entries of profiles removed outside the stick
     (Fluidd, `BED_MESH_PROFILE REMOVE=`) are dropped whenever `k2_mesh_refs`
     or `k2_mesh_uses` is written; until then they are never read, since a
     missing profile is measured again. Probed before the mesh rather than after it:
     the reference and every later check then see the bed at the same moment
     after homing; a bed that moves during the 4.5 min of the mesh isn't
     cached anyway. No reference, or one at other coordinates (`mesh_min`/
     `mesh_max` changed): re-measure once (meshes cached by 0.7.x). Without
     `mesh_min`/`mesh_max` there are no points: `mesh_refs`/`mesh_check` stay
     off, the cache loads unchecked, `_K2_PLAN` warns. K2_HEAT_SOAK_CALIBRATE measures the
     same check `PROBE` against `PROBE` since 2026-12-02 (see "K2_HEAT_SOAK_CALIBRATE"), so
     a K2_HEAT_SOAK_CALIBRATE run is also the validation test. Open: the default
     `mesh_check_tolerance` (0.025) waits for that run's numbers.

     **No Z-offset shift, one tolerance** (2026-11-16). Until then a mesh that
     was off but "only shifted" was loaded anyway and the shift put on the
     Z-offset (`mesh_check_shape_tolerance`), and a single point could be
     allowed more than the mean (`mesh_check_point_factor`). Both are gone.
     The shift went through three rules, each with real prints:

     - *Mean* (until 2026-10-11). PLA 50 °C, middle +0.000, the other points
       −0.019 to −0.034: shifted by the mean −0.022, edges perfect, middle
       squished. Points that moved while the middle didn't are a shape change
       (the cached mesh was measured while the bed still rose: middle first,
       edges last, so its edges read high), not a shift.
     - *Middle* (to 2026-11-15), since Z is homed there. The same data shifted
       0 and loaded the mesh, edges up to 0.034 too far: gaps on 2026-10-12.
       On 2026-11-15 (all nine points +0.000 to +0.038) the middle shifted
       +0.025 and the +0.000 point printed 0.025 too far: gaps again.
     - *Smallest difference* (tried 2026-11-15, never released). No point
       ends up too far, but everything up to the spread too close, and one low
       probe pulls the whole print down.

     One number cannot correct a change of shape, and since Z is homed again
     right before the check (step 5) the bed's rise during the
     soak, which was most of what the shift corrected, no longer reaches the
     check: on 2026-11-13 it read "shifted +0.092" for a bed that had only
     risen while soaking. What is left is shape, and that is measured again
     (~4.5 min). Not covered: a print without a soak (`soak_minutes` 0) keeps
     the app's Z from before the bed heated; a rise since then now re-measures
     instead of shifting. Homing there too is the open follow-up. Shift case on hardware
     (2026-10-03): the 5-point check said -0.039, the full mesh measured right
     after was -0.037 lower over the print area with the same shape (spread of
     the difference 0.023), between sessions the reference moved by +0.05 and
     -0.04. Why the check at all: on 2026-10-02 a print right
     after a 3.5 h print loaded the mesh cached at the start of
     that print. A fresh mesh on the warm machine was 0.052 mm lower on average
     (left edge up to 0.14), and the first layer had gaps until the Z-offset
     was lowered by 0.04. Mesh-to-mesh noise on a settled bed was RMS ~0.01,
     single points up to 0.04. Small prints are skipped because they don't
     soak, so the bed is still settling, and their adaptive mesh costs about as
     much as the check. The check runs where the stock flow would calibrate
     (after homing and nozzle clean), so probe and cache share a reference.
     Every check is appended to save_variables `k2_mesh_checks` (last 10:
     file, profile, mean, max, spread, result; entries from before 2026-11-15
     hold the old shape there, and may read `shift`; since 0.8.0 also the
     points `[x, y, probed - reference]` and the soak `[really, planned]` in
     minutes, from `_K2_SOAK.waited`, which `_K2_FINISH_WAIT` sets) for
     `K2_STATUS` and `K2_REPORT`, because the console buffer is gone within
     minutes on this firmware. `K2_REPORT` prints them with the printer.cfg
     values the stick depends on, the resolved settings and K2_HEAT_SOAK_CALIBRATE's core
     numbers as one block for bug reports; without file names, since people
     paste it in public.
   - `calibrate`: no profile yet; calibrated with `PROFILE=<name>`.

   Every full calibration in our flow (`calibrate`, and the check's
   re-measure) goes through `_K2_CALIBRATE`: calibrate, probe the middle 3
   times, `_K2_MESH_VERIFY`. Stock `_HOME_Z` homes at the middle of
   `mesh_min`/`mesh_max`, which is that grid point. Creality's calibration probes the middle FIRST and spirals
   outwards (log 2026-10-07: 175/175 at 10:31:45, last corner at 10:36:05).
   *before* is the middle right after homing (settled ~0), *during* the middle
   after the mesh minus *before*: the movement while the mesh was measured.
   Since ADR-024 (2026-12-09) both are the median of 3 `PROBE`s: the reference
   round's 3 at the middle (ADR-027), and 3 after the mesh (4 probes
   more than before, roughly 15 s per fresh mesh). Before, *before* was the
   mesh's own middle and *during* one probe after it, which had two faults.
   `PROBE` reads the middle ~0.015 higher than the mesh does (see "Reference
   points"), so a settled bed showed +0.017 in 3 of 4 replayed meshes (~+0.008
   Z for nothing). And one probe's `z_compensation` (Creality's correction
   from the pressure curve, 0.015-0.033 otherwise) jumped to 0.045 on
   2026-12-09: +0.040 reported, +0.020 applied, I printed at +0.0075;
   the raw values moved +0.015. prtouch_v3's `samples` didn't help (tests
   2026-11-29/30), so these are separate probes, each from Z5 like the
   reference round. Without the
   reference round (check off, no `mesh_min`/`mesh_max`) *before* is still the
   mesh's middle (odd counts; even counts skip the check). Both within
   `mesh_stable_tolerance` (0.03): cached as usual. Otherwise the bed was still
   moving (cold or half-warm start, or the soak skipped with resume): the print
   uses the mesh, `k2_mesh_uses` gets -1 (`_K2_PLAN` then plans `calibrate`,
   `K2_STATUS` shows it). In both cases `mesh_drift_correction` (0.5) times
   *during* goes onto this print's Z-offset via `_K2.mesh_shift`: the middle
   holds none of the drift, the outer points nearly all, so half is the
   smallest worst case (only from 0.005 of drift: probe noise ~0.003, a Z
   step 0.0025; capped at the tolerance, 0.03 if the check is off,
   never below `min_z_offset`; *before* needs no correction, every point
   holds it). Applied also to a settled mesh because the bed keeps rising
   slowly (frame and chamber) and the middle is printed ~6 minutes after it
   was probed: 2026-10-07, 21 min soak, +0.0095 during the mesh, first layer
   better than with 5 min but the middle still slightly rough. Never a second full mesh (my decision 2026-10-07): waiting belongs in
   the soak, and a bed still moving after the soak won't settle in a few
   minutes. A per-point correction by probing time would be exact but needs
   writing mesh points, which no G-code command does. Why: on 2026-10-06 a
   PETG print after a 1 h pause measured a mesh reading +0.060 at the middle;
   the first layer was too close and the cached mesh made the next check fail
   (mean -0.059). Settled meshes before and after printed perfectly.

   It logs one `Plan:` line and one `ERROR:` line per rejected param.
3. **`_K2_BEGIN`**: with a soak it sets the bed target and the nozzle to the
   stock clear temperature (`custom_macro.g28_ext_temp`, 140 °C), raises
   `idle_timeout` if needed, pauses the print (`PAUSE_BASE`) and starts
   `_K2_TICK`. Without a soak it goes straight to `_K2_CONTINUE`.
4. **`_K2_TICK`** (`delayed_gcode`, every second): `heating` until the bed is
   within 1 °C of the target, then `soaking` runs until the clock time
   `_K2_SOAK.end` (`toolhead.estimated_print_time` + `soak_s`), with one line
   per minute. The soak used to count ticks instead, but a tick is only re-armed
   one second *after* the previous one finished: a soak minute measured 63 s on
   hardware, 85 s with a corner probe round, so a 15-minute soak ran about 16.2
   and the mm/min rates were computed against minutes that were too long
   (2026-11-13). `_K2_SOAK.minute` holds the next minute still to
   report or probe, so a minute whose boundary passed during a long tick is
   handled once and never twice. `_K2_SOAK_EVAL` ends the soak early by setting
   `soak_end` to 0; `soak_left` is kept up to date for the console only.
   Then `_K2_FINISH_WAIT` (stops the tick, restores `idle_timeout`, runs
   `_K2_CONTINUE`, re-saves `PAUSE_STATE`) and `RESUME_BASE`. A resume pressed
   during the wait runs `_K2_FINISH_WAIT` early (see hooks) and sets
   `_K2_SOAK.cut` (ADR-022, 2026-12-09). With the "newest measurement wins"
   rule a cut-short soak replaced the settled cache and its reference with a
   transitional state, which the next normal print threw away again (8 Dec:
   cut after ~0 min, check off by 0.069, re-measured and cached). Now a check
   that passes still loads the cache (count +1, reference untouched as
   always); otherwise `_K2_CALIBRATE` measures without `PROFILE=` (into
   'default', `soak_cut` 2), probes only the middle, 3 times before and 3
   times after it (no reference to keep; after a failed check its round's
   middle is the "before"), applies the drift part, and leaves `k2_mesh_uses`/`k2_mesh_refs`
   alone; `_K2_FINALIZE` keeps 'default' then. Only resume counts: the
   dynamic end, the timer, or a planned soak of 0 are no cut (ADR-018:
   `soak_minutes` is the user's to choose). Once the phase is
   past the wait, a tick that was still pending does nothing; if the print was
   resumed behind our back, it resets and stops.

   Two conditions have to hold before `soaking` starts, and both are *polled*
   once a second instead of waited for, so a cancel still lands within a
   second. They share one budget, `_K2_SOAK.wait_left` (10 min, set by `_K2_BEGIN`),
   with a line per minute naming what is missing; when it runs out the soak
   starts anyway with a warning, rather than holding the print indefinitely:

   - The bed is at the target and not more than 3 °C *above* it. A print at
     70 °C followed by one at 50 °C satisfied "at temperature" instantly, so
     the soak ran on a cooling bed and a mesh measured there was cached under a
     temperature it doesn't belong to, replacing a good one. The dynamic soak
     caught that through its rate, the fixed one did not (2026-11-13).
   - For a dynamic soak, the nozzle is within 2 °C of `custom_macro.g28_ext_temp`
     (140 °C), because it probes and a hotend that is still heating or cooling
     shifts the probe the way a moving bed does. This used to be an `M109` in
     the tick, which holds the gcode mutex: a nozzle coming down from 220 °C
     blocked it for up to a minute and a cancel had to wait that long, against
     the promise of ~1 s (2026-11-13). The `G28` before the first
     probe still blocks, but only for its own duration.
   **Dynamic soak** (`soak_stable_mm_per_min` > 0, `_K2_SOAK.dynamic`). On
   2026-10-07 (`K2_HEAT_SOAK_CALIBRATE`, cold start, 70 °C, 5 mm aluminium plate) the middle
   rose ~0.003 mm/min for the first 5 minutes and ~0.01 mm/min 10–20 minutes
   in, with a second quiet spell at 6-8 minutes. A short window (2 minutes
   against the 2 before) would have ended a cold soak after 3 minutes, and
   any minimum below ~9 minutes after 8. A first version therefore only
   allowed it from a warm bed (within 5 °C at `START_PRINT`); dropped because
   that rule also held back beds that really settle in minutes and misjudged a
   bed preheated just before. Now the window is 3-minute means 5 minutes apart
   (earliest end minute 7): on that curve 0.003 mm/min ran to minute 29 cold,
   a warm bed ends at 7. `K2_HEAT_SOAK_CALIBRATE` replays it on its cold-start curve from the
   tier's rate down to 0.002 and suggests the largest rate that doesn't stop
   before the bed settled (2026-10-07: good 0.0035, best 0.003), or `0` if
   none. When dynamic: on reaching the
   temperature the tick homes if Z isn't homed and waits for the nozzle at
   the stock clear temperature (a hotend still heating or cooling shifts the
   probe like a moving bed). Then every full minute of the soak
   `_K2_SOAK_PROBE` probes the bed middle (every 5th minute, from minute 0,
   also the 4 `[bed_mesh]` corners; `_K2_SOAK_REC` records each probe) and
   `_K2_SOAK_EVAL` compares the mean of the last 3 minutes with the same 3
   minutes 5 earlier, and each corner against the middle between the last
   two corner rounds (the largest of the 4 counts; the console shows their
   mean as the dome). Both at most `soak_stable_mm_per_min` per minute
   ends the soak (`soak_end` 0). Earliest end: minute 7.

   Considered and not built (2026-11-16): ending the soak at once when the
   four corners already match the shape `K2_HEAT_SOAK_CALIBRATE` measured on the settled
   bed. It would judge the shape only, not the rise of the middle, and at
   minute 0 there is no rise to judge. The dome was added on 2026-10-12: a
   bed that had cooled to 37 °C after a print and was heated back to 50 °C
   within a minute had a quiet middle (0.0018 mm/min) at minute 7, but the
   cached-mesh check right after found the edges +0.03 to +0.09 higher than
   in the mesh of the warm bed (shape 0.046), and the mesh measured instead
   caught the dome while it was still growing. Same reasoning as `K2_HEAT_SOAK_CALIBRATE`'s
   settling criterion: the shape is what the mesh must match. A corner round
   costs ~15 s. Per corner, not the corner mean: a stock bed can be bent
   like a potato chip (two opposite corners up, two down), and then the
   mean stays flat while the shape changes. Probe noise per corner rate is
   ~0.0012 mm/min (single probes, 5 minutes apart), so 0.004 is ~3x that.
   `K2_HEAT_SOAK_CALIBRATE`'s replay below still only uses the middle; the corner
   condition can only end a soak later, never earlier. So a soak of 7 minutes or less runs fixed, without probing (after the
   soak cap of 2026-10-11 a 5-minute soak with a tuned rate probed every
   minute for nothing). `K2_HEAT_SOAK_CALIBRATE` also records the bed heater power per minute, for a later
   criterion that could tell a soaked plate from a cold start (falling power
   while the plate still absorbs heat).
5. **`_K2_CONTINUE`**: phase `starting`, Creality's
   `BED_MESH_CALIBRATE_START_PRINT_STOCK` (homing, nozzle clean, mesh; its
   `BED_MESH_CALIBRATE` call follows the plan), `START_PRINT_STOCK`, then
   `_K2_FINALIZE`. Creality homes Z and cleans the nozzle there only with
   `START_PRINT.prepare` 0, and the app sets it to 1 before every print
   (`PRINT_PREPARED`), so Z would still be the one homed before the soak:
   everything the bed rose while soaking showed up in the mesh check as a
   shift, and a fresh mesh's middle read that rise instead of ~0, so
   `_K2_MESH_VERIFY` discarded it (2026-11-13 PLA
   50C: shifted +0.092). After a soak with `prepare` 1, `_K2_CONTINUE`
   therefore waits for the nozzle at `g28_ext_temp` and runs
   `NEXT_HOMEZ_NACCU` + `G28 Z` itself (Creality's precise homing, ~18 s). No
   `NOZZLE_CLEAR` (~75 s): the app cleaned the nozzle right before the soak,
   it sat at 140C since, the soak probes and the mesh check use it as is, and
   a clean heats and cools the nozzle, which shifts the probe.
   `_K2_FINALIZE`: re-loads our mesh profile if another one is active (after a
   calibration it is `default`, since Creality saves the result there too and
   leaves that one active; seen on hardware, a cached load stays active),
   applies the Z-offset (never below `min_z_offset`, the config value is
   clamped too),
   phase `printing`. Only `BED_TEMP=`/`EXTRUDER_TEMP=` numbers are forwarded
   to the stock macros, never the original params. The filament profile's
   `K2_FILAMENT_Z_OFFSET` then replaces the Z-offset once: Creality Print
   repeats the filament start G-code at every filament change, so only the
   first call per print counts (`_K2.filament_z`, cleared by `_K2_BEGIN` and
   `_K2_RESET`) and only while the G-code Z is at most 1 mm (before the first
   layer; after the stock purge line it is 0).
6. **`END_PRINT`** (stock renamed): `_K2_RESET` (stops the tick, restores
   `idle_timeout`, phase `idle`, empty plan, and sets a non-zero Z-offset back
   to 0, naming it on the console: it belonged to that print. Stock
   `START_PRINT` zeroed it at the *next* print, so until then it stayed on, was
   visible in the UI and applied to manual moves and to `K2_SCREWS_TILT`), then the stock macro. Nothing else runs here on
   purpose: see "Firmware behavior" (MCU shutdowns at the end of a print).

## K2_HEAT_SOAK_CALIBRATE

`51_heat_soak_calibrate.cfg`, data in `_K2_TUNE`, state in `_K2_CALIBRATION`. Refuses while printing, while `_K2` isn't
idle, with the bed above 35 °C (`FORCE=1`), or with `BED_TEMP` below
`default_bed_temp`: the plan looks a result up under
`max(BED_TEMP, default_bed_temp)`, so a cooler one would never be found and the
hour would be wasted (2026-11-13). Nozzle off throughout: on
2026-10-06 the nozzle temperature (49 vs 140 °C) shifted all points by
0.036 but didn't change the dome, and a cold nozzle can't ooze onto the probe.

1. `G28`, then 10x `PROBE` at the bed middle (std = probe noise), bed on.
2. `_K2_TUNE_TICK` (`delayed_gcode`, so `K2_CALIBRATE_STOP` and a starting print
   get in between): every 5 s until the bed is within 1 °C, then every minute
   `PROBE` at the middle, every 5th minute also the 4 mesh corners and the 4
   edge middles (`edges`, so the curve holds all 9 reference points for
   replaying a warm-start check, ADR-019), no re-homing. Each round is scheduled against `_K2_TUNE.start_t`
   (`toolhead.estimated_print_time` when the curve began), not 60 s after the
   last round finished, so minute *n* really is *n* minutes in: the probes
   themselves took ~3 s, a round with corners and edge middles ~27 s, which the suggested soak times
   and the mm/min rates would otherwise carry as an error (same cause as the soak above). `_K2_TUNE_EVAL`: settled when each corner against the middle
   (their mean is the dome) moves at most 0.0075 per 5 minutes, as the
   least-squares slope over the last 4 corner rounds (15 min; per corner
   since 2026-10-12, for saddle-shaped beds) and the
   whole bed rises at most 0.0025 mm/min (3-minute means of the middle, 5
   minutes apart); or `MAX_MINUTES`. Until 2026-12-09 the corner rule took
   the largest single 5-minute step against 0.01, but one round's single
   probes jump ~0.015, so noise alone kept a settled bed "moving". The
   obvious fix, the 10-minute trend against 0.01, would have stopped the
   50 °C run 4 at minute 27 in a lull, after which a corner crept another
   0.023 (~0.007 per 5 min, steady, until 40-45): every rule at 0.01 lets
   such a creep through, the step rule only caught it by its noise. The
   slope averages the noise down to ~0.45x a round's scatter (the 10-minute
   trend ~0.7x) and at 0.0075 ends run 4 at 45 and the pre-warmed run 5 at
   20, both with nothing left to move (`devtools/tune_recheck.py`). A slow rise of the whole bed (frame and
   chamber warming, ~0.002 mm/min on 2026-10-07) is harmless for a first
   layer, the shape is what the mesh must match. The first run judged the
   middle's absolute height instead and needed 41 min for a shape that was
   final after ~25. Both limits are `_K2_TUNE` variables (`settle_slope`,
   `settle_rise`); the result stores how close the run came at its end
   (`settle` = [corner slope, limit, middle rise, limit], -1 if too few rounds),
   so a run that misses by noise shows up in `K2_STATUS`/`K2_REPORT`. Replayed
   on another K2 Plus (100 °C, warped, a chamber heater cycling every ~13 min)
   the 0.0075 slope ended its runs at 55 (the step rule: never in 120) and 50
   min. A noise floor, max(0.0075, k x the scatter of the corner rounds), was
   tried and dropped: on both beds the heat-up movement itself leaked into the
   scatter estimate and raised the limit while the bed was still moving
   (`devtools/tune_noise_floor.py`, 2026-12-13).
3. `_K2_TUNE_FINAL` (blocking, ~20 min), the print start's mesh check five
   times over: `_K2_TUNE_ROUND` = `G28 Z` + `PROBE` at the 9 reference points,
   3x each in a row (same points, order and repeats as `_K2_MESH_PROBE`,
   ADR-027; each point counts with its median). Round 1, then the mesh as
   profile `k2_tune` (its middle should read ~0), then rounds 2-5. The
   middle's median of each round is also the homing repeat (`homes`). Until
   2026-12-02 it was 3 rounds against the mesh without re-homing plus 5x
   `G28 Z` at the middle; until 2026-12-09 one probe per point.
4. `_K2_TUNE_END`: bed off, `k2_tune` removed (`CXSAVE_CONFIG`), then
   `_K2_TUNE_RESULT` saves save_variables `k2_tune[<temp>]` (curve, corners,
   homes, suggestions; `k2_tune_runs` counts runs, Jinja has no date) and
   `_K2_TUNE_REPORT` prints it (`K2_STATUS` too).

Until v0.8 this was `K2_TUNE`; the old names call the new macros. The stored data
(`k2_tune`), `tune_profile`, `K2_TUNE_PROFILE` and the internal `_K2_TUNE*` macros
keep their names, so nobody has to measure again.

## K2_DYNAMIC_BED_MESH_CALIBRATE

`52_dynamic_bed_mesh_calibrate.cfg`, for the bed following module (`k2-overrides/modules/dynamic_bed_mesh.py`, called `bed_follow` until 2026-12-24,
ADR-034, `dynamic_bed_mesh: 1`). Its own macro since 2026-12-24 (ADR-048); before,
K2_TUNE measured full meshes for 45 minutes, computed its own curve from them and
then did its final part, 65 minutes in all. `_K2_CALIBRATION.state` (`50_calibrate.cfg`) is shared
(`mesh_heating`, `mesh`), so only one calibration runs at a time.

`G28`, `DYNAMIC_BED_MESH RECORD=START TARGET=`, bed on, then a full mesh
(profile `k2_tune`, removed at the end) whenever the module's status `calibrating`
says `mesh`; `wait` = it calculates in its own thread, empty = finished, `result`
says how. No homing in between, it would move the zero. The tick arms its timer
before the mesh and compares `meshes` with the module's `recorded`: a mesh that
failed ends the run with the bed off. No mesh starts that would end after the limit.

When is it enough (`judge`)? The next mesh is a bad test: it was predicted equally
well after any number of meshes (0.004-0.006 mm RMS, that is probe noise), because
little happens in 4 minutes. What counts is the prediction for a whole print start.
So after each mesh the module predicts how far every point moves from minute 5 to 60
of a cold start and compares that with the prediction without the last mesh:
enough if no point changes by more than 0.03 mm (`SURE`), from the 6th mesh on. Then
a control: calibrated without the last 2 meshes, those must be predicted from the
2nd one within 25 % of the movement or 0.012 mm RMS. On the recordings of my bed (not
evidence for other beds): 70 °C after 6 meshes (27 min), 50 °C after 6 and 7 (27 and
31 min), control off by 0.007-0.010 mm RMS. Simulated beds with time constants of 8
to 90 min passed after 6 meshes, off by at most 0.01 mm at the middle; one moving without a
pattern was refused after 42 min.

Above 70 °C at least one mesh more per 10 °C and 5 minutes more, up to 9 meshes and
60 minutes from 100 °C on (`effort`, ADR-050). The time constants don't depend on the
temperature, but the movement grows with it and the error of an early calibration
too: the three recordings scaled to 100 °C (noise unchanged, not a real measurement)
stopped after 7 meshes with the worst point off by 0.021-0.068 mm against the fit of all
12, after 9 by 0.013-0.029.

The time limit never cuts below that fewest number of meshes: with 13x13 points a mesh takes
almost 8 minutes, only 5 fit into 45, and every calibration would have failed (found on
2026-12-25 with a community recording of a stock plate, which passes with 6). An explicit
`LIMIT=` still holds.

The control replaces the comparison with a soak of `soak_minutes` (ADR-036), which
needed more meshes and failed a good calibration when a long soak was configured. A
refused run no longer removes the calibration from before.

The raw recording (`dynamic_bed_mesh_record.json`, in the report too) is kept for a
refused run as well, with `result` = why. A cancelled run or one ended by a failed mesh
keeps it from the first mesh on, but only without a calibration in use: that one's
recording stays.

A bed that moves less than 0.02 mm (`NEEDED`) in that hour is `still` (ADR-049):
`dynamic_bed_mesh.json` then holds only `still: <temp>`, a calibration from before goes to
`.old` (another bed was fitted, following it would add a movement that no longer
exists), and the status says `still_to`. `_K2_PLAN` skips the soak for it, with the
cache and its checks as usual. Only a run from cold proves that (at most 37 °C and
4 °C above the chamber): with `FORCE=1` on a settled bed the module asks for a cold
start and changes nothing. If `_K2_MESH_VERIFY` marks a mesh as measured on a moving
bed, the next print soaks again; a later run that sees the bed move removes `still`.

How far a point may be raised comes from the calibration: what it rose there plus
25 % and 0.01 mm, never more than `dynamic_bed_mesh_max_correction` (ADR-053; 0.5 mm, 0.05 to 1).
`_K2_BEGIN` sends this setting with every print (`MAX_CORRECTION=`, clamped, 0 = 0.5). Everything
that concerns prints is set in `00_user_config.cfg` only, `[dynamic_bed_mesh]` is internal
(ADR-066; `log` and paths, for troubleshooting). Until 2027-01-02 `max_correction` in a
`dynamic_bed_mesh.cfg` next to `printer.cfg` counted while the setting was 0. The module still
reads it, because Klipper refuses to start with an unknown option, but each print replaces it.
The state file keeps the value for a print continued after a power cut. The calibration file keeps the measured value, so a change needs no new calibration. Until 2026-12-24 the
limit was fixed at 0.25 mm; on the user's 70 °C calibration 63 of 81 points ran into that
unnoticed. 0.5 mm just covers the first hour of that bed scaled to 100 °C. If
points reach it, the result of the calibration says so. Too much correction
upwards only lifts the nozzle; downwards the limit stays the measured fall plus
0.02 mm, and this limit holds there too.

`checked()` refuses a calibration file with anything `build()` would not write (axes,
time constants, covered range, limits, a point that would move more than 2 mm). The
file stays as it is and the status names the reason. A new calibration goes through the
same check before it replaces a working file. At the start `klippy.log` has one line
per hook, `ok` or `NOT FOUND, firmware changed?`.

One calibration covers every bed target up to the measured one plus
`target_tolerance` (ADR-037): the model is linear in °C, so a 70 °C run also
predicts 50 °C. Checked for two cold starts and one warm start after a 50 °C run;
cooling down from a hotter bed was never measured. Above it the module holds.
On my bed (2026-12-21, not evidence for other beds) the 70 °C calibration
left 0.021-0.031 mm on three 50 °C runs where a 15 min soak left 0.035-0.087;
scaling the shares down by 10 % was not reliably better, so they stay as measured.
The run time check (ADR-036) is what catches a bed where this does not hold.

Run time check (ADR-036): every fresh mesh is compared with the last followed one
(kept in the state file, so it works across a power off). Only the change of shape
counts, a shift and a tilt are left out (homing and Z_TILT between prints, Z_TILT
leaves up to 0.05 mm). Checked when the predicted change is at least 0.01 mm RMS
over at least 9 shared points; it passes when 50-150 % of it happened (my
bed, 2026-12-21, 70 °C calibration on 50 °C runs: 67-106 % over all mesh pairs,
69-103 % with the tilt left out; worst-point ratios scattered 0.4-1.2,
too much for a check). Two misses in a row move `dynamic_bed_mesh.json` to `.old`, the
module does nothing until K2_DYNAMIC_BED_MESH_CALIBRATE measures again. Not checked while recording or
fitting a calibration.

Each plate has its own shape, so two meshes on different plates say nothing about the
calibration. `_K2_BEGIN` sends the print's `BED_TYPE` as `PLATE=`, the state file keeps it with the
mesh, and the check is left out if the two differ (no miss, none forgiven). It counts only
for the print that sent it: a mesh outside a print, or before the print named its plate, has an
unknown one. Without `BED_TYPE` both are unknown and the check runs as before. Not handled: how warm the bed is
(ADR-054) is read against the cold shape of the plate used for the calibration, its limits below hold.
How much the plate changes the bed's movement was not measured.

Only meshes taken within the time the calibration measured count (ADR-052,
`minutes` in the file; 50 for older files). The sign is how close the slow warmth
x2 is to the fast one x1: it grows with the time the bed is warm and does not
depend on the temperature; a cooling bed is beyond it too. Longer warmth is only
extrapolated. On my bed (2026-12-24, 50 °C) a cold start against a bed
after a 4 h print read 47 %: the first 45 min fit to about 5 µm, but the model
said 33 µm of dome for the warm bed and 23 µm were measured. A second such
pair would have thrown away a calibration that is right where the first layer
needs it. Such a pair is left out (klippy.log only) and changes no miss count.
So the check speaks less often: two cold starts at the same minute predict no
change either. Misses are stored as `misses`; `strikes` of the old rule is ignored.

How warm the bed is inside, read from the mesh (ADR-054): after a long print and a
pause the time is a poor guess for x2. On 2026-12-24 (12:46, second trial print) the
module took the bed for nearly warmed through, the mesh had the shape of about an
hour of heating, the last printed patches at the rear came out too close. The
calibration now keeps the shape of the cold bed (`rest`, `cold`). A fresh
mesh minus that shape, without shift and tilt, is compared with what 2 min to 10 h
of heating would give. The better the best one fits than the time does
(1 - (rms mesh / rms time)^2), the more it moves x2. Only for a bed that was warm for
longer than the calibration measured, or is cooling (the rule of ADR-052): after a cold
start the time is right, and a bed 2 C colder than at the calibration was mistaken
for a warmer one. Only fresh points count, and only if they show enough of the dome (RMS of
the shape between 29 min and 10 h of heating x root of the number of points at least
0.07 mm; a full mesh of my bed has 0.23): below that, cut-outs of the recorded
meshes were sometimes up to 0.03 mm off, above it as good as the full mesh. So a
small adaptive mesh keeps the time. This `lag` fades with the slow time constants and is kept in the state file
for a power cut. No use: a fit worse than 0.015 mm RMS (screws turned, another plate),
a bed that is not heated, a file without `rest`. It changes no point
by more than 0.03 mm in 30 min. Recorded runs over 25 min: cold starts
unchanged, warm start 13 instead of 19 and 8 instead of 12 um RMS. One bed only.
The second trial print would have got 0.008 mm more in the middle after 25 min.

Checked on the printer on 2026-12-25 (50 °C, bed on for about 4 h, fresh mesh at 20:24):
at 20:45 the module had added 0.0066 mm of dome (middle against the edge), the control
mesh at 21:01 showed 0.006. The middle had risen by 0.01 to 0.024 mm (probed without
homing again, imprecise), the correction there was 0.018. So following from a fresh
mesh was right within the accuracy of the probe, although the shape said "warm for
56 min". Probably that was no mistake: the door had been opened several times before.
One check with little movement. The 47 % above is the other case, a prediction over
hours from a cold bed.

**Installing the module** (ADR-056; `k2_macro_cache` goes the same way, see "Macro cache"). `bootstrap.sh` copies `modules/dynamic_bed_mesh.py`
and `.cfg` into Klipper's `extras` folder, only while `dynamic_bed_mesh: 1` stands
somewhere in the user's settings; nobody else gets extra Python code in Klipper. Klipper
refuses to start at a section whose module is missing, and `/usr/share` belongs to the
firmware while `printer.cfg` doesn't. So the section lies next to the module and
`k2_overrides.cfg` includes it with a wildcard (`.cf?`; a `[g]` would end Klipper's
section heading early): a firmware update that removes one removes both. The user's own
`dynamic_bed_mesh.cfg` next to `printer.cfg` is read from there, so it can't stop
Klipper either. Before copying, Klipper's own Python has to compile the module and
import numpy. If Klipper doesn't start after the first installation, the section is
taken out again; if that helps, this version is remembered in `module_failed` and not
tried again. Klipper keeps a loaded module across `FIRMWARE_RESTART`, so an update asks
for a power cycle. Switched off again, only the section goes.

**Macro cache** (`modules/k2_macro_cache.py`, only with `macro_cache: on`). Klipper compiles
every macro with Jinja2 at each start. Measured on 2026-12-28 from the logs of 56 starts:
loading the config took 3 s without our macros and 22-25 s with them, in step with the
compile time of the macros on a PC (the printer is about 35 times slower). The module
replaces `compile` on Klipper's one Jinja environment and returns the code object from
`/mnt/UDISK/.k2-overrides/macro_cache.bin`, found by the SHA-256 of the macro's text, so
a changed macro never gets old code. Its section is the first include in
`k2_overrides.cfg`: Creality's macros are loaded before it and are never touched. At
`klippy:ready` compiling is handed back and the file is written if anything changed, by a
thread. The file names what it was made with: Python, the environment's settings and the SHA-256
of every file of Jinja2, of Klipper's `gcode_macro.py` and of the files the environment's
classes, filters, tests and globals come from (Jinja2 runs filters on constants while compiling). A checksum
finds accidental damage before `marshal` sees it (it could crash Python), it is no
protection against a file made on purpose. If another module replaced `compile` before
ours, the cache stays off; one that did so after ours keeps its own. Whatever is wrong with it, the macros are compiled as usual. Jinja's own
`bytecode_cache` doesn't help: it only works with template loaders, Klipper uses
`from_string`. klippy.log says how many macros came from the cache and the seconds.

**Saving settings** (`modules/k2_config.py`, always installed, #22): `K2_SET` and `K2_SAVE`.
Macros can't write files. How a file is changed is in `scripts/user_config.py`, which the
bootstrap also copies to `extras/k2_user_config.py`: one set of rules for checking,
translating and changing.

- `K2_SET` keeps a list of changes and enters all of them into the content of the files, in
  memory. The macros get what a restart with these files would give them, so there is
  no second set of rules for what wins.
- A change goes into the notation the file already uses for that setting: the line under the matching
  heading, a new line or heading, or the `variable_` value. The copy Klipper reads only
  gets `variable_`. Afterwards the new content is translated: if one of the changed settings
  doesn't have its value or anything else differs, nothing is written.
- `K2_SAVE` writes the printer's copy, then the stick's file. If the printer's copy was the
  translation of the stick's file before, it is afterwards too, so the next bootstrap
  finds no difference and doesn't restart Klipper. Otherwise (edited on the stick, not
  applied yet) both are changed on their own.
- Stick out (only if there ever was one: `.k2-overrides/stick_used`) or not writable: `unsaved_settings.json` holds each change with the value
  before it. The bootstrap (`user_config.py --carry`) enters it on the stick only if the
  stick still has that old value; another one is the user's newer edit and stays.
- The display's Z-offset is `homing_origin.z`. It counts as set by the user if it differs from
  what our print start applied (plan or `K2_FILAMENT_Z_OFFSET`, plus `mesh_shift`, not below
  `min_z_offset`); `mesh_shift` is taken off, it belongs to that one mesh. `_K2_RESET`
  clears the offset at the end of a print, so `_K2_KEEP_Z_OFFSET` remembers it just before.
- A Z-offset by `K2_SET` reaches the running print (ADR-063) if its entry is the one that
  decides for the plan's material, profile and plate: `plan.z_offset` changes, and in phase
  `printing` `SET_GCODE_OFFSET ... MOVE=1` follows (without `MOVE` it would wait for the next Z
  move). With the G-code mutex held, so no macro is working with the old plan. Not while
  paused: `RESUME` restores the G-code state from before the pause, offset included.
- Display or `K2_SET`, the last one counts. Nothing reports a turn on the display, so
  `K2_SET` notes the offset it finds. If it is still the same at `K2_SAVE`, the display was first.
- Files are only touched in one background thread, in the order of the commands: a slow
  stick must not stop Klipper's own thread during a print.

**`DYNAMIC_BED_MESH REPORT=1`** (ADR-056, called by `K2_REPORT`) writes
`dynamic_bed_mesh_report.json`: model, firmware, version, calibration with its raw
meshes, collected meshes, status. Every value is picked by name and the state file is
left out, since it holds the name of the printed file. Nothing is sent: users attach
the file themselves. Not during a print, and in a thread.

Tried and dropped: the chamber sensor as input (2026-12-26, recordings of my
bed only). Alone or as the slow part it was as good as the model on the warm start of
2026-12-20 (0.010 mm RMS each, 70 °C calibration), but worse on three meshes after hours
of heating (shape only: 0.018-0.030 alone, 0.010-0.021 as the slow part, the model
0.007-0.014). The chamber keeps warming as well, so it doesn't show when the bed
settles, and at about 0.03 mm per °C in the middle an open lid would move the mesh.

Similar projects: [VGB](https://github.com/Deutherius/VGB) also gives every point its
own share per °C, [FDC](https://github.com/JiMcNulty/FDC) a curve per point. Both
follow a temperature sensor on the frame and load ready-made meshes, one per 0.1 °C. Those
are only valid for the plate they were measured with. The module moves a fresh mesh
instead, so it needs no stored heights. VGB's author found that on that printer mostly
the gantry bends and that cooling down is predicted worse than heating up.

Collected meshes (ADR-055): a calibration of 30 to 50 minutes shows the first hour
well, but not where the bed ends up: cut to 27-51 min, the user's recording gave a
rise of 0.11-0.12 mm by minute 35, but 0.16-0.31 mm after 10 h. Only a bed that was
warm for long can show that. So every complete mesh is kept in
`dynamic_bed_mesh_meshes.json` with the bed temperatures of the day before it (the
last 30, written by a thread 15 s later, so a grid Creality replaces is not kept).
Nothing uses them yet. They show the shape only: every print homes again. Since
ADR-065 a dynamic mesh is rarely a complete one without `dynamic_bed_mesh_warm_start: full`, so few are added.

Probe times: the module wraps `probe._probe` (Klipper's `probe.py`, the one
function every probe goes through, also Creality's own mesh) and notes time and
position; it does not read console text. Probes more than 60 s apart start a new
run; a fresh grid from `set_mesh` uses the run just before it (its last probe at
most 60 s before the grid) once, so a profile loaded after it is not taken for
fresh. An empty mesh keeps the probes: Creality's own mesh ("Print Calibration"
in the app, "Region Levelling" in the compiled `prtouch_v3_wrapper`) loads the
`default` profile with its own `BED_MESH_PROFILE`, probes column by column and
set the module's state to "no mesh" in between. On 2026-12-22 the module, which
then read the console's "probe at" lines and threw them away on an empty mesh,
matched none of the 81 points of such a mesh and did nothing. Without `_probe`
(a firmware that renames it) the module says so and follows nothing.
On 2026-12-23 the hook matched 81 of 81, but Creality set a second grid 80 ms
after the first (after `[BED_MESH_FALL_COMP]`) and the module dropped it as not
fresh. A grid within 5 s of a probed one, without probing in between and not
from a profile load, now replaces it with the same probe times; the run time
check is not made against the replaced grid and the calibration records only
the first.

A mesh for one print (ADR-046): with `GCODE_FILE=` ("Print Calibration", our
`adaptive`) Creality keeps the 9x9 grid and probes only a closed block of points
around the objects plus some at the front left; the others most likely keep the
values of `default`. On 2026-12-24 that was 22 of 81, X 90-260 Y 132.5-217.5 for an
object at X 94-256 Y 142-208, probed before the print started. The module used to
want half of the points and did nothing. Now such a mesh is followed if every cell
an object's outline (`exclude_object`) lies in has fresh corners. The outlines are
only known once the print runs, so until then it waits. Without outlines, or with an
object outside, it does nothing. A skirt or brim is not in the outlines. The old
points get the same correction as if they were fresh: it is smooth over the bed, so
there is no step at the border, and nothing is printed there. The run time check
compares only points that were fresh in both meshes, the state file says which
(`fresh`), and a calibration still records only meshes with at least half of the points.

The bed's past (state file) is restored at the first timer tick with a real
bed reading, not at `klippy:ready`: at ready the bed heater often still says
0.0 °C (after a power on and after most Klipper restarts; the restart test of
2026-12-22 restored a 2 min gap, too short to show it). On 2026-12-23 the
module restored a night with 0 °C, its slow warmth sat near 0 °C for hours, and
the coverage check refused the next mesh ("the bed comes from 7 to 40 C").
Until the reading comes the status says "waiting for the bed temperature" and a
mesh is not followed.

A K2's unheated bed sensor swings by up to 1.6 °C around the true value (logs of
2026-12-20 to 23, irregular, often about 45 s). A single reading is off by up to
1.6 °C, an average over 1 min by 1.3, over 5 min by 0.5 (95 %: 0.3). With one
reading at the save and one at the start the past stayed "unknown" even after a
night. The module therefore saves an average, and for up to 5 min after the
start (until the bed is heated or probed) works the past out again from the
state file and the average so far, with the error of that average added to both
ends. The state file is not written in that time; so it also survives a clock
that is set late (no battery). "Unknown" is half the distance between the two
ends, because the correction uses their middle.

After 6 h or more without heating the first reading is enough: bed and chamber
are then equally warm, and their sensors differ by a fixed amount (this K2: bed
0.8 to 1.2 °C lower on five starts). The module learns that difference at the
first such start and then takes the bed's temperature from the steady chamber
sensor, unless the bed's own reading contradicts it (heated chamber).

In between the bed is still warmer than the chamber. That lead fades evenly
(measured time constant 33 to 41 min), and the chamber sensor hardly swings
(at most 0.4 °C around its 5 min average, the bed's more than 1.5 °C). The
module learns the time constant once, while a bed cools after heating with the
power on (first value when half the lead is left, better one at a quarter), and
allows 25 % less to 35 % more. After a start it works out the bed's temperature
from the chamber sensor, the learnt difference and the lead that is left; the
bed's own reading only has to agree. Until both numbers are learnt the average
above is used.

The limit for "unknown" is 0.02 mm (0.01 until 2026-12-23): a worst case, with
0.01 a break of one to three hours needed minutes of readings.

Replayed on those logs with 108 power cuts of 5 to 110 min on an unheated bed,
with both numbers learnt: all known at the first reading, the warmth at most
0.011 mm off (against the model's own warmth from the whole log, not against
meshes). In a simulation up to 5 h off are known at once too, except when the
power goes off within about 5 min after a print at 60 to 70 °C (10 min for a
bed that cools slower) and comes back one to three hours later: up to 3 min. While
the past is unknown a print soaks as before; nothing waits for the module.

Power cut during a print: Creality continues in `gcode_move`'s
`cmd_CX_RESTORE_GCODE_STATE` (heats, homes X and Y, finds Z at its lower end
stops with `ZDOWN`, loads the profile `default`, goes on at the saved place of
the file; START_PRINT does not run). A loaded profile is not followed, so the
correction would be gone in the middle of the print, and `default` can be an
older mesh. While a followed print runs the state file therefore also holds its
file name, probed mesh, the warmth at each probe and the last correction. The
module wraps that function: a mesh loaded inside it is replaced by the saved
one if file and grid fit, first with the last correction, then following. If the
past is unknown after a long cut the last correction stays until it is known.
Another print, or a mesh loaded while printing, forgets the saved one. Checked
in the simulation only (code read from firmware 1.1.8.0). How exactly `ZDOWN`
finds the old Z again is Creality's part, the module can't correct it.

Resources: a step takes well under 1 ms on a PC, a mesh update 0.6 ms (every
10 s at most, and only when a point changes by 0.002 mm). The state file (about
10 KB, one file, replaced as a whole and synced, by a thread) is written every
minute while the bed is heated, else every 10 min. The minute log is off unless
`log: True`, and starts over at 200 KB. An error puts the probed mesh back, but
during a print the last correction stays until the print is over (ADR-047): a
jump back would push the nozzle up to 0.5 mm into the print. For the same reason
the height changes by at most 0.01 mm per update (10 s) during a print, also when
following is switched on or off. A bed at temperature moves far slower.
After three errors the module stops until the next start, and on a firmware it does not
know it does not start at all. No error of its timer or hooks reaches Klipper.

Without a usable state file the bed counts as settled only when bed and chamber
have both been steady for 30 min (10 min averages within 0.2 °C) and are within
2 °C. "Not warmer than the chamber" alone was tried and is wrong: on 2026-12-21,
75 min after a 50 °C bed, bed and chamber were both at 29 °C and the slow part of
the bed still made 0.05 mm.

An error inside step 3 or 4 used to leave `state` at `final` for good: `K2_HEAT_SOAK_CALIBRATE`
refused, `K2_CALIBRATE_STOP` said "not running", and only a Klipper restart helped,
with the bed still hot. `K2_CALIBRATE_STOP` is therefore accepted in `final` too and
then runs the usual abort. It can only get the gcode mutex once that blocking
part is over, so in `final` it always means the part died (2026-11-13). Since
2026-12-26 the run ends itself as well: `_K2_TUNE_TICK` arms its timer before every
probe round, and a next tick that finds `probing` still 1 or `state` at `final` reports
the error and switches the bed off. Before that, a failed probe left the bed heating
until someone ran `K2_CALIBRATE_STOP`. Both calibrations set `state` only after homing
and the first probes, so an error there blocks nothing.

Suggestions come in two tiers, rounded up to 0.005. The soak ends when each
corner against the middle stays within *band* of its final value and the whole bed rises at most
*rate* (3-minute means, 5 minutes apart). Each corner round is averaged with
its neighbours 5 minutes before and after (the last one with the one before)
since 2026-12-09, for the same noise as above: *good* 0.02 / 0.004 mm/min with
looser tolerances (cache used more often), *best* 0.01 / 0.003 with
tolerances close to what was measured. Older saved results without tiers
became *best* through data migration 1 (see "Stick, bootstrap and boot").
- `mesh_stable_tolerance`: max(0.03 / 0.02, 3x / 2x (worst |middle| of the
  homing repeats and the mesh middle + noise)).
- Check points (since 2026-12-02): rounds 2-5 against round 1, `PROBE`
  against `PROBE` after `G28 Z`, as the print's check (ADR-018). A point that
  reads differently from the mesh cancels, so the former "systematic" handling
  is gone; results saved before still carry `systematic` and the report still
  shows it. Saved as `check_ref: 'probe'`, `checks` = raw `[round, x, y, z]`
  (3 per point and round since 2026-12-09), `check_scatter` = [worst round
  mean, worst point], both from the medians. History of the
  systematic points against the mesh: 2026-10-07: X5/Y5 read
  -0.021 in every round against the mesh (mesh probing there -0.165, `PROBE`
  ~-0.19); a whole-bed check over that corner re-measures because of it.
  2026-10-11 at 50 °C: X5/Y5 -0.037, X5/Y175 -0.018, X5/Y345 +0.027 (the
  left edge tilts along Y), right side within 0.01. With the spring steel
  sheet turned by 180° the pattern stayed at the same printer position, so
  it belongs to the printer (bed, gantry or how Creality's mesh probes vs.
  `PROBE`), not to the sheet; not solved.
- Measured curves (5 mm aluminium plate, no standoffs): 70 °C dome 0.142,
  settled ~25 min (good soak 21); 50 °C dome 0.064, the bed mostly rises as a
  whole (middle +0.14), settled 27 min (good soak 15). 5 minutes of soak
  still gave good PLA first layers at 50 °C, which is why `soak_minutes` caps
  the tuned soak (see "Settings resolution").
- `mesh_check_tolerance`: max(0.015 / 0.01, 2x / 1.5x the worst check mean +
  2x noise, 1.5x / 1.2x the worst single point). The minimums were 0.02 /
  0.015 while the checks compared `PROBE` with the mesh (before 2026-12-02).
  Results saved before 2026-11-16 also hold a `mesh_check_shape_tolerance`,
  which is ignored.
- `soak_stable_mm_per_min`: the largest rate that doesn't end the dynamic soak
  too early on this curve, or `0` (see "Dynamic soak").

## K2_SCREWS_TILT

`60_screws.cfg`, the procedure used by hand on 2026-10-11 to level the plate
again after the standoff test. Refuses while printing, while `_K2` isn't idle
or while `K2_HEAT_SOAK_CALIBRATE` runs. `G28` if not homed, `Z_TILT_ADJUST` if `[z_tilt]` is
configured (before it, up to 1 mm of left/right tilt that the two Z motors
correct anyway would end up in the advice), `G28 Z`, then `PROBE` at the mesh
middle, each screw point (`screw_positions`, default the `[bed_mesh]` corners,
so K2/K2 Pro beds work too) and the middle again. `_K2_SCREWS_REPORT` (a
separate macro: it renders after the probes) takes each corner minus the mean
of all corners; minutes = |d| / pitch * 60 (`screw_pitch` resolved per screw
before probing: a number, a list in the order back left, back right, front
left, front right as seen from the front, or a dict by screw name, so a plate
with M3 knobs around one M4 fixed point gets right minutes; a screw without a
pitch, or with one not above 0 and at most 10, stops the run before it moves), direction from
`screw_loosen_raises`, printed as CW/CCW seen from below (right-hand thread:
tightening a knob under the bed is clockwise from there; the user once turned
mirror-inverted thinking from above) plus the word. The first version took the
middle as reference: on a warm bed (dome ~0.09) it told to loosen three knobs,
and raising every corner lifts the middle too, so it would have asked forever.
The middle (mean of both middle probes) now only gives a dome note. A bed
cooling down (heater off, above 30 °C) or below its target gets a note too:
two runs on a bed cooling from ~45 to 39 °C after a restart read the dome
growing (0.088 -> 0.096, the edges cool and drop first) and back right +0.06
to +0.07 where it read +0.033 cold. The middle moving by more than half the tolerance
between first and last probe gets a note (bed still warming or cooling).
Measured on the K2 Plus with the IDE plate (M4 knobs): one turn moved the
plate 0.68 mm (0.0113 mm per minute, the pitch); right after a reversal 12
minutes moved a corner only 0.035 (backlash), hence the note. Repeated probes
per corner scattered 0.004-0.012 (middle 0.007), so a tolerance of 0.03 is
well above the noise.

Popups (`K2_SCREWS_TILT`, `K2_STATUS`): Klipper's `action:prompt_*`
lines, which Fluidd (1.30 on this printer) and Mainsail show as a dialog.
There is no `[respond]` module, but `action_respond_info` emits the same
`// action:...` lines. They go out while a macro renders, so the macro that
opens a popup must be called after whatever it reports (`_K2_STATUS_REPORT`
opens it, each `_K2_TUNE_REPORT POPUP=1` adds its lines, `_K2_PROMPT_SHOW`
adds Close and shows it). Close runs `_K2_PROMPT_CLOSE` (`action:prompt_end`).

## K2_MAINTENANCE

`70_maintenance.cfg` (ADR-030, #12). Creality's maintenance menu only reminds
to lubricate (`MAINTENANCE_ITEM_PARAM`, 500 h) and moves nothing. The moves
are the ones the user ran by hand on 2026-12-14 after a squeak during
`K2_HEAT_SOAK_CALIBRATE`, a week after cleaning and greasing: bed down (Z 350), 5 laps around
5..345 at F6000, both diagonals, head to the middle, 3x Z 5 <-> 350 at F600,
about 5 minutes. The macro takes the limits from `toolhead.axis_minimum/maximum`
(XY 5 mm inside the larger of 0 and the minimum, Z top 10 mm below the maximum
like Creality's `zmax_safe_pox_diff`), so on the K2 Plus it runs 5..347.5 /
5..347 and Z 5..350, and a K2 Pro gets its own travel. Refuses like
`K2_SCREWS_TILT` (print, `_K2` not idle, `K2_HEAT_SOAK_CALIBRATE` state not idle); no state of
its own: the macro holds the G-code queue until it is done. `G28` only if not
homed. The moves run inside `SAVE_GCODE_STATE`/`RESTORE_GCODE_STATE` (G90).
The end message is a separate macro so it renders after `M400`.

## Hooks into the stock macros

| Hook | How | Why there |
|---|---|---|
| `START_PRINT` | section renamed (migration 1) | entry point |
| `BED_MESH_CALIBRATE` | `rename_existing` (real built-in) | follows the plan only in phase `starting` **and** while `print_stats` says a print is running or paused; a manual `G29` or the app's calibration always calibrates normally, and so does leveling from the display after a print died with the phase left behind (2026-11-13) |
| `BED_MESH_CALIBRATE_START_PRINT` | renamed (migration 1) | older firmware's app calls it for "Print Calibration" (before `START_PRINT`); sets phase `app_mesh`, runs stock, so `START_PRINT` skips its mesh step. Current firmware uses `G29` instead, detected via `_K2_JOB.fresh_mesh` (see Firmware behavior) |
| `END_PRINT` | renamed (migration 1) | stock `CANCEL_PRINT` calls it first, so it also sees a cancel |
| `PRINT_PREPARE_CLEAR` | renamed (migration 1) | `END_PRINT_STOCK`, `MOTOR_CANCEL_PRINT` (bypasses `END_PRINT`; probably Creality's cancel on motor/collision errors) and `START_PRINT_STOCK` call it; outside phase `starting` it means the print ended or was aborted → `_K2_RESET`. Safety net for every abort path that skips `END_PRINT`: an armed soak timer would otherwise later run the whole start sequence on an idle printer |
| `RESUME_EXTERNAL_PROCESS` | renamed (migration 1) | stock `RESUME` (touchscreen, slicer, Moonraker) runs it before `RESUME_BASE`. During the soak wait it runs `_K2_FINISH_WAIT` (start sequence) instead of the stock part, so `RESUME_BASE` then continues a fully started print: resume = skip the rest of the soak. While our print runs unpaused (resume pressed during the start sequence, queued behind it) it skips the stock part, which would otherwise extrude ~80 mm. Phase `starting` **and still paused** means the start sequence died on an error inside the tick (Klipper only aborts that script, see below): resume then runs `_K2_FINISH_WAIT` again, i.e. one more attempt, and says so. Before, that case fell through to the stock part and `RESUME_BASE`, so the file printed on without the rest of the sequence and without the Z-offset (2026-11-13). A repeated failure leaves the print paused again, so the user can retry or cancel. Otherwise stock. An earlier version raised an error to block the resume: the touchscreen and the slicer then showed a spinner with no controls until the soak ended, since they wait for `RESUME_BASE`'s confirmation (`key602`) |
| `PRINT_TEMP_SET` | renamed (migration 1) | the app calls it only while preparing a print job, before its own calibration; sets `_K2_JOB.prepared` so that calibration marks a fresh mesh (see Firmware behavior) |

`CANCEL_PRINT` and `RESUME` can't be hooked themselves: see
[`rename_existing` and renamed sections](#rename_existing-and-renamed-sections).

`[virtual_sdcard] on_error_gcode` is empty on this printer (queried), so after
an error in a print Klipper calls neither `CANCEL_PRINT` nor `END_PRINT`, and
`PRINT_PREPARE_CLEAR` deliberately doesn't reset in phase `starting`. The phase
could therefore stay at `heating`, `soaking`, `starting` or `printing` with no
print running, and `K2_HEAT_SOAK_CALIBRATE`, `K2_SCREWS_TILT` and `APPLY_MATERIAL_Z_OFFSET`
refused until a Klipper restart. Each of them now compares the phase with
`print_stats` and, when it is left over, calls `_K2_PHASE_SYNC` (`00_state.cfg`)
instead of refusing: one warning, then `_K2_RESET`. They test the condition
themselves because a macro's own render can't see a reset it triggers (2026-11-13).

## Settings resolution

**The user file.** Klipper only `literal_eval`s a `variable_` value, so
`{'best'}` (a set) loaded fine and then every status reply holding
`USER_CONFIG` failed to encode: Fluidd lost temperatures, macros and limits
(seen on a user's printer, 2026-11-29). `user_config.py` therefore parses the
file like Klipper's `configfile.py` and requires every `variable_` value to
survive `json.dumps` too. A UTF-8 byte order mark is dropped from what gets
installed, UTF-16 is rejected, and the answer is written as bytes: a crash
while printing it counted as "not checked" and installed the broken file. It checks syntax and data types, not whether a value
makes sense (`_K2_PLAN` reports that).

**`[k2_settings ...]` headings** (2026-11-29) are the second notation, without
braces and quotes: `[k2_settings <material|default>[ with profile <profile>][ on <plate>]]` with
`name: number` lines. Klipper can't read them, so they exist only on the stick
and need the bootstrap (no manual installation). A Klipper Python module that
reads such sections was rejected: a firmware update can remove it, and a
missing module stops Klipper. The bootstrap translates them into
`USER_CONFIG` maps, appended as variables, so the macros know only one
notation. Precedence per setting: (material + profile, see below) material on
plate > material > the same for the base material (below) > default on plate >
default > `00_defaults.cfg`; every user value beats every shipped one,
so `soak_minutes` under `default` also replaces the shipped ABS value. A
setting that is also a `variable_` in the same file is merged slot by slot
(the shipped default drops out, as for any `variable_`); the same slot twice is
an error. The map is written out in full (every material and plate named), since
it merges both layers: a user's `default on <plate>` beats the shipped ABS value
too, so ABS has to name that plate.
`custom/00_user_config.cfg` is regenerated from the parsed file when it has
headings (comments are lost there), else copied byte for byte.

**The list of settings** (v0.9.0) is `_K2_SETTINGS.schema` in `00_defaults.cfg`,
next to the defaults: per setting `per_material` (resolved by `_K2_PLAN`,
allowed under any `[k2_settings ...]` heading and as `K2_<NAME>=`),
`off_at_zero` (a 0 stays even where `K2_HEAT_SOAK_CALIBRATE` suggests a value) or `choices`
(one value for all prints, `[k2_settings default]` only); a setting with
neither is advanced notation only (`screw_*`). `_K2_PLAN` and `user_config.py`
(`Schema`, from the defaults file the bootstrap passes anyway) both read it;
before, each kept its own copy of the names and `_K2_PLAN` its own
`off_at_zero`. A new setting: an entry there, its default in `USER_CONFIG`, a
`=== name ===` block in `00_user_config.advanced.example` and a mention in
`docs/configuration.md` or `docs/tuning.md`; the local
`devtools/check_settings.py` reports what is missing.

**Filament profiles** (ADR-025/026, 2026-12-08/09). `MATERIAL=` is only the
filament type, so two PETGs could only differ through `K2_FILAMENT_Z_OFFSET` in
the slicer profile, and only in Z. The first version keyed on Creality Print's
`filament_ids`, but a copied or renamed filament profile stores no ID of its
own and inherits its parent's (checked in G-code footers: a copy of Generic PLA
sends `00001` like Generic PLA itself), so most self-made profiles shared one
ID. The key is now the profile name, `FILAMENT_PROFILE="{filament_settings_id[initial_tool]}"`
(checked in Creality Print: `"Hyper PETG @Creality K2 Plus 0.4 nozzle"`).
`_K2_PLAN` cuts it at `@` (printer and nozzle, so one entry covers every
nozzle) and drops a trailing `(<project>.3mf)`, which Creality Print appends
to a profile changed inside a project (no space before it, so the cut comes
first, then the character check). Names keep their spelling for the console and
compare in any case. A profile is a third key, inside its material: there a
number is a plate and a dict a profile with its own plates and `'default'`.
That keeps every existing file valid and needs no new top level. Profiles never
stand alone, so `FILAMENT_PROFILE=` without `MATERIAL=` is reported and
ignored, and a profile under `'default'` is rejected. The profile beats the
plate (my decision): material + profile on plate > material + profile >
material on plate > material > default on plate > default. `user_config.py`
rejects the shapes `_K2_PLAN` would skip silently (a profile under
`'default'`, nested deeper, or with characters the slicer line can't carry),
upper-cases profile names and cuts them at `@` (a name pasted from the slicer
works), and writes every profile as a dict, since a number in a material reads
as a plate. Simple notation: `[k2_settings <material> with profile <profile>[
on <plate>]]`; the plate follows the *last* ` on `, since a profile name may
hold one and a plate name doesn't. A profile name can't be told from a plate or
material name by its shape, so unlike the IDs there is no check for a profile on
the top level or without braces. `K2_*` params have profile variants: see
below.

**Base material** (ADR-032, 2026-12-19). PLA-CF, PETG-CF or ABS-GF used to fall
back to `default`: ABS-GF soaked 15 minutes where ABS got 35, and a Z-offset set
for PLA didn't reach PLA-CF. What a material doesn't set itself now comes from
the part before its first `-`, plates and profiles included, and only then from
`default`. It is a rule, not a list of variants (my decision): every variant
among the 49 filament types in Creality Print's profiles is written that way, and
a new one needs no update. A base nobody configured (`S-PAHT` → `S`) falls through
to `default`. The material's own values come first as a whole, even a plain
`[k2_settings PLA-CF]` before `[k2_settings PLA with profile eSUN PLA-CF]`, so
only settings that came from `default` before have changed. The base's profiles
count because the slicer sends some fiber-filled profiles as the plain type and
others as the variant. `K2_*` params don't fall back: they beat the config, so
`K2_Z_OFFSET_PLA` would override an explicit `[k2_settings PLA-CF]`. Such a
value has the source `from PLA` (`Plan:` and `Z-offset` lines, `K2_STATUS`,
`K2_REPORT`), except where `user_config.py` had to write it into the variant's
own map.

`USER_CONFIG` is defined twice: `00_defaults.cfg` with every setting, then
the user's `00_user_config.cfg`. Klipper merges same-named sections key by key
(later file wins), so the user file overrides whole settings, never parts of
one. It is git-ignored and not part of a release, so an update can't
overwrite it.

For every setting in `USER_CONFIG`:
`[MATERIAL][profile][BED_TYPE]` → `[MATERIAL][profile]['default']` →
`[MATERIAL][BED_TYPE]` → `[MATERIAL]['default']` → the same four for the base
material → top-level `'default'` (→ `[BED_TYPE]` / `['default']` inside it, if it
is a dict). `_K2_PLAN` collects every value that applies, least specific first,
and takes the last one. Up to 0.8.0 a material's per-plate dict without its own
`'default'` fell back to the top-level `'default'` as a whole and became `0` if
that was a dict too; now that dict's value for the plate counts. A per-plate
top-level `'default'` still needs its own `'default'`
([configuration.md](configuration.md) asks for it): plates it doesn't list get `0` otherwise.

Then, if `tune_profile` (one string for all prints: off | good | best; I
chose a single switch over per-material values; `K2_TUNE_PROFILE=` on the
`START_PRINT` line overrides it, the only `K2_*` param that takes a word) is on and save_variables `k2_tune` has a result for the print's mesh
temperature (`max(BED_TEMP, default_bed_temp)`, exact match: the bed behaves
too differently between 50 and 70 °C to borrow), that tier's values replace
`soak_minutes` (see below), `mesh_stable_*`, `soak_stable_mm_per_min` and `mesh_check_tolerance`
(source `K2_HEAT_SOAK_CALIBRATE <tier> <temp>C`). Exception (my decision 2026-10-11, after
`K2_HEAT_SOAK_CALIBRATE` 50 °C suggested 15 min where 5 gave good PLA first layers):
`soak_minutes` from the config is a cap, the tuned soak only applies if it is
shorter; otherwise the source reads `config, K2_HEAT_SOAK_CALIBRATE <tier> <temp>C suggests
<n>` (`Plan:` line, `K2_STATUS`; `from PETG, …` for PETG-CF). A `K2_SOAK_MINUTES=` param still sets it
outright. Second exception: `mesh_check_tolerance` and
`mesh_stable_tolerance` set to 0 in the config stay 0, since 0 means "don't
check" and their default is not 0, so a 0 can only be deliberate; the source
then reads `config (0, off), K2_HEAT_SOAK_CALIBRATE … suggests <n>`.
Third exception: a result with `reached: False` (stopped at `MAX_MINUTES`)
supplies no `soak_minutes` and no `soak_stable_mm_per_min`. Both are computed
against the last measured value, which is not the settled one there; a run with
`MAX_MINUTES=10` cut the ABS soak from 35 to 10 minutes. The source reads
`config, K2_HEAT_SOAK_CALIBRATE <tier> <temp>C did not settle`. A warm start
with `FORCE=1` is not covered: it saves `reached: True`.
Before, `tune_profile` switched a check the user had turned off back on (2026-11-13). `soak_stable_mm_per_min` is not in that group: its default
*is* 0, so a config 0 can't be told from an unset value. Results saved before
the tiers existed
count as *best*. A missing result or an unknown value gets a console line and
the config values; a missing temperature at a real print is also added to
save_variables `k2_tune_missing` (`K2_STATUS` lists it, `K2_HEAT_SOAK_CALIBRATE` for that
temperature removes it).

Then the `K2_*` params from the `START_PRINT` line win, most specific last:
`K2_<NAME>` < `K2_<NAME>_<M>` < `K2_<NAME>_<M>_<B>` < `K2_<NAME>_<M>_<P>` <
`K2_<NAME>_<M>_<P>_<B>` (ADR-026: the profile beats the plate; `<M>`/`<P>`/`<B>`
upper case, spaces and `-` → `_`). A variant for another material (the base
material too, see above), profile or
plate is skipped without a message, since one slicer line serves every filament. `..._DEFAULT` names are rejected on purpose (use the
material-wide name). Values: at most one leading `-` and one `.`, digits
otherwise. `MATERIAL`/`FILAMENT_PROFILE` (after the cut)/`BED_TYPE`: letters, digits and ` _.+-` only, since they
end up in G-code lines and the stored plan. The `Plan:`/`Z-offset` lines name
the winning `K2_*` param, so a typo in the material or plate part shows up as a
missing "(K2_...)".

## Klipper and firmware facts

Each of these cost at least one failed attempt on the printer; the sources
checked are Creality's [K2_Series_Klipper](https://github.com/CrealityOfficial/K2_Series_Klipper)
(V1.1.3.13; the installed firmware is newer, some modules are closed source).

### Cancelling needs a paused print, not a waiting macro

Klipper holds one gcode mutex for a whole file line including every nested
macro, and `G4`/`M190`/`TEMPERATURE_WAIT` inside it don't release it
(`gcode.py`, `reactor.py`, `virtual_sdcard.py`). A `CANCEL_PRINT` just queued
behind a blocking soak until it was over. A `delayed_gcode` callback takes the
mutex only while it runs, so a cancel lands between two ticks; heating the bed
inside the ticks makes even the heat-up cancellable. The only true bypass is
`M112`, an emergency stop.

### Where the pause may happen

Creality's `BED_MESH_CALIBRATE_START_PRINT` unconditionally runs `G0 Z10` and
`CXSAVE_CONFIG` right after its `BED_MESH_CALIBRATE` line. Pausing from inside
it would run those against an unfinished mesh, so the pause sits in our
`START_PRINT`, before Creality's macro is called at all.

### `RESUME_BASE` restores the state from before the pause

`PAUSE_BASE` runs `SAVE_GCODE_STATE NAME=PAUSE_STATE`, `RESUME_BASE` runs
`RESTORE_GCODE_STATE NAME=PAUSE_STATE MOVE=1` (`pause_resume.py`): offsets and
position from *before* the start sequence. `_K2_TICK` re-saves `PAUSE_STATE`
right before `RESUME_BASE`; otherwise the Z-offset is dropped and the head
moves back. The app's and Moonraker's resume call the `RESUME` macro
(`run_script("RESUME")`).

### `idle_timeout`

This printer's own config sets it to 99999999 so long pauses never lose the
heaters. The soak only ever raises it (`max()`); an earlier version replaced it
with soak + 120 s and the heaters switched off mid-soak.

### `rename_existing` and renamed sections

- Same-named `[gcode_macro]` sections in different included files are merged
  key by key (the last file's `gcode:` wins), so `rename_existing` can't wrap a
  macro from another file (`Existing command 'START_PRINT' not found in
  gcode_macro rename`). It only works for real built-ins (`BED_MESH_CALIBRATE`,
  `PAUSE`, ...). Hence the physical renames in `gcode_macro.cfg`.
- `rename_existing` always renames the *declaring section's own name*. Stock
  `CANCEL_PRINT` and `RESUME` carry `rename_existing: CANCEL_PRINT_BASE` /
  `RESUME_BASE`; renaming those sections would leave the real built-in
  registered under the old name (`gcode command CANCEL_PRINT already
  registered`, printer halted once). So `END_PRINT` (first step of
  `CANCEL_PRINT`) and `RESUME_EXTERNAL_PROCESS` (first step of `RESUME`) are
  hooked instead.
- Stock `PRINT_PREPARED`/`BED_MESH_CALIBRATE_START_PRINT` read and write
  `START_PRINT.prepare`, so our `START_PRINT` must keep `variable_prepare`.

### `printer.cfg` includes

- A wildcard `[include custom/*.cfg]` loads, but every `SAVE_CONFIG`/
  `CXSAVE_CONFIG` afterwards fails (`Unable to parse existing config`): the
  re-read (`configfile.py _strip_include_duplicates`) doesn't expand the glob.
  Hence literal includes only.
- Nested literal includes work (tested 2026-10-07: an include
  inside an included file loads, `CXSAVE_CONFIG` and `SAVE_CONFIG` succeed).
  The path in a nested include is relative to the including file. On
  SAVE_CONFIG Creality only re-reads the files `printer.cfg` includes
  directly, so a wildcard one level down is safe: `k2_overrides.cfg` uses
  `[include 00_user_config*.cfg]`, which Klipper accepts when nothing matches
  (a literal include of a missing file is an error), so the user config is
  optional for a manual install.
- Nothing may follow the `#*# <---- SAVE_CONFIG ---->` trailer; a blind append
  broke it (`Option 'z_offset' in section 'prtouch_v3' must be specified`).

### Jinja and G-code parsing on this firmware

- No `do` extension: `{% do x.append(y) %}` halts Klipper at load; use
  `{% set _ = x.append(y) %}`.
- A filter result can't be followed by a method call:
  `(x|join('')).isdigit()`, not `x|join('').isdigit()`.
- `set` inside a `for` doesn't leak out; mutate a dict or list instead.
- A macro can't call itself, not even through another macro (`Macro X called
  recursively`); sequential calls are fine.
- `action_respond_info` fires while the template renders, i.e. before any of
  the macro's commands run; log order can mislead.
- The config parser strips everything after `#` in every line, also inside
  `gcode:`.
- The G-code parser takes the whole first word as the command (names like
  `K2_...` are fine), cuts lines at `;`, and extended arguments end at `#`,
  `*` or `;`. Extended params are split with `shlex`, and `SET_GCODE_VARIABLE`
  additionally runs `ast.literal_eval` on the value. Forwarding the original
  params (`BED_TYPE="High Temp Plate"`) through stored variables needed two
  escaping layers and broke once; the plan now stores only validated strings
  and numbers.
- `[respond]` isn't configured: use `{action_respond_info(...)}`, not
  `RESPOND`.

### Firmware behavior

- Creality's calibration honors `PROFILE=` but also always saves the result as
  `default`.
- `BED_MESH_CALIBRATE` with `PROBE_COUNT=`/`MESH_MIN=`/`MESH_MAX=` shuts
  Klipper down (`IndexError` in the closed-source `prtouch_v3_wrapper.py`,
  2026-10-01): only the configured 9x9 grid works. Other grids: single
  `PROBE`s (`G1 Z5`, move, `PROBE`), as `K2_HEAT_SOAK_CALIBRATE` does.
- 9x9 is fine-grained enough (2026-10-11, 50 °C): 289 single `PROBE`s on a
  17x17 grid against the fresh 9x9 mesh (Klipper's bicubic interpolation)
  differ by 0.015 RMS between the mesh points, the same as on the mesh
  points themselves. That is the baseline between `PROBE` and Creality's
  mesh probing (up to 0.055 at the left edge and back row), larger than the
  probe noise (~0.002) and what the cache check sees as single bad points.
  Only one local feature fell between mesh rows: +0.07 at X218-260/Y26; it
  stayed there with the sheet cleaned and turned by 180°, so it is under the
  sheet (bed surface), not on it.
- MCU shutdowns at the end of a print (removed user-hook feature, 2026-10-02
  to 10-03): `END_PRINT` searched `printer.configfile.settings` for hook
  macros before and after `END_PRINT_STOCK`, also with no hook installed
  (~0.1 s of blocked host when idle, measured). Twice the printer shut down
  right at the second search, while `END_PRINT_POINT` lowered the bed for
  ~17 s and Creality's synced `SET_PIN`s were queued: "Timer too close", then
  `MCU 'nozzle_mcu' shutdown: Stepper too far in past` (log code
  `key353`). Before that feature: ~85 print ends, no shutdown; firmware
  unchanged. Not proven, but the likely cause: a blocked host while a long move
  runs. Keep `END_PRINT` and anything after the stock end sequence light.
- Every stock `BOX_NOZZLE_CLEAN` call (closed-source Python in the box module)
  has `M400` first, mostly `M400`, `G90`, `BOX_GO_TO_EXTRUDE_POS`,
  `BOX_NOZZLE_CLEAN`, `BOX_MOVE_TO_SAFE_POS`.
- The stock start (`START_PRINT_STOCK`) cleans the nozzle twice: at 140 °C
  before the precise Z homing, and at print temperature right before the
  print, after heating at the extrude position. With PETG the second one drops
  crumbs on the bed (not with PLA).
- How the app prepares a print job (firmware V1.1.6.4, hardware tests
  2026-09-29 with temporary logging macros): it heats and homes, calls
  `PRINT_TEMP_SET EXTRUDER_TEMP=… BED_TEMP=…` (the job's temperatures), measures
  a fresh mesh with its own closed-source routine if "Print Calibration" is on
  (also without it for a PETG job at 70 °C; the reason is unknown), calls
  `PRINT_TEMP_SET … WAIT_TEMP=1`, `PRINT_PREPARED` (`START_PRINT.prepare=1`) and
  then starts the file (`START_PRINT`). Its measurement runs through
  `BED_MESH_CALIBRATE` (our hook) at the job's bed temperature, but it calls
  neither the `G29` nor the `PRINT_CALIBRATION` macro (`[G29_TIME]` in the log
  is Creality's Python code). `PRINT_PREPARED` comes before **every** print, so
  `prepare` can't tell a calibrated job from another (a version relying on it
  skipped the soak and cache on every print). While measuring, no job data is
  visible (`print_stats` standby, no file); Creality's
  `virtual_sdcard.bed_mesh_calibate_state` turns true after a calibration but
  stays true for later jobs without one.
- Manual actions don't call `PRINT_TEMP_SET`: setting a temperature from the
  display, the desktop app, the phone app or Fluidd, and leveling from the
  display (which runs the `G29` macro as `G29 BED_TEMP=0`, i.e. at 50 °C).
- Hence the job mark: our `PRINT_TEMP_SET` sets
  `_K2_JOB.prepared`; the `BED_MESH_CALIBRATE` hook sets `_K2_JOB.fresh_mesh` and
  `fresh_mesh_temp` (bed target) after a calibration outside our flow only while
  it is set. The next print keeps that mesh (no soak, no cache) only if it runs
  at that bed temperature (its own `BED_TEMP`, or the mesh temperature raised to
  `default_bed_temp`: until 2026-10-11 only the latter counted, so a PLA job at
  40 °C threw away a 40 °C calibration and measured again, seen on Reddit) and
  the bed is at most 10 °C below it
  (the app's measurement turns the heaters off at its end); otherwise a console
  line says why not. `_K2_BEGIN` consumes both marks, any print end or abort
  (`_K2_RESET`) clears them. A time window after the calibration was tried and
  rejected as a guess.
- The app calls `WAIT_BED_STABLE_END`, which doesn't exist (`Unknown command`
  in the console, seen in a PETG job with Print Calibration); harmless.
- Older firmware's app was seen calling `BED_MESH_CALIBRATE_START_PRINT
  GCODE_FILE=...` (without `BED_TEMP`) for Print Calibration instead; that path
  sets phase `app_mesh`.
- `virtual_sdcard.cur_print_data` holds the running file's parsed header (shown
  on V1.1.6.4 and V1.1.8.0, not yet on V1.1.3.13); on V1.1.8.0 it is set when
  `START_PRINT` runs. Its `metadata.model_info` has `MINX`..`MAXY`: with
  Creality Print 7.3 the rectangle around the objects and the prime tower,
  without skirt and supports (2026-12-19: a two-color 35 mm cube reaches 184 mm
  with its tower). Orca's K2 profile writes `first_layer_print_min`/`max` there,
  so a skirt may count too. After a print it keeps that print's data, hence the
  check of `filename`; without it only the objects count.
- `custom_macro.default_bed_temp` is 50 on this printer; Creality's mesh macro
  uses it unless `BED_TEMP` is passed and higher.
- Moonraker's `gcode_store` keeps only the last 1000 lines.
- The printer's BusyBox has neither `curl` nor `wget` (Moonraker is reached
  with `nc`, with `-w 15` if this `nc` supports it so a silent Moonraker can't
  hang the scripts), and no SFTP server (`scp -O`).
- `set -e` plus `VAR=$(cat missing_file)` ends a script silently; use
  `|| echo 0`.

## Development

Edit in the repo, copy to the printer, run bootstrap (a stick in the printer gets the
files too):

```sh
scp -O -r k2-overrides root@<printer-ip>:/tmp/
ssh root@<printer-ip> "sh /tmp/k2-overrides/scripts/bootstrap.sh"
```

Useful Moonraker queries, e.g. `http://<printer-ip>:7125/printer/objects/query?bed_mesh`,
`...?gcode_macro%20_K2` (current phase and plan), `/server/gcode_store`
(console history) and `/server/files/logs/klippy.log`.

Before deploying macro changes, render them locally with Jinja2
(`jinja2.Environment('{%', '%}', '{', '}')`, no extensions) and check the
generated lines with `shlex` and `ast.literal_eval`; a syntax error in any
macro halts Klipper at load.

Code style: at most four comment lines per macro, blank lines between logical
blocks inside `gcode:`, reasoning goes into this file.

Shared building blocks (`20_bed_mesh.cfg`), so every probing macro uses the
same points, order and moves:

- `_K2_BED` holds the bed geometry from `[bed_mesh]` `mesh_min`/`mesh_max`:
  `mid`, `corners` (front left, front right, back left, back right), `edges`
  (front, left, right, back middle), the 9 reference `points` and `area`;
  `known` is 0 without `mesh_min`/`mesh_max` (`mid` then 175/175). The
  `[delayed_gcode] _K2_BED_INIT` fills it once, a second after Klipper is
  ready: `printer.cfg` can't change without a restart, and a macro that read
  it via a helper macro wouldn't see the result in its own render (Klipper
  renders the whole template before running any line).
- `_K2_PROBE_AT X= Y=`: lift to Z5, move, `PROBE`. The caller records
  `printer.probe.last_z_result` in the next line with its own `_REC` macro.

Commits follow Conventional Commits (`feat(scope): ...`, `fix`, `docs`, ...):
the release notes are built from them.

`forced_leveling` (Creality's `[virtual_sdcard]` option in `printer.cfg`,
seen 2026-10-11 on a user's printer after a firmware update) makes the printer
measure a full mesh before every print regardless of the slicer's Print
Calibration. `bootstrap.sh` sets an existing `true` to `false` on every run;
it never adds the option, because a firmware that doesn't know it would refuse
to start Klipper (the same reason it isn't in `00_defaults.cfg` as a
`[virtual_sdcard]` override). `_K2_PLAN` and `K2_STATUS` warn while it is on.

Releasing: push a tag, e.g. `git tag -a v0.4.0 -m "<upgrade notes>"` and
`git push origin v0.4.0`. `.github/workflows/release.yml` then publishes the
release with notes from `.github/scripts/release_notes.py` (the annotated
tag's message first, for what the commits can't tell, such as a step a manual
install must not miss; then the commits since the previous tag grouped by
type, `chore`/`ci`/`test`/`build`/`style` left out; then the usual upgrade
steps) and attaches `k2-overrides.zip` (without `00_user_config.cfg`, with
`00_version.cfg` stamped to "<tag> (<commit>)", the first line of `K2_STATUS`:
a user's report then says exactly what they run) and the two scripts from
`installer/`. They unpack the ZIP into the printer's `/tmp`
and run `bootstrap.sh` from there; only "Overrides active" in the log of that run
counts as success, because the bootstrap also ends with 0 during a print. The part
that runs on the printer is in both scripts, change it in both.
Preview the notes locally with `python .github/scripts/release_notes.py
v0.4.0` before the tag exists. The workflow builds the ZIP itself: a release
created by its token wouldn't trigger a second workflow.

Pre-releases: a tag with a hyphen, e.g. `v0.9.0-beta.1`. The workflow marks it as
a GitHub pre-release, which can't become `releases/latest`, so the download links
in the docs and the README badge stay on the last final version. Tag it on the
version's own branch and leave `main` on the last final version: people read the
docs there and download `latest`. Don't name that branch like the final tag,
`git push origin v0.9.0` would match both and fail. The notes of a pre-release
start with a hint and list what changed since the previous tag; those of a final
version list everything since the last final one.
