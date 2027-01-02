# Copyright (c) 2026 Alexander Martin, MIT License
# https://github.com/xeladotbe/k2-override-stick
#
# Moves the active bed mesh along with the bed while it warms up or cools down (proof of concept, ADR-034)
#
# Every point of a freshly probed mesh moves by its own share of how the bed's warmth has changed since it was probed. The
# shares come from a calibration file the module makes itself from full meshes measured while the bed warms up
# (DYNAMIC_BED_MESH RECORD=START until it says it has enough). Only the interpolated mesh Klipper follows is changed: the
# probed values and the saved profiles stay as they were. Whenever the module can't predict the bed, it does nothing.
#
# What happens, in the order of this file:
#   hooks        Klipper tells the module about every probe and every new mesh
#   warmth       every 5 s: how warm the bed is inside, also across a restart or a power cut
#   mesh         takes a fresh mesh, checks the last prediction, moves the mesh every 10 s
#   timer, files the 5 s step that drives it all, the state file and the log
#   calibration  records full meshes and decides when there are enough
#   command      DYNAMIC_BED_MESH and the status the macros read
#   model        the maths: from recorded meshes to the shares of each point
#
# Words used below:
#   x1, x2       warmth of the bed in C: x1 follows the bed sensor within minutes, x2 follows x1 and takes much longer
#   part         one pair of time constants (fast for x1, slow for x2); the prediction is the sum over all parts
#   one, two     how far a point moves per C of x1 / x2 (its shares), per part
#   lo, hi       x1 and x2 if the unknown past of the bed was as cold / as warm as possible; the middle is used
#   base, delta  the probed mesh / what is added to it now
#   track, prev  the mesh followed now / the one before it
#   rest         the shape of the cold bed; the difference to a fresh mesh shows how warm the bed really is inside
#   lag          how much warmer (+) or colder (-) x2 was at the mesh than the time says, fades like x2 itself
#
# Why it is done this way: docs/DESIGN.md (the ADR numbers).
#
# Settings for prints are in 00_user_config.cfg (dynamic_bed_mesh...). Only for troubleshooting, normally not needed:
# [dynamic_bed_mesh]
# calibration: dynamic_bed_mesh.json     # next to printer.cfg unless the path is absolute
# log: False                       # True: a line per minute in dynamic_bed_mesh_log.csv (at most LOG_MAX bytes)
import bisect, itertools, json, logging, math, os, threading, time
import numpy as np

# --- timing, files, errors
TICK, APPLY, KEEP, SAVE = 5., 10., 7200., 60.  # seconds: warmth step, mesh update, history kept, state file and log
SAVE_OFF, LOG_MAX = 600., 200000               # s: state file while the bed is not heated; bytes: the log starts over
CHANGE, ERRORS = 0.002, 3                      # mm: a smaller change is not worth a mesh update; errors until it stops
BACKGROUND = True                              # the state file is written by a thread, so Klipper never waits for the disk
# --- which probes belong to a mesh
NEAR, FRESH = 1.0, 0.5                         # mm to a mesh point; share of the points a recorded mesh needs a probe for
FEWEST = 4                                     # fresh points: a print needs at least one cell of the mesh
RUN_GAP = 60.                                  # s: probes further apart than this belong to different probing runs
AGAIN = 5.                                     # s: a grid this soon after a probed one replaces it (Creality sets two)
# --- when and how fast the mesh is moved
UNSURE = 0.02                                  # mm: how wrong the bed's unknown past may make a point, else nothing is done
SMALL, RAMP = 0.01, 0.01                       # mm: during a print at most RAMP per update; a correction below this is left out, a mesh scatters as much
COLDER = 5.                                    # C: a start this much colder than the measurement still counts as covered
# --- the bed's past: sensor noise and cooling with the heater off
EVEN, STILL, STILL_S = 2., 0.2, 1800.          # bed this close to the chamber (C), changed less than this in STILL_S s
AVG_S, NOISE, JUMP = 300., 80., 1.5            # a K2's bed sensor swings: average (s), error of it (C x s), a real change (C)
COLD_S = 600.                                  # s: ... and at most this fast
LONG_S, OFF_AIR = 21600., 0.5                  # s without heating until bed = chamber + a fixed sensor difference (+-C)
COOL_S = 10800.                                # s: an unheated bed in a closed printer cools at least this fast (it follows the chamber, about 100 min)
LEARN_S, LEAD = 600., 4.                       # s after heating, C above the chamber: from here the bed's cooling is learnt
QUICK, LAZY = 0.75, 1.35                        # the bed's lead over the chamber may fade this much faster / slower than learnt
# --- the rest
TEST_Z, TEST_OK = 3., 0.002                    # DYNAMIC_BED_MESH TEST: nozzle height (mm) and the allowed difference (mm)
CHAMBER = 'temperature_sensor chamber_temp'
# --- calibration (the same model as devtools/bed_movement/bed_measure.py)
FAST, SLOW = (2, 3, 4, 6, 8, 11, 15, 20), (20, 30, 45, 65, 90, 130, 200, 300)  # minutes
MIX = [i / 20. for i in range(-10, 21)]
WILD = 0.05                                    # mm: a single measurement this far off its point's curve is ignored
SPARE, CAP, LOWEST, DOWN = 1.25, 0.5, 0.05, 0.02             # a point may move up 25 % further than measured, never more than max_correction (default CAP, at least LOWEST, mm); this much lower
CONTROL, PRINT_MESH, FEW = 2, 1, 6             # meshes: the control at the end, a print's mesh, fewest for a calibration
SURE, HOUR = 0.03, (300., 3600.)               # mm the last mesh may change the predicted movement in this time after a cold start (s)
MARGIN, SCATTER, NEEDED = 0.25, 0.012, 0.02    # control: share of the movement / mm (RMS) it may be off; mm: less movement is no use
COLD = 37.                                     # C: only a calibration that starts below shows that a bed hardly moves
LIMIT = 45.                                    # minutes from the start of a calibration, no mesh that would end later (but at least FEW, with 13x13 points one takes 8 minutes)
HOTTEST, FARTHEST = 150., 2.                   # C, mm: a calibration file beyond this bed temperature or movement is broken
HOT, HOTTER = 70., 3                           # C: per 10 C above it one mesh and 5 min more, at most HOTTER times (ADR-050)
# --- run time check
CHECK_MM, CHECK_POINTS = 0.01, 9               # run time check: predicted change of shape (RMS, mm) and points it needs
CHECK_LOW, CHECK_HIGH, STRIKES = 0.5, 1.5, 2   # share of the predicted movement that must happen; misses in a row to stop
MINUTES, STILL_COLD, MORE = 50., 5., 1.1       # length of a calibration from before ADR-052; C above cold that tell nothing; margin
# --- how warm the bed really is, read from the shape of a fresh mesh (ADR-054)
FITS, LAG_MAX, LAG_S = 0.015, 0.03, 1800.      # mm: a mesh that fits worse (RMS) says nothing; the most this may change a point in LAG_S s
ENOUGH, EARLY = 0.07, 28                      # mm: how clearly the fresh points must show it (RMS x root of their number); SOAKS[28]: 29 min
SOAKS = [2. * 1.1 ** i for i in range(61)]     # minutes the bed may have been warm: 2 to 600
# --- collected meshes (ADR-055): only kept, nothing uses them yet
MESHES, SETTLE = 30, 15.                       # meshes kept; s until one is written: Creality may replace it right away
HEAT_S, HEAT_C, HEAT_KEEP = 300., 3., 86400.   # bed temperature kept: every HEAT_S or HEAT_C change, for a day
VERSION, STATE_VERSION = 2, 1
# --- DYNAMIC_BED_MESH REPORT=1: where Creality keeps model and firmware; only these two values are read, the serial number is not
MACHINE = (('model', '/mnt/UDISK/creality/userdata/config/system_config.json', 'model_str'),
           ('firmware', '/mnt/UDISK/creality/userdata/config/system_version.json', 'sys_version'))
wall = time.time                               # the time of day; the test replaces it


class DynamicBedMesh:
    def __init__(self, config):
        """Reads the settings and the calibration; what needs other parts of Klipper follows in _ready()."""
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        path = config.get('calibration', 'dynamic_bed_mesh.json')
        if not os.path.isabs(path):
            path = os.path.join(os.path.dirname(self.printer.get_start_args()['config_file']), path)
        stem = os.path.splitext(path)[0]
        self.path, self.state_path, self.log_path = path, stem + '_state.json', stem + '_log.csv'
        self.record_path, self.meshes_path = stem + '_record.json', stem + '_meshes.json'
        self.report_path = stem + '_report.json'
        self.fewest = 0                               # meshes a calibration gets in any case
        self.rec, self.fitting, self.fit_result = None, None, None
        self.models, self.deadline = {}, 0.           # the running calibration: fits by number of meshes; when it has to end
        self.prev, self.strikes = None, 0             # the last followed mesh, for the run time check (ADR-036)
        self.chamber_name = config.get('chamber_sensor', CHAMBER)
        self.tolerance = config.getfloat('target_tolerance', 3., minval=0.)
        # Every print sets it (MAX_CORRECTION=). The old option is still read: Klipper refuses to start with an unknown one.
        self.limit = config.getfloat('max_correction', CAP, minval=LOWEST, maxval=1.)
        self.plate = (None, None)                     # (print, its plate), from the macros
        self.enabled = config.getboolean('enable', False)
        self.logs = config.getboolean('log', False)
        self.heat, self.heat_before = [], []      # (time, bed C) since the start / (clock time, bed C) from the state file
        self.sample, self.collector = None, None  # (when to write it, mesh) and the thread that does
        self.reporter, self.reported = None, None  # the thread that writes the report, what it says when done
        self.errors, self.sent, self.writer, self.heated = 0, None, None, False
        self.pending, self.resuming = None, False   # the followed mesh of a print that the power went off in
        self.offset = None                        # bed sensor minus chamber sensor when both are equally warm
        self.fade, self.mark, self.hot = None, None, None   # s: how fast an unheated bed's lead over the chamber fades
        self.cal = self.heater = self.chamber = self.bed_mesh = self.track = None
        self.lo = self.hi = None                  # warmth if the unknown past was as cold / as warm as it can have been
        self.last, self.history, self.recent, self.times = None, [], [], []
        self.begin, self.saved, self.next_past = None, None, 0.   # readings since the start while the past is worked out
        self.probes, self.loading, self.hooked = [], False, False
        self.used = None                          # (time, probes, prev) of the last probed mesh, for its replacement
        self.applied, self.next_apply, self.next_save, self.next_log = False, 0., 0., 0.
        self.held = None                          # the mesh whose last correction stays after an error, until the print ends
        self.state = {'enabled': self.enabled, 'active': False, 'reason': 'starting', 'middle': 0., 'largest': 0.,
                      'unsure': None, 'mesh_age': 0., 'matched': 0, 'points': 0, 'covered': [], 'checked': None,
                      'strikes': 0, 'calibrating': '', 'recorded': 0,   # calibrating: '' | mesh (measure the next one) | wait
                      'result': '', 'long_warm': None}   # long_warm: warm for longer than the calibration measured, or cooling
        self.still = None                              # C: up to this bed target the bed hardly moves (measured), nothing to follow
        try:
            self.cal = self._load(path)
            self.state['covered'] = [c['target'] for c in self.cal['covered']]
        except Exception as e:
            self.state['reason'] = 'no calibration: %s' % (e,)
            logging.warning('dynamic_bed_mesh: %s', self.state['reason'])
        self.printer.register_event_handler('klippy:ready', self._ready)
        self.printer.register_event_handler('klippy:disconnect', self._disconnect)
        self.gcode = self.printer.lookup_object('gcode')
        self.gcode.register_command('DYNAMIC_BED_MESH', self.cmd_DYNAMIC_BED_MESH, desc=self.cmd_DYNAMIC_BED_MESH_help)

    def _load(self, path):
        """The calibration file as arrays, checked. Raises an error with the reason if it can't be used."""
        self.still = None
        with open(path) as f:
            cal = json.load(f)
        if not isinstance(cal, dict):
            raise ValueError('not a calibration file')
        if cal.get('version') != VERSION:
            raise ValueError('calibration version %s, expected %d' % (cal.get('version'), VERSION))
        self.still = still_to(cal)
        if self.still is not None:
            raise ValueError('this bed hardly moves up to %.0f C, nothing to follow' % self.still)
        cal = checked(cal)
        cal['most'] = cal['up'], cal['down']            # not limited yet in the file
        return self._limited(cal)

    def _limited(self, cal):
        """Puts max_correction on how far the calibration lets the points move."""
        cal['up'], cal['down'] = [np.minimum(v, self.limit) for v in cal['most']]
        return cal

    def _set_limit(self, limit):
        """Another max_correction, also for the mesh followed now."""
        self.limit = limit
        if self.cal is not None:
            self._limited(self.cal)
            if self.track is not None:
                px, py = [v.ravel() for v in np.meshgrid(self.track['xs'], self.track['ys'])]
                self._shares(self.track, px, py)

    # ----------------------------------------------------------------- hooks
    # The module wraps a few functions of Klipper, so it also sees what Creality's own code does. The wrapped function always
    # runs first and unchanged; an error in the module never reaches it (_guard).

    def _ready(self):
        """Klipper is up: connect to it. A failure here only switches the module off."""
        try:
            self._hook()
        except Exception as e:                         # an unknown firmware: Klipper starts, the module does nothing
            logging.exception('dynamic_bed_mesh: not started')
            self.cal, self.hooked = None, False
            self.state['reason'] = 'not started: %s' % (e,)

    def _hook(self):
        """Wraps set_mesh, load_profile, the probe and Creality's resume after a power cut, then starts the timer."""
        self.heater = self.printer.lookup_object('heaters').lookup_heater('heater_bed')
        self.chamber = self.printer.lookup_object(self.chamber_name, None)
        self.bed_mesh = self.printer.lookup_object('bed_mesh')
        bm, pmgr = self.bed_mesh, self.bed_mesh.pmgr
        probe = self.printer.lookup_object('probe', None)
        move = self.printer.lookup_object('gcode_move', None)
        for owner, name, use in ((bm, 'set_mesh', 'new meshes'), (pmgr, 'load_profile', 'loaded profiles'), (probe, '_probe', 'probe times'),
                                 (move, 'cmd_CX_RESTORE_GCODE_STATE', 'a print continued after a power cut')):
            found = callable(getattr(owner, name, None))
            (logging.info if found else logging.warning)('dynamic_bed_mesh: hook %s (%s): %s', name, use, 'ok' if found else
                                                         'NOT FOUND, firmware changed?')
        set_mesh, load_profile = bm.set_mesh, pmgr.load_profile

        def wrapped_set_mesh(mesh):
            set_mesh(mesh)
            self._guard(self._new_mesh, mesh)

        def wrapped_load_profile(name):
            self.loading = True
            try:
                return load_profile(name)
            finally:
                self.loading = False
        bm.set_mesh, pmgr.load_profile = wrapped_set_mesh, wrapped_load_profile
        measure = getattr(probe, '_probe', None)
        self.hooked = callable(measure)
        if self.hooked:                                # every probe, whoever asks for it (also Creality's own mesh)
            def wrapped_probe(*args, **kwargs):
                pos = measure(*args, **kwargs)
                self._probed(pos)
                return pos
            probe._probe = wrapped_probe
        resume = getattr(move, 'cmd_CX_RESTORE_GCODE_STATE', None)
        if callable(resume):                           # Creality goes on with a print after a power cut
            def wrapped_resume(*args, **kwargs):
                self.resuming = True
                try:
                    return resume(*args, **kwargs)
                finally:
                    self.resuming = False
                    if self.track is not None:         # Creality may try a second time after an error
                        self.pending = None
            move.cmd_CX_RESTORE_GCODE_STATE = wrapped_resume
        if self.cal is not None:                       # the past is restored in _tick, once the bed sensor has a reading
            self.state['reason'] = 'waiting for the bed temperature'
        self.reactor.register_timer(self._tick, self.reactor.NOW)

    def _measured(self, now):
        """The bed temperature, None until the sensor has sent a reading (after power on it says 0.0 at first)."""
        temp = self.heater.get_temp(now)[0]
        seen = getattr(self.heater, 'last_temp_time', None)
        return None if temp == 0. or (seen is not None and seen <= 0.) else temp

    def _disconnect(self):
        """Klipper stops: one last state file."""
        try:
            if self.lo is not None:
                self._save(self.reactor.monotonic())
        except Exception:
            logging.exception('dynamic_bed_mesh')

    def _guard(self, work, *args):
        """Runs work; an error is handled here and never reaches Klipper."""
        try:
            work(*args)
        except Exception as e:
            self._fail(e)

    def _fail(self, error):
        """Back to the probed mesh, during a print the last correction stays (a jump back would push the nozzle into it).
        After some errors the module stops until the next start (no endless log)."""
        self.errors += 1
        logging.exception('dynamic_bed_mesh: error %d of %d', self.errors, ERRORS)
        try:
            tr = self.track
            if tr is not None and self.applied and self.bed_mesh.get_mesh() is tr['mesh'] \
                    and self._printing(self.reactor.monotonic()):
                self.held, self.track, self.applied = tr, None, False
                self.state.update(active=False, reason='error, the last correction stays for this print: %s' % (error,))
            else:
                self._drop('error: %s' % (error,), restore=True)
        except Exception:
            logging.exception('dynamic_bed_mesh')
        if self.errors >= ERRORS:
            self.track = self.rec = self.cal = self.lo = self.hi = self.begin = None
            self.state.update(active=False, reason='stopped after %d errors, the last: %s' % (self.errors, error))

    def _let_go(self, now):
        """After an error during a print: the probed mesh again once the print is over."""
        tr = self.held
        if self.bed_mesh.get_mesh() is not tr['mesh']:
            self.held = None
        elif not self._printing(now):
            self.held = None
            tr['mesh']._sample(tr['base'].tolist())
            self.bed_mesh.update_status()
            self.state.update(middle=0., largest=0.)

    def _probed(self, pos):
        """Notes time and place of a probe. Which mesh it belongs to shows once the mesh is set."""
        if self.errors >= ERRORS:
            return
        try:
            now = self.reactor.monotonic()
            if self.probes and now - self.probes[-1][0] > RUN_GAP:
                self.probes = []                       # a new probing run
            self.probes.append((now, float(pos[0]), float(pos[1])))
        except Exception as e:
            self._fail(e)

    # ---------------------------------------------------------------- warmth
    # The bed sensor shows the heater side; the plate takes longer to warm through and bends meanwhile. Two values per part
    # stand for that: x[0] = x1 and x[1] = x2. Without a known past (first start, long power off) they are only known as a
    # range, lo to hi, that gets narrower with time.

    def _settled(self, temp):
        """Warmth of a bed that has had this temperature for hours."""
        return np.full((2, len(self.cal['fast'])), float(temp))

    def _step(self, x, dt, before, temp):
        """One step as in bed_measure.warmth(): x[0] follows the temperature (fast), x[1] follows x[0] (slow)."""
        old = x[0].copy()
        x[0] += ((temp + before) / 2. - x[0]) * (1. - np.exp(-dt / self.cal['fast']))
        x[1] += ((x[0] + old) / 2. - x[1]) * (1. - np.exp(-dt / self.cal['slow']))

    def _hold(self, x, temp, dt):
        """x after dt seconds at a constant temperature (exact, for long pauses)."""
        f, s = self.cal['fast'], self.cal['slow']
        a, y = x[0] - temp, x[1] - temp
        ef, es = np.exp(-dt / f), np.exp(-dt / s)
        same = np.isclose(f, s)
        mixed = np.where(same, dt / s * es, f / np.where(same, 1., f - s) * (ef - es))
        return np.array([temp + a * ef, temp + y * es + a * mixed])

    def _cool(self, x, start, end, gap, tau=COOL_S):
        """x after an unheated bed went from start to end in gap seconds with the time constant tau (its slowest)."""
        if gap <= 0.:
            return x
        e = np.exp(-gap / tau)
        room = (end - start * e) / (1. - e)
        f = self.cal['fast']                           # exact: the bed's curve, x[0] behind it, x[1] behind x[0]
        s = np.where(np.isclose(self.cal['slow'], f), self.cal['slow'] * 1.001, self.cal['slow'])
        f, s = [np.where(np.isclose(v, tau), v * 1.001, v) for v in (f, s)]
        ef, es = np.exp(-gap / f), np.exp(-gap / s)
        a = (start - room) / (1. - f / tau)
        b = x[0] - room - a
        c, d = a / (1. - s / tau), b / (1. - s / f)
        return np.array([room + a * e + b * ef, room + c * e + d * ef + (x[1] - room - c - d) * es])

    def _restore(self, now, temp):
        """Start with the state file. The past is worked out again while the first readings come in (_past)."""
        self.saved = None
        try:
            with open(self.state_path) as f:
                saved = json.load(f)
            self.heat_before = [[float(t), float(c)] for t, c in saved.get('heat', [])]
            if (saved.get('version') != STATE_VERSION or not np.allclose(saved['fast'], self.cal['fast'])
                    or not np.allclose(saved['slow'], self.cal['slow'])):
                raise ValueError('state file does not fit')
            shape, prev = self._settled(0.).shape, saved.get('prev')
            self.saved = {'wall': float(saved['wall']), 'temp': float(saved['temp']),
                          'lo': np.array(saved['lo'], float).reshape(shape), 'hi': np.array(saved['hi'], float).reshape(shape)}
            self.saved['air'] = saved.get('air')
            self.strikes, self.offset, self.fade = int(saved.get('misses', 0)), saved.get('offset'), saved.get('fade')
            if prev is not None:
                self.prev = {k: np.array(v, float) for k, v in prev.items()}
                self.prev.setdefault('fresh', np.ones(self.prev['base'].size))   # a file from before ADR-046
                self.prev.setdefault('lag', np.zeros(len(self.cal['slow'])))     # ... from before ADR-054
                self.prev.setdefault('gone', 0.)
                if self.prev['lag'].shape != self.cal['slow'].shape:
                    raise ValueError('state file does not fit')
                self.prev['plate'] = saved.get('plate')
                if saved.get('print'):
                    self.pending = dict(self.prev, print=saved['print'], delta=np.array(saved['delta'], float),
                                        limit=float(saved.get('limit', self.limit)))
        except Exception as e:
            logging.info('dynamic_bed_mesh: no usable state (%s), the bed past is unknown', e)
        self.last, self.recent, self.begin = (now, temp), [(now, temp, self._air(now))], [(now, temp)]
        self._past(now)

    def _past(self, now):
        """Warmth from the state file and the readings since the start, all of them without heating: at the coldest the bed
        cooled as fast as a bed can, at the warmest as slowly as it can."""
        start = self.begin[0][0]
        temp, off = self._level(self.begin)
        gap = None if self.saved is None else wall() - (now - start) - self.saved['wall']
        if gap is not None and 0. <= gap <= 30 * 86400.:   # else the clock is not set (yet)
            then, air = self.saved['temp'], self._air(now)
            if gap >= LONG_S and self.offset is not None and air is not None and off > OFF_AIR:
                if abs(temp - air - self.offset) <= off + OFF_AIR:   # else something heats the chamber or the bed
                    temp, off = air + self.offset, OFF_AIR   # as warm as the chamber by now, and that sensor is steady
            low, high = temp - off, temp + off
            ends = self._faded(gap, air)
            if ends is not None and ends[0] <= high and ends[1] >= low:   # else something heats the chamber or the bed
                low, high = max(low, ends[0]), min(high, ends[1])
                temp, off = (low + high) / 2., (high - low) / 2.
                self.lo = self._follow(self.saved['lo'], low, gap, QUICK * self.fade, QUICK * self.fade)
                self.hi = self._follow(self.saved['hi'], high, gap, LAZY * self.fade, COOL_S)
            else:
                self.lo = self._cool(self.saved['lo'].copy(), max(then, low), low, gap, COLD_S)
                self.hi = self._cool(self.saved['hi'].copy(), max(then, temp), high, gap)
        else:
            self.lo, self.hi = self._settled(temp - COLDER), self._settled(getattr(self.heater, 'max_temp', 120.))
        self.history = [(start, (self.lo + self.hi) / 2.)]
        for (t0, a), (t1, b) in zip(self.begin, self.begin[1:]):
            self._step(self.lo, t1 - t0, a, b)
            self._step(self.hi, t1 - t0, a, b)
            self.history.append((t1, (self.lo + self.hi) / 2.))
        self.next_past = now + (60. if self._air(now) else TICK)   # seldom: Klipper waits meanwhile
        return gap, temp, off

    def _faded(self, gap, air):
        """Coldest and warmest the bed can be after gap seconds off, from the chamber sensor (it hardly swings) and what is
        left of the bed's lead over it. None if that is not learnt yet."""
        before = self.saved.get('air')
        if None in (self.offset, self.fade, air, before):
            return None
        lead = self.saved['temp'] - before - self.offset
        if lead < -EVEN:                               # a heated chamber: not learnt
            return None
        lead = max(lead, 0.)
        return [air + self.offset + lead * math.exp(-gap / (k * self.fade)) + d for k, d in ((QUICK, -OFF_AIR), (LAZY, OFF_AIR))]

    def _follow(self, x, end, gap, fade, tau):
        """x after gap seconds: the bed's lead over the chamber fades with fade, the chamber itself cools with tau."""
        room = self.saved['air'] + self.offset
        lead = self.saved['temp'] - room
        left = lead * math.exp(-gap / fade)
        return self._cool(x.copy(), lead, left, gap, fade) + self._cool(np.zeros_like(x), room, end - left, gap, tau)

    def _learn(self, now):
        """How fast the lead of an unheated bed over the chamber fades: the time until a quarter of it is left (a
        first value at half)."""
        if self.heater.get_temp(now)[1]:
            self.hot, self.mark = now, None
        if self.offset is None or self.hot is None or now - self.hot < LEARN_S:
            return
        rows = [r for r in self.recent if r[0] >= now - AVG_S]
        if any(r[2] is None for r in rows):
            return
        lead = sum(r[1] - r[2] for r in rows) / len(rows) - self.offset
        if self.mark is None:
            if lead >= LEAD:
                self.mark = (now, lead)
        elif lead <= self.mark[1] / 4. or (self.fade is None and lead <= self.mark[1] / 2.):
            fade = (now - self.mark[0]) / math.log(self.mark[1] / max(lead, 0.1))
            if lead <= self.mark[1] / 4.:
                self.hot = self.mark = None            # done until the bed is heated again
            if COLD_S <= fade <= COOL_S:
                self.fade = round(fade)
                logging.info('dynamic_bed_mesh: the lead over the chamber fades in %.0f min', fade / 60.)

    def _level(self, rows):
        """Temperature of these readings without the sensor's swing, and how far off it can be. While the bed really changes
        the reading itself is used (the first one: _past() starts there)."""
        half, temps = len(rows) // 2, [r[1] for r in rows]
        mean = sum(temps) / len(temps)
        if half and abs(sum(temps[:half]) / half - sum(temps[half:]) / (len(temps) - half)) > JUMP:
            return temps[0], JUMP
        return mean, min(JUMP, NOISE / max(rows[-1][0] - rows[0][0], 1.))

    def _advance(self, now):
        """One step in time: the warmth, its history and what is known about the past."""
        temp, target = self.heater.get_temp(now)
        then, before = self.last
        dt = now - then
        if dt <= 0.:
            return
        if self.begin is not None:
            done = target or self.probes or self.track is not None or now - self.begin[0][0] > AVG_S
            if not done:
                self.begin.append((now, temp))
            if done or now >= self.next_past:
                gap, mean, off = self._past(self.begin[-1][0])
                if done:
                    logging.info('dynamic_bed_mesh: state of %s min ago, bed at the start %.1f +-%.1f C, unknown past up to %.4f mm',
                                 '?' if gap is None else '%.0f' % (gap / 60.), mean, off, self._unsure())
                    air = self._air(now)
                    if gap is not None and gap >= LONG_S and now - self.begin[0][0] > AVG_S - TICK and air and abs(mean - air) <= EVEN:
                        self.offset = round(mean - air, 2)
                    self.begin = self.saved = None
        if self.begin is None or now > self.history[-1][0]:
            self._step(self.lo, dt, before, temp)
            self._step(self.hi, dt, before, temp)
            self.history.append((now, (self.lo + self.hi) / 2.))
        self.last = (now, temp)
        self.recent = [r for r in self.recent if r[0] >= now - STILL_S] + [(now, temp, self._air(now))]
        if not self.heat or now - self.heat[-1][0] >= HEAT_S or abs(temp - self.heat[-1][1]) >= HEAT_C:
            self.heat = [r for r in self.heat if r[0] >= now - HEAT_KEEP] + [(now, temp)]
        if self.begin is None:
            self._chamber(now)
            self._learn(now)
        while len(self.history) > 2 and self.history[1][0] < now - KEEP:
            self.history.pop(0)

    def _air(self, now):
        """The chamber temperature, None without a sensor or a reading."""
        chamber = None if self.chamber is None else self.chamber.get_status(now).get('temperature')
        return chamber or None

    def _chamber(self, now):
        """An unheated bed as warm as the chamber that has not changed for STILL_S has settled. Being as warm as the chamber
        is not enough: after a print both cool together, and the slow part of the bed is still warmer."""
        if now - self.recent[0][0] < STILL_S - TICK or self.heater.get_temp(now)[1] or self._unsure() <= UNSURE:
            return
        part = STILL_S / 3.
        first = [r for r in self.recent if r[0] <= now - STILL_S + part]
        last = [r for r in self.recent if r[0] >= now - part]
        if any(r[2] is None for r in first + last):
            return
        (t0, air0), (t1, air1) = [[sum(r[k] for r in rows) / len(rows) for k in (1, 2)] for rows in (first, last)]
        if abs(t1 - air1) <= EVEN and abs(t1 - t0) <= STILL and abs(air1 - air0) <= STILL:
            self.lo, self.hi = self._settled(t1), self._settled(t1)
            self.history = [(now, self._settled(t1))]  # the time before it is not known any better
            logging.info('dynamic_bed_mesh: bed %.1f C, chamber %.1f C, both steady: taken as settled', t1, air1)

    def _unsure(self):
        """How wrong the unknown past can make the worst point (mm): the middle between its two ends is used, so half."""
        d = (self.hi - self.lo) / 2.
        return float(np.abs((self.cal['one'] * d[0][:, None] + self.cal['two'] * d[1][:, None]).sum(0)).max())

    def _at(self, when):
        """Warmth at an earlier time (linear between two steps)."""
        h = self.history
        i = bisect.bisect_left(self.times, when)
        if i == 0 or i == len(h):
            return h[0 if i == 0 else -1][1]
        (t0, a), (t1, b) = h[i - 1], h[i]
        return a + (b - a) * (when - t0) / (t1 - t0)

    def _outside(self, now):
        """Why the module can't predict the bed now, or None."""
        target = self.heater.get_temp(now)[1]
        fits = [c for c in self.cal['covered'] if target <= c['target'] + self.tolerance]  # below it: the model is linear
        if not fits:
            return 'no measurement up to a bed target of %.0f C' % target
        unsure = self._unsure()
        if unsure > UNSURE:
            return 'the bed past is unknown (up to %.3f mm), waits until it no longer matters' % unsure
        mid = (self.lo + self.hi) / 2.
        if not any(c['low'] - COLDER <= mid.min() and mid.max() <= c['high'] + self.tolerance for c in fits):
            return 'the bed comes from %.0f to %.0f C, no measurement covers that' % (mid.min(), mid.max())
        return None

    # ------------------------------------------------------------------ mesh
    # A fresh mesh is stored with the warmth at the moment each point was probed (_take). From then on the warmth since that
    # moment, times the shares of the point, is what it has moved (_correction).

    def _printing(self, now):
        """The file being printed (or paused), else None."""
        stats = self.printer.lookup_object('print_stats', None)
        s = {} if stats is None else stats.get_status(now)
        return s.get('filename') or None if s.get('state') in ('printing', 'paused') else None

    def _resume(self, mesh, now):
        """Go on with the mesh of the interrupted print: its probed values and warmth, not the profile Creality loads."""
        old = self.pending
        p = mesh.get_mesh_params()
        xs = np.linspace(p['min_x'], p['max_x'], p['x_count'])
        ys = np.linspace(p['min_y'], p['max_y'], p['y_count'])
        if self.cal is None or old['print'] != self._printing(now) or old['base'].shape != (len(ys), len(xs)) \
                or not np.allclose(xs, old['xs']) or not np.allclose(ys, old['ys']):
            logging.info('dynamic_bed_mesh: the continued print does not fit the saved mesh, not followed')
            return
        px, py = [v.ravel() for v in np.meshgrid(xs, ys)]
        self._set_limit(old['limit'])                  # the print's own, its start does not run again
        self.track = self._shares({'mesh': mesh, 'base': old['base'], 'plate': old['plate'], 'time': now, 'shape': old['base'].shape, 'xs': xs,
                                   'ys': ys, 'x1': old['x1'], 'x2': old['x2'], 'fresh': old['fresh'], 'fits': True,
                                   'lag': old['lag'], 'since': now - float(old['gone'])}, px, py)
        self.enabled = self.state['enabled'] = True
        self._send(np.clip(old['delta'], -self.track['down'], self.track['up']))   # as before the power cut, then _apply()
        self.state.update(active=True, reason='following (print continued after a power cut)', mesh_age=0.)
        self.next_apply = self.next_save = 0.
        logging.info('dynamic_bed_mesh: print continued, its mesh is followed again')

    def _plate(self, now):
        """The plate of the running print as the macros named it (PLATE=), None if they did not (yet)."""
        name = self._printing(now)
        return self.plate[1] if name and self.plate[0] == name else None

    def _shares(self, track, px, py):
        """Adds what each point needs from the calibration."""
        cal = self.cal
        track.update(one=np.array([spread(cal, row, px, py) for row in cal['one']]),
                     two=np.array([spread(cal, row, px, py) for row in cal['two']]),
                     up=spread(cal, cal['up'], px, py), down=spread(cal, cal['down'], px, py),
                     middle=int(np.hypot(px - px.mean(), py - py.mean()).argmin()))
        return track

    def _new_mesh(self, mesh):
        """Klipper has a new active mesh (or none): stop following the old one, take the new one if it was probed just now."""
        if self.errors >= ERRORS:
            return
        now = self.reactor.monotonic()
        logging.info('dynamic_bed_mesh: mesh set to %s, %d probes held, loading %s',
                     'none' if mesh is None else 'a grid', len(self.probes), self.loading)
        if mesh is None:                               # keeps the probes: Creality's own mesh clears it while probing
            if self.cal is not None:
                self._drop('no mesh')
            if not self.resuming and self._printing(now):
                self.pending = None                    # another print has started
            return
        probes, self.probes = self.probes, []          # a mesh uses the probes of the run just before it, once
        if probes and now - probes[-1][0] > RUN_GAP:
            probes = []
        used, self.used = self.used, None
        again = not probes and not self.loading and used is not None and now - used[0] <= AGAIN
        if again:                                      # Creality's own mesh sets a second grid right after the first
            probes = used[1]
        if self.cal is not None:
            self._drop('mesh not probed just now (loaded or changed)' if self.hooked
                       else 'no probe to hook (firmware changed?)')
        if again:
            self.prev = used[2]                        # the run time check is not made against the replaced grid
        if self.resuming and self.pending is not None:
            self._resume(mesh, now)
            return
        if self._printing(now):
            self.pending = None                        # another print has started
        if self.loading or not self.hooked:
            return
        self._take(mesh, probes, now, again)
        if probes:
            self.used = (now, probes, self.prev)

    def _take(self, mesh, probes, now, again):
        """Follow this mesh from now on: finds the probe time of every point and the warmth at that time."""
        started = probes[0][0] if probes else None
        p = mesh.get_mesh_params()
        xs = np.linspace(p['min_x'], p['max_x'], p['x_count'])
        ys = np.linspace(p['min_y'], p['max_y'], p['y_count'])
        base = np.array(probed(mesh), float)
        if base.shape != (len(ys), len(xs)) or not np.isfinite(base).all():
            raise ValueError('probed matrix is %s, not %d x %d' % (base.shape, len(ys), len(xs)))
        px, py = np.meshgrid(xs, ys)
        px, py = px.ravel(), py.ravel()
        when = np.full(len(px), np.nan)
        for t, x, y in probes:
            d = np.hypot(px - x, py - y)
            i = int(d.argmin())
            if d[i] <= NEAR:
                when[i] = t                            # the last line of a point is the value the mesh kept
        matched = int(np.isfinite(when).sum())
        logging.info('dynamic_bed_mesh: %d of %d mesh points matched a probe', matched, len(px))
        self.state.update(matched=matched, points=len(px))
        fresh = np.isfinite(when)
        if matched < FEWEST:
            return
        if self.rec is not None and not again and matched >= FRESH * len(px):   # the run's first grid is already recorded
            self._record_mesh(xs, ys, base, when, started, now)
        if self.cal is None:
            return
        if self.lo is None:
            self.state['reason'] = 'not followed: no bed temperature yet'
            return
        self._advance(now)
        if fresh.all() and self.rec is None:
            self._collect(xs, ys, base, started, now)
        outside = self._outside(now)
        if outside:
            self.state['reason'] = 'not followed: ' + outside
            return
        if started is not None:                        # points without a probe: in probing order between start and end
            order = snake(len(xs), len(ys))
            guess = started + (now - started) * (np.arange(len(px)) + 0.5) / len(px)
            when[order] = np.where(np.isfinite(when[order]), when[order], guess)
        when = np.where(np.isfinite(when), when, now)
        self.times = [t for t, _ in self.history]
        at = np.array([self._at(t) for t in when])     # points x 2 x parts
        if self.prev is not None and self.rec is None and self.fitting is None:   # not while a new calibration is made
            prev, self.prev = self.prev, None
            if prev.get('plate') != self._plate(now):  # each plate has its own shape, that says nothing about the calibration
                logging.info('dynamic_bed_mesh check: left out, another plate (%s, now %s)', prev.get('plate'), self._plate(now))
            elif not self._check(prev, px[fresh], py[fresh], base.ravel()[fresh], at[fresh]):
                return
        self.track = self._shares({'mesh': mesh, 'base': base, 'plate': self._plate(now), 'time': now, 'shape': base.shape, 'xs': xs, 'ys': ys,
                                   'x1': at[:, 0, :].T, 'x2': at[:, 1, :].T,   # parts x points
                                   'fresh': fresh.astype(float), 'fits': bool(fresh.all()),
                                   'lag': np.zeros(len(self.cal['slow'])), 'since': now}, px, py)
        if self.rec is None and self.fitting is None:
            self.track['lag'] = self._lag(self.track, px, py)
        self.track['partial'] = self._partial(now)     # the macros ask for ready right after the mesh
        self.pending, self.next_save = None, 0.        # from now on a power cut needs this mesh
        self.state.update(reason=(self.track['partial'] or 'following') if self.enabled else 'switched off', mesh_age=0.)
        logging.info('dynamic_bed_mesh: fresh %dx%d mesh, %d of %d probe times seen', len(xs), len(ys), matched, len(px))

    def _heat(self, now):
        """The bed temperatures of the last day as [clock time, C], also from before a restart."""
        clock = wall() - now
        rows = [[round(clock + t), round(c, 1)] for t, c in self.heat]
        first = rows[0][0] if rows else clock + now
        return [r for r in self.heat_before if clock + now - HEAT_KEEP <= r[0] < first] + rows

    def _collect(self, xs, ys, base, started, now):
        """Remembers a complete mesh and the heating before it, to learn later how a bed looks that was warm for long."""
        mid = (self.lo + self.hi) / 2.
        self.sample = (now + SETTLE, {
            'wall': round(wall()), 'minutes': round((now - (started or now)) / 60., 1), 'bed': round(self.last[1], 1),
            'target': self.heater.get_temp(now)[1], 'air': self._air(now), 'print': bool(self._printing(now)),
            'x': xs.tolist(), 'y': ys.tolist(), 'z': [[round(float(v), 5) for v in row] for row in base],
            'x1': mid[0].round(2).tolist(), 'x2': mid[1].round(2).tolist(), 'unsure': round(self._unsure(), 4),
            'fast': self.cal['fast'].tolist(), 'slow': self.cal['slow'].tolist(), 'heat': self._heat(now)})

    def _keep_mesh(self, sample):
        """In a thread: adds the mesh to the file, the oldest one goes. An error only costs this mesh."""
        try:
            try:
                with open(self.meshes_path) as f:
                    meshes = list(json.load(f)['meshes'])
            except Exception:                          # none yet, or not readable
                meshes = []
            with open(self.meshes_path + '.new', 'w') as f:
                json.dump({'version': 1, 'meshes': (meshes + [sample])[-MESHES:]}, f, separators=(',', ':'))
            os.replace(self.meshes_path + '.new', self.meshes_path)
        except Exception:
            logging.exception('dynamic_bed_mesh: could not keep the mesh')

    def _check(self, prev, px, py, z, at):
        """Run time check (ADR-036): did the shape change between the last followed mesh and this one as predicted? A
        shift and a tilt are left out (homing and Z_TILT between prints). False if the module stopped."""
        xs, ys = prev['xs'], prev['ys']
        inside = ((px >= xs[0] - NEAR) & (px <= xs[-1] + NEAR) & (py >= ys[0] - NEAR) & (py <= ys[-1] + NEAR)
                  & (grid(xs, ys, prev['fresh'], px, py) > 0.999))   # an old point says nothing about the time between
        if inside.sum() < CHECK_POINTS:
            return True
        qx, qy, at = px[inside], py[inside], at[inside]
        one = np.array([spread(self.cal, row, qx, qy) for row in self.cal['one']])
        two = np.array([spread(self.cal, row, qx, qy) for row in self.cal['two']])
        x1 = np.array([grid(xs, ys, row, qx, qy) for row in prev['x1']])
        x2 = np.array([grid(xs, ys, row, qx, qy) for row in prev['x2']])
        moved = (one * (at[:, 0, :].T - x1)).sum(0) + (two * (at[:, 1, :].T - x2)).sum(0)
        moved = np.clip(moved, -spread(self.cal, self.cal['down'], qx, qy), spread(self.cal, self.cal['up'], qx, qy))
        seen = z[inside] - grid(xs, ys, prev['base'].ravel(), qx, qy)
        plane = np.c_[np.ones(len(qx)), qx - qx.mean(), qy - qy.mean()]
        level = lambda a: a - np.dot(plane, np.linalg.lstsq(plane, a, rcond=None)[0])
        moved, seen = level(moved), level(seen)
        size = float(np.sqrt((moved * moved).mean()))
        if size < CHECK_MM:
            return True
        if self._beyond(x1, x2) or self._beyond(at[:, 0, :].T, at[:, 1, :].T):
            logging.info('dynamic_bed_mesh check: left out, the bed was warm for longer than the calibration measured')
            return True
        share = float((seen * moved).sum() / (moved * moved).sum())
        ok = CHECK_LOW <= share <= CHECK_HIGH
        self.strikes = 0 if ok else self.strikes + 1
        self.state.update(checked=round(share, 2), strikes=self.strikes)
        text = ('dynamic_bed_mesh check: %d %% of the predicted change of shape (%.3f mm) happened, %s' %
                (round(share * 100), size, 'as expected' if ok else 'miss %d of %d' % (self.strikes, STRIKES)))
        logging.info(text)
        if self.strikes < STRIKES:
            self.gcode.respond_info(text)
            return True
        if os.path.exists(self.path):
            os.replace(self.path, self.path + '.old')  # it no longer fits this bed
        self.cal, self.lo, self.hi, self.prev, self.strikes = None, None, None, None, 0
        self.state.update(active=False, covered=[], strikes=0,
                          reason='no calibration: the bed moved unlike the prediction %d times, run K2_DYNAMIC_BED_MESH_CALIBRATE again' % STRIKES)
        self.gcode.respond_info(text + '; dynamic_bed_mesh is off until K2_DYNAMIC_BED_MESH_CALIBRATE measures the bed again')
        return False

    def _lag(self, tr, px, py):
        """How far x2 is off at this mesh, per part (C), read from its shape (ADR-054): after a long print and a pause the
        time alone is a poor guess. The shape a bed has after being warm for 2 min to 10 h is compared with the mesh. The
        better the best one fits than the time does, the more it counts. Only fresh points are used, and only if they show
        enough of the dome: a small mesh in the middle looks alike cold and warm. Zeros: the time stands."""
        cal, none = self.cal, np.zeros(len(self.cal['slow']))
        heat = self.last[1] - cal['cold']
        if cal['rest'] is None or heat < STILL_COLD or not self.heater.get_temp(self.last[0])[1]:
            return none
        fresh = tr['fresh'] > 0.999
        px, py, one, two, x1 = px[fresh], py[fresh], tr['one'][:, fresh], tr['two'][:, fresh], tr['x1'][:, fresh]
        if len(px) < CHECK_POINTS or not self._beyond(x1, tr['x2'][:, fresh]):   # after a cold start the time is right
            return none
        plane = np.c_[np.ones(len(px)), px - px.mean(), py - py.mean()]
        level = lambda a: a - np.dot(plane, np.linalg.lstsq(plane, a, rcond=None)[0])
        rms = lambda a: float(np.sqrt((a * a).mean()))
        x2, soaks = tr['x2'][:, fresh].mean(1) - cal['cold'], warmed(cal['fast'], cal['slow'])
        slow = level(two.T)                            # points x parts: the shape per C of x2
        clear = rms(np.dot(slow, heat * (soaks[-1] - soaks[EARLY]))) * math.sqrt(len(px))
        if clear < ENOUGH:
            logging.info('dynamic_bed_mesh: the %d fresh points show too little of the shape to tell how warm the bed is '
                         '(%.3f of %.2f mm)', len(px), clear, ENOUGH)
            return none
        seen = level(tr['base'].ravel()[fresh] - spread(cal, cal['rest'], px, py) - (one * (x1 - cal['cold'])).sum(0))
        by_time = rms(seen - np.dot(slow, x2))
        by_mesh, best = min(((rms(seen - np.dot(slow, heat * s)), i) for i, s in enumerate(soaks)))
        if by_mesh > FITS or by_mesh >= by_time:
            logging.info('dynamic_bed_mesh: the mesh does not tell how warm the bed is (off by %.4f mm, by time %.4f)', by_mesh, by_time)
            return none
        lag = (1. - (by_mesh / by_time) ** 2) * (heat * soaks[best] - x2)
        most = float(np.abs((tr['two'] * (lag * (1. - np.exp(-LAG_S / cal['slow'])))[:, None]).sum(0)).max())
        lag = lag * min(1., LAG_MAX / max(most, 1e-9))
        logging.info('dynamic_bed_mesh: by its shape the bed was warm for %.0f min (off by %.4f mm, by time %.4f), changes the '
                     'prediction for %.0f min by up to %.4f mm', SOAKS[best], by_mesh, by_time, LAG_S / 60., min(most, LAG_MAX))
        return lag

    def _beyond(self, x1, x2):
        """Was the bed warm for longer at this mesh than in the calibration, or cooling? What it does then is only
        extrapolated and proves nothing about the calibration (ADR-052). The longer it is warm, the closer x2 is to x1."""
        cold = min(c['low'] for c in self.cal['covered'])
        x1, x2 = x1.mean(1) - cold, x2.mean(1) - cold
        return bool(((x2 > STILL_COLD) & (x2 > MORE * self.cal['soaked'] * x1)).any())

    def _partial(self, now):
        """Why a mesh with old points can't be followed (yet), or None. Creality's own mesh probes only the cells around the
        print, before the print starts; the old points don't matter if the print stays inside the fresh ones."""
        tr = self.track
        if tr['fits']:
            return None
        some = 'only %d of %d points are fresh' % (tr['fresh'].sum(), tr['fresh'].size)
        known = self.printer.lookup_object('exclude_object', None)
        objects = [] if known is None or not self._printing(now) else known.get_status(now).get('objects') or []
        if not objects:
            return 'waiting: %s, the print area is not known' % some
        if not all(o.get('polygon') for o in objects):
            return 'not followed: %s and an object has no outline' % some
        fresh = tr['fresh'].reshape(tr['shape']) > 0.
        for o in objects:                              # the cells each object lies in (outside the mesh: the edge value)
            (i0, i1), (j0, j1) = [cells(axis, [q[k] for q in o['polygon']]) for k, axis in ((0, tr['xs']), (1, tr['ys']))]
            if not fresh[j0:j1 + 1, i0:i1 + 1].all():
                return 'not followed: %s and the print reaches others' % some
        return None

    def _correction(self):
        """How far each point has moved since it was probed (mm), within the limits of the calibration."""
        tr, mid = self.track, (self.lo + self.hi) / 2.
        delta = (tr['one'] * (mid[0][:, None] - tr['x1'])).sum(0) + (tr['two'] * (mid[1][:, None] - tr['x2'])).sum(0)
        gone = np.exp(-max(self.last[0] - tr['since'], 0.) / self.cal['slow'])   # a wrong x2 at the mesh fades: the bed catches up
        delta = delta + (tr['two'] * (tr['lag'] * (gone - 1.))[:, None]).sum(0)
        return np.clip(delta, -tr['down'], tr['up'])

    def _apply(self, now):
        """Brings the active mesh up to date, or says in the status why not."""
        tr = self.track
        if self.bed_mesh.get_mesh() is not tr['mesh']:
            self._drop('mesh replaced')
            return
        partial = tr['partial'] = self._partial(now)
        if partial:
            self._take_back(now)
            self.state.update(active=False, reason=partial)
            return
        outside = self._outside(now)
        if outside:                                    # what is applied stays: a jump back could be worse
            self.state.update(active=False, reason='held: ' + outside)
            return
        delta = self._correction()
        largest = float(np.abs(delta).max())
        if not self.applied and largest < SMALL:
            self.state.update(active=False, reason='waiting: the bed has moved less than %.2f mm' % SMALL, largest=round(largest, 4))
            return
        if self.applied and self.sent is not None and np.abs(delta - self.sent).max() < CHANGE:
            return
        self._send(self._ramp(delta, now))
        self.state.update(active=True, reason='following')
        self._shown()

    def _ramp(self, delta, now):
        """The way to delta in small steps during a print: switched on late, or after a pause, it has a lot to catch up."""
        if not self._printing(now):
            return delta
        sent = self.sent if self.applied else np.zeros(delta.size)
        return sent + np.clip(delta - sent, -RAMP, RAMP)

    def _take_back(self, now):
        """The probed mesh again, in small steps during a print."""
        if self.applied:
            left = self._ramp(np.zeros(self.sent.size), now)
            if left.any():
                self._send(left)
            else:
                self._unapply(self.track)
        self._shown()

    def _shown(self):
        """The applied correction for the status: the middle of the bed and the largest one."""
        sent = self.sent if self.applied else np.zeros(self.track['base'].size)
        self.state.update(middle=round(float(sent[self.track['middle']]), 4), largest=round(float(np.abs(sent).max()), 4))

    def _send(self, delta):
        """Writes base + delta into the active mesh; this is the only place that changes it for following."""
        tr = self.track
        new = tr['base'] + delta.reshape(tr['shape'])
        if not np.isfinite(new).all():
            raise ValueError('invalid correction')
        tr['mesh']._sample(new.tolist())
        self.bed_mesh.update_status()
        self.applied, self.sent = True, delta

    def _unapply(self, tr):
        """Writes the probed mesh back."""
        if self.applied:
            tr['mesh']._sample(tr['base'].tolist())
            self.bed_mesh.update_status()
        self.applied = False

    def _drop(self, reason, restore=False):
        """Stops following; the mesh is kept in prev for the next run time check."""
        tr, self.track = self.track, None
        if tr is not None:
            self.prev = dict({k: tr[k] for k in ('xs', 'ys', 'base', 'x1', 'x2', 'fresh', 'lag', 'plate')}, gone=0.)
        if tr is not None and (restore or self.bed_mesh.get_mesh() is tr['mesh']):
            try:
                self._unapply(tr)
            except Exception:
                logging.exception('dynamic_bed_mesh: could not restore the mesh')
        self.applied = False
        self.state.update(active=False, reason=reason, middle=0., largest=0.)

    # ---------------------------------------------------------- timer, files
    # _tick runs every TICK seconds and does everything that is not a direct answer to a probe, a mesh or a command.

    def _tick(self, eventtime):
        """The timer. It must never raise an error and always returns the time of the next call."""
        if self.errors >= ERRORS and self.held is None:
            return self.reactor.NEVER
        try:
            if self.held is not None:
                self._let_go(eventtime)
            if self.errors >= ERRORS:
                return eventtime + TICK
            return self._work(eventtime)
        except Exception as e:                         # an error in a timer would shut Klipper down
            self._fail(e)
            return eventtime + TICK

    def _work(self, eventtime):
        """One step of the timer: calibration, warmth, mesh, files."""
        if self.rec is not None:
            self._record_temp(eventtime)
        if self.fit_result is not None:
            self._fit_done(self.fit_result)
        if self.reported is not None:
            text, self.reported = self.reported, None
            self.gcode.respond_info(text)
        if self.cal is None:
            return eventtime + TICK
        if self.lo is None:
            temp = self._measured(eventtime)
            if temp is None:
                return eventtime + 1.
            self._restore(eventtime, temp)
            self.state['reason'] = 'no fresh mesh yet' if self.hooked else 'no probe to hook (firmware changed?)'
        self._advance(eventtime)
        self.state['unsure'] = round(self._unsure(), 4)
        x1, x2 = (self.lo + self.hi) / 2.
        self.state['long_warm'] = self._beyond(x1[:, None], x2[:, None])
        if self.track is not None:
            self.state['mesh_age'] = round((eventtime - self.track['time']) / 60., 1)
            if eventtime >= self.next_apply and (self.enabled or self.applied):
                self.next_apply = eventtime + APPLY
                if self.enabled:
                    self._apply(eventtime)
                else:                                  # switched off during a print
                    self._take_back(eventtime)
        heated = bool(self.heater.get_temp(eventtime)[1])
        if eventtime >= self.next_save or heated != self.heated:   # the time since the file counts as not heated
            self.next_save, self.heated = eventtime + (SAVE if heated else SAVE_OFF), heated
            self._save(eventtime, BACKGROUND)
        if self.sample is not None and eventtime >= self.sample[0] and not (self.collector and self.collector.is_alive()):
            sample, self.sample = self.sample[1], None
            self.collector = threading.Thread(target=self._keep_mesh, args=(sample,), daemon=True)
            self.collector.start()
        if self.logs and eventtime >= self.next_log:
            self.next_log = eventtime + SAVE
            self._log(eventtime)
        return eventtime + TICK

    def _save(self, now, background=False):
        """The state file: warmth, clock time and the followed mesh, so a restart or a power cut loses nothing."""
        if self.begin is not None:                     # the file is still the better past, and the clock may not be set yet
            return
        rows = [r for r in self.recent if r[0] >= now - AVG_S]
        temp, off = self._level(rows)
        temp = self.last[1] if off == JUMP else temp   # a bed that really changes: the last reading
        airs = [r[2] for r in rows[-12:] if r[2] is not None]
        last = self.track if self.track is not None else self.prev     # for the run time check after a restart
        keep = self.pending                            # not continued yet: stays in the file
        if self.track is not None:
            sent = self.sent if self.applied else np.zeros(self.track['base'].size)
            last = dict(self.track, gone=now - self.track['since'])
            keep = dict(last, print=self._printing(now), delta=sent) if self.enabled and not self._partial(now) else None
        if keep is not None and keep['print']:
            last = keep
        else:
            keep = None
        text = json.dumps({
            'print': keep and keep['print'], 'delta': keep and keep['delta'].tolist(),
            'version': STATE_VERSION, 'wall': wall(), 'temp': temp, 'offset': self.offset,
            'air': sum(airs) / len(airs) if airs else None, 'fade': self.fade, 'fast': self.cal['fast'].tolist(),
            'slow': self.cal['slow'].tolist(), 'lo': self.lo.tolist(), 'hi': self.hi.tolist(), 'misses': self.strikes,
            'heat': self._heat(now), 'plate': last and last.get('plate'),
            'limit': (last or {}).get('limit', self.limit),
            'prev': None if last is None else {k: np.asarray(last[k]).tolist() for k in ('xs', 'ys', 'base', 'x1', 'x2', 'fresh', 'lag', 'gone')}})
        if self.writer is not None and self.writer.is_alive():
            if background:
                self.next_save = now + TICK            # the disk is slow: again at the next step
                return
            self.writer.join(2.)
        if background:
            self.writer = threading.Thread(target=self._write, args=(text,), daemon=True)
            self.writer.start()
        else:
            self._write(text)

    def _write(self, text):
        """Whole or not at all, also when the power is cut (that is how a K2 is switched off)."""
        try:
            with open(self.state_path + '.new', 'w') as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(self.state_path + '.new', self.state_path)
        except Exception as e:
            logging.warning('dynamic_bed_mesh: could not save the state: %s', e)

    def _log(self, now):
        """A line per minute for finding problems, only with log: True."""
        temp, target = self.heater.get_temp(now)
        s = self.state
        line = '%.0f,%.2f,%.0f,%d,%d,%.1f,%.4f,%.4f,%.4f,%s\n' % (
            wall(), temp, target, self.enabled, s['active'], s['mesh_age'], s['middle'], s['largest'], s['unsure'] or 0.,
            s['reason'].replace(',', ';'))
        try:
            new = not os.path.exists(self.log_path) or os.path.getsize(self.log_path) > LOG_MAX
            with open(self.log_path, 'w' if new else 'a') as f:
                if new:
                    f.write('time,bed,target,enabled,active,mesh_age_min,middle_mm,largest_mm,unsure_mm,reason\n')
                f.write(line)
        except Exception:
            pass

    # ----------------------------------------------------------- calibration
    # K2_DYNAMIC_BED_MESH_CALIBRATE heats the bed and probes one mesh after the other. After each one a thread calculates
    # (_assess, _fit); the result comes back in the timer (_fit_done), which asks for one more mesh or ends the run.

    def _record_temp(self, now):
        """Adds the temperatures now to the recording; notes when the bed has reached its target."""
        temp, target = self.heater.get_temp(now)
        chamber = None if self.chamber is None else self.chamber.get_status(now).get('temperature')
        rec = self.rec
        rec['temps'].append([round(now, 1), round(temp, 2), target, chamber, None])
        if rec['start'] is None and temp >= rec['bed'] - 1.:
            rec['start'] = now

    def _record_mesh(self, xs, ys, base, when, started, now):
        """Adds a full mesh with its probe times to the recording and has it assessed."""
        rec = self.rec
        if rec['x'] is None:
            rec['x'], rec['y'] = [round(float(v), 3) for v in xs], [round(float(v), 3) for v in ys]
        if len(xs) != len(rec['x']) or len(ys) != len(rec['y']):
            logging.warning('dynamic_bed_mesh: a %dx%d mesh is not recorded, the recording has %dx%d', len(xs), len(ys),
                            len(rec['x']), len(rec['y']))
            return
        t = [None if not np.isfinite(v) else round(float(v), 1) for v in when]
        rec['meshes'].append({'start': started if started is not None else now, 'end': now, 'z': base.tolist(),
                              't': [t[j * len(xs):(j + 1) * len(xs)] for j in range(len(ys))]})
        self.state['recorded'] = len(rec['meshes'])
        self._assess(now)

    def _assess(self, now, stop=False):
        """After a mesh, in its own thread so Klipper keeps running: is that enough? (stop: no further mesh in any case)"""
        rec = self.rec
        snap = dict(rec, temps=rec['temps'][:], meshes=rec['meshes'][:])
        last = rec['meshes'][-1] if rec['meshes'] else None
        late = last is None or now + 1.1 * (last['end'] - last['start']) > self.deadline
        stop = stop or late and len(rec['meshes']) >= self.fewest
        self.state['calibrating'] = 'wait'
        self.fitting = threading.Thread(target=self._fit, args=(snap, self.models, stop), daemon=True)
        self.fitting.start()

    def _keep_record(self, rec, result):
        """Keeps the raw recording and how it ended next to the calibration, to look at it later (REPORT=1)."""
        try:
            rec = dict(rec, result=result)
            with open(self.record_path + '.new', 'w') as f:
                json.dump(rec, f)
            os.replace(self.record_path + '.new', self.record_path)
        except Exception:
            logging.exception('dynamic_bed_mesh: could not save the recording')

    def _replay(self, rec, now):
        """The bed's past from the recording: it started as warm as the chamber (a calibration starts cold), so settled there,
        then every recorded temperature and the time since. Else it stays as _restore() left it."""
        rows = [r for r in (rec or {}).get('temps', []) if r[0] <= now]
        if not rows or rows[0][3] is None or abs(rows[0][1] - rows[0][3]) > EVEN:
            return
        x = self._settled(rows[0][1])
        for (t0, before), (t1, temp) in zip([(r[0], r[1]) for r in rows], [(r[0], r[1]) for r in rows[1:]]):
            if t1 > t0:
                self._step(x, t1 - t0, before, temp)
        temp = self.heater.get_temp(now)[0]
        if now > rows[-1][0]:
            self._step(x, now - rows[-1][0], rows[-1][1], temp)
        self.lo, self.hi = x.copy(), x.copy()
        self.last, self.recent, self.history = (now, temp), [(now, temp, self._air(now))], [(now, x.copy())]
        self.begin = self.saved = None
        self.next_save = 0.                            # into the state file at the next step, in case of a restart
        logging.info('dynamic_bed_mesh: the bed past taken from the recording (started at %.1f C)', rows[0][1])

    def _fit(self, rec, models, stop):
        """In the thread: the verdict on the meshes and, if they are enough, the calibration."""
        try:
            verdict = judge(rec, models, stop)
            cal = build(rec, model=models[len(rec['meshes'])]) if verdict['passed'] else None
            if cal is not None:
                checked(cal)                           # before it replaces the file of one that works
            self.fit_result = (rec, verdict, cal)
        except Exception as e:
            logging.exception('dynamic_bed_mesh: calibration')
            self.fit_result = (rec, {'done': True, 'passed': False, 'reason': 'error: %s' % (e,)}, None)

    def _fit_done(self, result):
        """The verdict on the meshes so far. A calibration that worked before stays if this one doesn't."""
        rec, verdict, cal = result
        self.fit_result, self.fitting = None, None
        if self.rec is None:                           # cancelled meanwhile
            return
        logging.info('dynamic_bed_mesh: after %d meshes: %s', len(rec['meshes']), verdict['reason'])
        if not verdict['done']:
            self.state['calibrating'] = 'mesh'
            self.gcode.respond_info('dynamic_bed_mesh: mesh %d, %s' % (len(rec['meshes']), verdict['reason']))
            return
        self.rec, self.models = None, {}
        self._keep_record(rec, verdict['reason'])
        now = self.reactor.monotonic()
        try:
            if cal is not None:
                with open(self.path + '.new', 'w') as f:
                    json.dump(cal, f, separators=(',', ':'))
                os.replace(self.path + '.new', self.path)
                if self.track is not None:
                    self._drop('new calibration', restore=True)
                self.cal = self._load(self.path)
                self.state['covered'] = [c['target'] for c in self.cal['covered']]
                self._restore(now, self.heater.get_temp(now)[0])
                self._replay(rec, now)
                self.prev, self.strikes = None, 0      # the state file still holds the old calibration's
                self.state.update(reason='no fresh mesh yet', strikes=0, checked=None)
            elif verdict.get('still') or (verdict.get('moves') and self.still is not None):
                self._no_longer(rec if verdict.get('still') else None, verdict['reason'])
            elif self.cal is None and self.still is None:
                self.state.update(active=False, reason='no calibration: ' + verdict['reason'])
        except Exception as e:
            logging.exception('dynamic_bed_mesh: could not use the calibration')
            verdict = dict(verdict, passed=False, reason='error: %s' % (e,))
            self.cal, self.lo, self.hi = None, None, None
            self.state.update(active=False, covered=[], reason='no calibration: ' + verdict['reason'])
        still = bool(verdict.get('still')) and self.still is not None
        text = 'calibration %s: %s' % ('PASSED' if verdict['passed'] else 'STILL' if still else 'NOT USED', verdict['reason'])
        if not verdict['passed'] and not still and (self.cal is not None or self.still is not None):
            text += '; the one from before stays'
        high = 0 if cal is None or not verdict['passed'] else sum(v > self.limit for v in cal['up'])
        if high:
            text += '; %d points move further than the module corrects (max_correction %.2f mm)' % (high, self.limit)
        self.state.update(calibrating='', result=text)
        self.gcode.respond_info('dynamic_bed_mesh ' + text)

    def _no_longer(self, rec, reason):
        """This run disproves what was stored: put it aside. rec: a cold run on which the bed hardly moved, that is stored."""
        if self.track is not None:
            self._drop('new calibration', restore=True)
        if os.path.exists(self.path):
            os.replace(self.path, self.path + '.old')
        self.cal, self.lo, self.hi, self.prev, self.strikes, self.still = None, None, None, None, 0, None
        self.state.update(active=False, covered=[], strikes=0, checked=None, unsure=None, reason='no calibration: ' + reason)
        if rec is not None:
            with open(self.path + '.new', 'w') as f:
                json.dump({'version': VERSION, 'source': rec['time'], 'still': rec['bed']}, f)
            os.replace(self.path + '.new', self.path)
            self.still = rec['bed']

    # --------------------------------------------------------------- command

    cmd_DYNAMIC_BED_MESH_help = ('Move the bed mesh along with the warming or cooling bed: DYNAMIC_BED_MESH [ENABLE=0|1] [PLATE=name] [MAX_CORRECTION=0.5] [TEST=0.05] '
                           '[RECORD=START TARGET=70 | RECORD=STOP | RECORD=CANCEL]')

    def cmd_DYNAMIC_BED_MESH(self, gcmd):
        """The console command: switch on or off, TEST, RECORD, REPORT; without anything it only says how it is."""
        test = gcmd.get_float('TEST', None, minval=0.01, maxval=0.2)
        if test is not None:
            return self._test(gcmd, test)
        record = gcmd.get('RECORD', None)
        if record is not None:
            return self._record_cmd(gcmd, record.upper())
        if gcmd.get_int('REPORT', 0, minval=0, maxval=1):
            return self._report_cmd(gcmd)
        plate, limit = gcmd.get('PLATE', None), gcmd.get_float('MAX_CORRECTION', None, minval=0., maxval=1.)
        if plate is not None:
            self.plate = (self._printing(self.reactor.monotonic()), plate or None)
        if limit is not None:                          # 0: the module's own
            self._set_limit(max(limit, LOWEST) if limit else CAP)
        enable = gcmd.get_int('ENABLE', None, minval=0, maxval=1)
        if enable is not None and self.cal is not None:
            self.enabled = bool(enable)
            self.state['enabled'] = self.enabled
            if self.track is not None:
                if self.enabled:
                    self.next_apply = 0.
                    self._guard(self._apply, self.reactor.monotonic())
                else:
                    self._guard(self._take_back, self.reactor.monotonic())
                    self.state.update(active=False, reason='switched off')
            elif self.enabled and self.lo is not None:
                self.state['reason'] = 'no fresh mesh yet'
        s = self.state
        gcmd.respond_info('dynamic_bed_mesh: %s, %s; middle %+.3f mm, largest %.3f mm, mesh %.1f min old, %d of %d probe times, '
                          'unknown past up to %s mm' % (
                              'on' if s['enabled'] else 'off', s['reason'], s['middle'], s['largest'], s['mesh_age'],
                              s['matched'], s['points'], '-' if s['unsure'] is None else '%.3f' % s['unsure']))

    def _report_cmd(self, gcmd):
        """REPORT=1: everything about this bed in one file to attach to a question. Nothing is sent anywhere."""
        now = self.reactor.monotonic()
        if self._printing(now):
            raise gcmd.error('dynamic_bed_mesh: no report during a print')
        if self.reporter is not None and self.reporter.is_alive():
            raise gcmd.error('dynamic_bed_mesh: the last report is still being written')
        version = self.printer.lookup_object('gcode_macro _K2_VERSION', None)
        mesh = self.printer.lookup_object('configfile', None)
        mesh = (mesh.get_status(now).get('settings', {}) if mesh is not None else {}).get('bed_mesh', {})
        report = {'version': 1, 'time': time.strftime('%Y-%m-%d %H:%M'),
                  'overrides': getattr(version, 'variables', {}).get('version'), 'status': dict(self.state),
                  'max_correction': self.limit, 'errors': self.errors, 'heat': self._heat(now),
                  'bed_mesh': {k: mesh[k] for k in ('mesh_min', 'mesh_max', 'probe_count', 'algorithm', 'fade_start', 'fade_end') if k in mesh}}
        self.reporter = threading.Thread(target=self._report, args=(report,), daemon=True)
        self.reporter.start()

    def _report(self, report):
        """In a thread: adds the files and writes the report. Chosen by name, so nothing private gets in by accident: no file
        names of prints (they are in the state file), no serial number, no addresses."""
        def read(path):
            try:
                with open(path) as f:
                    return json.load(f)
            except Exception:                          # not there or not readable: the report says so with null
                return None
        try:
            for name, path, key in MACHINE:
                found = read(path)
                report[name] = found.get(key) if isinstance(found, dict) else None
            record = read(self.record_path)
            if isinstance(record, dict):
                record.pop('note', None)               # free text
            report.update(calibration=read(self.path), calibration_old=read(self.path + '.old'), recording=record,
                          meshes=(read(self.meshes_path) or {}).get('meshes', []))
            with open(self.report_path + '.new', 'w') as f:
                json.dump(report, f, separators=(',', ':'))
            os.replace(self.report_path + '.new', self.report_path)
            self.reported = ('dynamic_bed_mesh: report written, %d kB. Download %s in Fluidd/Mainsail (configuration files) and attach '
                             'it to your question' % (os.path.getsize(self.report_path) // 1000 + 1, os.path.basename(self.report_path)))
        except Exception as e:
            logging.exception('dynamic_bed_mesh: could not write the report')
            self.reported = 'dynamic_bed_mesh: could not write the report: %s' % (e,)

    def _record_cmd(self, gcmd, record):
        """RECORD=START, STOP or CANCEL."""
        if record == 'START':
            if self.rec is not None or self.fitting is not None:
                raise gcmd.error('dynamic_bed_mesh: a recording or its calculation is still running')
            target = gcmd.get_float('TARGET', minval=30., maxval=130.)
            few, limit = effort(target)
            self.fewest = few if gcmd.get('LIMIT', None) is None else 0   # slow meshes: the fewest that can be enough still fit
            limit = gcmd.get_float('LIMIT', limit, minval=10.)
            self.models, self.deadline = {}, self.reactor.monotonic() + 60. * limit
            self.state.update(calibrating='mesh', recorded=0, result='')
            self.rec = {'script': 'dynamic_bed_mesh', 'time': time.strftime('%Y-%m-%d %H:%M'), 'note': gcmd.get('NOTE', ''),
                        'bed': target, 'x': None, 'y': None, 'start': None, 'temps': [], 'meshes': [], 'log': []}
            self._record_temp(self.reactor.monotonic())
            gcmd.respond_info('dynamic_bed_mesh: recording for a bed at %.0f C, at least %d full meshes, %.0f min at most unless these take longer' % (target, few, limit))
        elif record == 'STOP':
            if self.rec is None:
                raise gcmd.error('dynamic_bed_mesh: no recording is running')
            if self.fitting is not None:
                raise gcmd.error('dynamic_bed_mesh: still calculating')
            gcmd.respond_info('dynamic_bed_mesh: %d meshes recorded, calculating (the result follows in a moment)' % len(self.rec['meshes']))
            self._assess(self.reactor.monotonic(), stop=True)
        elif record == 'CANCEL':
            if self.rec is not None:
                if self.rec['meshes'] and self.cal is None and self.still is None:   # else the one of the calibration in use stays
                    self._keep_record(self.rec, 'cancelled')
                self.rec, self.models = None, {}
                self.state.update(calibrating='', result='cancelled')
                gcmd.respond_info('dynamic_bed_mesh: recording cancelled, nothing calculated')
        else:
            raise gcmd.error('dynamic_bed_mesh: RECORD=START, STOP or CANCEL')

    def _test(self, gcmd, d):
        """Raises the active mesh by d mm for a moment and checks that the toolhead follows, i.e. that Creality's C code
        reads the buffer _sample() writes. The nozzle stays TEST_Z mm above the bed, nothing is heated."""
        now = self.reactor.monotonic()
        bed_mesh, toolhead = self.printer.lookup_object('bed_mesh'), self.printer.lookup_object('toolhead')
        stats, mesh = self.printer.lookup_object('print_stats', None), bed_mesh.get_mesh()
        if mesh is None:
            raise gcmd.error('dynamic_bed_mesh test: no active mesh, load or probe one first')
        if self.applied or (self.enabled and self.track is not None):
            raise gcmd.error('dynamic_bed_mesh test: turn following off first (DYNAMIC_BED_MESH ENABLE=0)')
        if stats is not None and stats.get_status(now).get('state') in ('printing', 'paused'):
            raise gcmd.error('dynamic_bed_mesh test: not during a print')
        if 'xyz' not in toolhead.get_status(now).get('homed_axes', ''):
            raise gcmd.error('dynamic_bed_mesh test: home first (G28)')
        factor = bed_mesh.get_z_factor(TEST_Z)
        if factor < 0.5:
            raise gcmd.error('dynamic_bed_mesh test: the mesh is faded out at Z%.0f (fade_start)' % TEST_Z)
        p = mesh.get_mesh_params()
        x, y = (p['min_x'] + p['max_x']) / 2., (p['min_y'] + p['max_y']) / 2.
        side = x + 20. if x + 20. <= p['max_x'] else x - 20.
        base = [[float(v) for v in row] for row in probed(mesh)]

        def visit():                                   # away and back, so the move to (x, y) is really computed
            self.gcode.run_script_from_command('G90\nG1 Z%.3f F600\nG1 X%.3f Y%.3f F6000\nG1 X%.3f Y%.3f F6000\nM400'
                                               % (TEST_Z, side, y, x, y))
            return toolhead.get_position()[2], mesh.calc_z(x, y)

        before = visit()
        try:
            mesh._sample((np.array(base) + d).tolist())
            raised = visit()
        finally:
            mesh._sample(base)
            bed_mesh.update_status()
        after = visit()
        want = d * factor
        moved, calc = raised[0] - before[0], raised[1] - before[1]
        back, calc_back = after[0] - before[0], after[1] - before[1]
        ok = abs(moved - want) <= TEST_OK and abs(calc - d) <= TEST_OK and abs(back) <= TEST_OK and abs(calc_back) <= TEST_OK
        verdict = ('PASSED: the printer follows the changed mesh' if ok else
                   'FAILED: the printer does not follow, the module must not be used' if abs(moved) <= TEST_OK else
                   'FAILED: unexpected heights, the module must not be used')
        gcmd.respond_info('dynamic_bed_mesh test at X%.1f Y%.1f Z%.1f, mesh raised by %.3f mm: Z position %+.4f mm (expected %+.4f), '
                          'calc_z %+.4f mm; after putting it back: Z position %+.4f, calc_z %+.4f. %s'
                          % (x, y, TEST_Z, d, moved, want, calc, back, calc_back, verdict))
        logging.info('dynamic_bed_mesh: test %s', 'passed' if ok else 'failed')

    def get_status(self, eventtime=None):
        """What the macros see as printer.dynamic_bed_mesh."""
        up_to = None if self.cal is None else max(c['target'] for c in self.cal['covered']) + self.tolerance
        tr = self.track                                # ready: it took the active mesh and moves it along where the print is
        ready = self.enabled and tr is not None and (tr['fits'] or tr.get('partial', '') is None)
        still_to = None if self.still is None else self.still + self.tolerance
        return dict(self.state, up_to=up_to, still_to=still_to, ready=ready)   # the highest bed target it can follow / the bed is still (C)


# ----------------------------------------------------------------- model
# A point moves by its share of one warmth: z = base + share * ((1 - mix) * x1 + mix * x2), x1 follows the bed temperature
# with the time constant fast, x2 follows x1 with slow (as devtools bed_measure.py, which measured it).

def warmth(temps, fast, slow):
    """(t, x1, x2) over a recording's temperatures, both starting at 0 (fast, slow in minutes)."""
    t, bed = [r[0] for r in temps], [r[1] - temps[0][1] for r in temps]
    x1, x2 = [0.0], [0.0]
    for i in range(1, len(t)):
        dt = (t[i] - t[i - 1]) / 60.
        x1.append(x1[-1] + ((bed[i] + bed[i - 1]) / 2. - x1[-1]) * (1. - math.exp(-dt / fast)))
        x2.append(x2[-1] + ((x1[-1] + x1[-2]) / 2. - x2[-1]) * (1. - math.exp(-dt / slow)))
    return np.array(t), np.array(x1), np.array(x2)


def surface(xs, ys):
    """Smooth patterns over the bed (points x terms, up to the 4th degree); None for a coarse grid."""
    if min(len(xs), len(ys)) < 7:
        return None
    u, v = np.meshgrid(np.linspace(-1, 1, len(xs)), np.linspace(-1, 1, len(ys)))
    return np.array([(u ** i * v ** j).ravel() for i in range(5) for j in range(5 - i)]).T


def fit(z, t, ok, temps, smooth=None):
    """The mean of all curves that fit, weighted by how well (z, t, ok: points x meshes)."""
    n = np.maximum(ok.sum(1, keepdims=True), 1)
    mean = lambda a: (a * ok).sum(1, keepdims=True) / n
    flat = lambda a: (a - mean(a)) * ok
    zc, fits = flat(z), []
    for fast, slow in itertools.product(FAST, SLOW):
        clock, x1, x2 = warmth(temps, fast, slow)
        a, b = np.interp(t, clock, x1), np.interp(t, clock, x2)
        for mix in MIX:
            f = (1 - mix) * a + mix * b
            m = flat(f)
            weight = np.maximum((m * m).sum(1), 1e-9)
            share = (m * zc).sum(1) / weight
            fits.append((((zc - share[:, None] * m) ** 2).sum(), (fast, slow, mix), f, share, weight))
    fits.sort(key=lambda one: one[0])
    best = fits[0][0]
    noise = max(best / max(ok.sum() - 2 * len(z) - 3, 1), 1e-12)
    onto = None if smooth is None else np.dot(smooth, np.linalg.pinv(smooth))
    parts, total = {}, 0.0
    for left, (fast, slow, mix), f, share, weight in fits:
        likely = math.exp((best - left) / 2 / noise)
        if likely < 0.01:
            break
        if onto is not None:
            # A plate bends smoothly, the noise doesn't (James-Stein towards the smooth pattern).
            even = np.dot(onto, share)
            rough = ((share - even) ** 2).sum() / (len(share) - smooth.shape[1])
            share = even + max(0.0, 1 - noise * (1 / weight).mean() / max(rough, 1e-12)) * (share - even)
        base = (mean(z) - share[:, None] * mean(f))[:, 0]
        parts[fast, slow] = parts.get((fast, slow), 0) + likely * np.array([base, share * (1 - mix), share * mix])
        total += likely
    return {'form': fits[0][1], 'parts': {k: v / total for k, v in parts.items()}, 'scatter': math.sqrt(noise)}


def predict(model, t, temps):
    """Height of every point at the times t (points x meshes) according to the model."""
    z = np.zeros_like(t)
    for (fast, slow), (base, one, two) in model['parts'].items():
        clock, x1, x2 = warmth(temps, fast, slow)
        z += base[:, None] + one[:, None] * np.interp(t, clock, x1) + two[:, None] * np.interp(t, clock, x2)
    return z


def calibrate(z, t, temps, smooth=None):
    """(model, ok): the fit without single wild measurements (at most two per point)."""
    ok = np.ones_like(z)
    for _ in range(3):
        model = fit(z, t, ok, temps, smooth)
        off = np.abs(z - predict(model, t, temps)) * ok
        wild = off.max(1) > WILD
        if not wild.any():
            break
        ok[np.flatnonzero(wild), off.argmax(1)[wild]] = 0
    return model, ok


def arrays(rec):
    """z and t (points x meshes); a missing probe time is taken from the other meshes."""
    z = np.array([np.ravel(m['z']) for m in rec['meshes']], float).T
    t = np.array([[np.nan if v is None else v for v in np.ravel(np.array(m['t'], dtype=object))] for m in rec['meshes']], float).T
    start = np.array([m['start'] for m in rec['meshes']], float)
    missing = np.isnan(t)
    if missing.any():
        after = t - start
        usual = np.array([np.median(a[~np.isnan(a)]) if (~np.isnan(a)).any() else 120.0 for a in after])
        t = np.where(missing, usual[:, None] + start, t)
    return z, t


def worst(r):
    """(largest, RMS) of the differences r."""
    return float(np.abs(r).max()), float(np.sqrt((r * r).mean()))


def number(value):
    """A number from a JSON file; float() alone would also take true and "50"."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError('%r is not a number' % (value,))
    return float(value)


def still_to(cal):
    """The bed target up to which this bed hardly moves (C), None for a file with a real calibration."""
    if 'still' not in cal:
        return None
    try:
        still = number(cal['still'])
    except ValueError:
        still = 0.
    if not 0. < still <= HOTTEST:
        raise ValueError('broken calibration file: still')
    return still


def checked(cal):
    """A calibration file as arrays. Raises ValueError with the reason if it holds anything build() would not write."""
    def need(ok, what):
        if not ok:
            raise ValueError('broken calibration file: ' + what)
    try:
        parts = cal['parts']
        xs, ys, up, down = [np.array(cal[k], float) for k in ('x', 'y', 'up', 'down')]
        fast, slow = [np.array([number(p[k]) for p in parts]) for k in ('fast', 'slow')]
        one, two = [np.array([p[k] for p in parts], float) for k in ('one', 'two')]
        covered = [{k: number(c[k]) for k in ('target', 'low', 'high')} for c in cal['covered']]
        rest = np.array(cal['rest'], float) if 'rest' in cal else None   # files from before ADR-054 have none
        cold, minutes = number(cal.get('cold', 0.)), number(cal.get('minutes', MINUTES))
    except KeyError as e:
        raise ValueError('broken calibration file: %s is missing' % (e,))
    except (TypeError, ValueError, AttributeError) as e:
        raise ValueError('broken calibration file: %s' % (e,))
    for name, axis in (('x', xs), ('y', ys)):
        need(axis.ndim == 1 and len(axis) > 1 and np.isfinite(axis).all() and (np.diff(axis) > 0.).all(), '%s does not rise from point to point' % name)
    n = len(xs) * len(ys)
    need(len(parts) and one.shape == two.shape == (len(parts), n) and up.shape == down.shape == (n,), 'arrays do not match the %d x %d grid' % (len(xs), len(ys)))
    need(np.isfinite(one).all() and np.isfinite(two).all(), 'shares with invalid numbers')
    need(rest is None or rest.shape == (n,) and np.isfinite(rest).all(), 'shape of the cold bed')
    need(all(FAST[0] <= f <= FAST[-1] for f in fast) and all(SLOW[0] <= s <= SLOW[-1] for s in slow), 'time constants')
    need(covered and all(0. < c['target'] <= HOTTEST and -HOTTEST <= c['low'] <= c['high'] <= HOTTEST for c in covered), 'covered range')
    need(abs(cold) <= HOTTEST and 0. < minutes <= SOAKS[-1], 'cold or minutes')
    need(all(0. < v <= FARTHEST * SPARE + 0.01 for v in up) and all(0. < v <= CAP for v in down), 'limits up or down')
    need(np.abs((one + two).sum(0)).max() * max(c['high'] - c['low'] for c in covered) <= FARTHEST, 'a point would move more than %.0f mm' % FARTHEST)
    fast, slow = fast * 60., slow * 60.
    return {'x': xs, 'y': ys, 'one': one, 'two': two, 'up': up, 'down': down, 'covered': covered, 'rest': rest, 'cold': cold,
            'fast': fast, 'slow': slow, 'soaked': soaked(fast, slow, minutes * 60.)}


def soaked(fast, slow, seconds):
    """x2 / x1 per part (C above cold) after heating a cold bed for this long (heated in 150 s, as a K2 does)."""
    x1, x2 = np.zeros(len(fast)), np.zeros(len(fast))
    for t in np.arange(0., seconds, 10.):
        x1 = x1 + (min(1., t / 150.) - x1) * 10. / fast
        x2 = x2 + (x1 - x2) * 10. / slow
    return x2 / np.maximum(x1, 1e-9)


def warmed(fast, slow):
    """x2 (share of the bed's temperature above cold) per part after each of the times SOAKS at one temperature."""
    t, slow = np.array(SOAKS)[:, None] * 60., np.where(slow == fast, slow * 1.001, slow)
    return 1. - (slow * np.exp(-t / slow) - fast * np.exp(-t / fast)) / (slow - fast)


def hour(model, start, bed):
    """How far each point moves between the two times HOUR of a cold start (heated in 150 s, as a K2 does)."""
    temps = [[t, start + (bed - start) * min(1., t / 150.)] for t in np.arange(0., HOUR[1] + 11., 10.)]
    n = len(next(iter(model['parts'].values()))[0])
    p = predict(model, np.tile(np.array(HOUR), (n, 1)), temps)
    return p[:, 1] - p[:, 0]


def effort(bed):
    """(fewest meshes, minutes at most) of a calibration: a hotter bed moves further, the same error needs more meshes."""
    more = min(max(int(math.ceil((bed - HOT) / 10.)), 0), HOTTER)
    return FEW + more, LIMIT + 5. * more


def judge(rec, models, stop):
    """Are these meshes enough? (ADR-048) done: no further mesh; passed: the calibration is good. The next mesh is always
    predicted well, so it tells little; what counts is how much the last mesh still changed the prediction for an hour.
    The control: calibrated without the last CONTROL meshes, they must be predicted from a print's mesh (PRINT_MESH)."""
    n = len(rec['meshes'])
    more = lambda why, moves=False: {'done': stop, 'passed': False, 'moves': moves, 'reason': why + (', the time is up' if stop else ', one more')}
    if n >= 4:                                         # the fits before that are not used
        z, t = arrays(rec)
        for k in range(max(4, n - CONTROL), n + 1):
            if k not in models:
                models[k] = calibrate(z[:, :k], t[:, :k], rec['temps'], surface(rec['x'], rec['y']))[0]
    if rec.get('start') is None:
        return more('the bed is not at %.0f C yet' % rec['bed'])
    if n < effort(rec['bed'])[0]:
        return more('at least %d are needed' % effort(rec['bed'])[0])
    move = [hour(models[k], rec['temps'][0][1], rec['bed']) for k in (n - 1, n)]
    change, size = worst(move[1] - move[0])[0], worst(move[1])[0]
    if change > SURE:
        return more('it still changed the prediction by %.3f mm (at most %.2f)' % (change, SURE), size >= NEEDED)
    if size < NEEDED:
        began, chamber = rec['temps'][0][1], rec['temps'][0][3]
        if began > COLD or (chamber is not None and began - chamber > LEAD):
            return {'done': True, 'passed': False, 'reason': 'the bed was still warm at the start (%.0f C) and hardly moved any more, '
                    'start again with a cold bed' % began}
        return {'done': True, 'passed': False, 'still': True, 'reason': 'the bed moves only %.3f mm in an hour, nothing to correct' % size}
    p, late = predict(models[n - CONTROL], t, rec['temps']), slice(n - CONTROL, n)
    seen = z[:, late].mean(1) - z[:, PRINT_MESH]
    off, moved = worst(seen - p[:, late].mean(1) + p[:, PRINT_MESH])[1], worst(seen)[1]
    if off > max(MARGIN * moved, SCATTER):
        return more('the control is off by %.3f mm (RMS) of %.3f mm' % (off, moved), True)
    return {'done': True, 'passed': True, 'reason': '%d meshes, the last one changed the prediction for an hour by %.3f mm (the bed '
            'moves up to %.3f mm), control off by %.3f mm (RMS)' % (n, change, size, off)}


def build(rec, meshes=None, model=None):
    """Calibration file (version 2) from a recording: per curve the shares, per point the limits, the covered range."""
    z, t = arrays(rec)
    n = meshes or z.shape[1]
    if model is None:
        model = calibrate(z[:, :n], t[:, :n], rec['temps'], surface(rec['x'], rec['y']))[0]
    parts, total = [], 0
    for (fast, slow), (base, one, two) in sorted(model['parts'].items()):
        parts.append({'fast': fast, 'slow': slow, 'one': [round(float(v), 7) for v in one], 'two': [round(float(v), 7) for v in two]})
        clock, x1, x2 = warmth(rec['temps'], fast, slow)
        total = total + one[:, None] * x1[None, :] + two[:, None] * x2[None, :]
    rise = (total - np.minimum.accumulate(total, axis=1)).max(1)
    fall = (np.maximum.accumulate(total, axis=1) - total).max(1)
    up, down = rise * SPARE + 0.01, np.minimum(fall + DOWN, CAP)
    beds = [r[1] for r in rec['temps']]
    rest = sum(base for base, one, two in model['parts'].values())   # the model at the start of the recording
    return {'version': VERSION, 'source': rec.get('time', ''), 'note': rec.get('note', ''), 'meshes': n,
            'x': rec['x'], 'y': rec['y'], 'form': list(model['form']), 'scatter': round(model['scatter'], 5),
            'minutes': round((t[:, :n].max() - rec['temps'][0][0]) / 60., 1),   # how long the bed was warm (ADR-052)
            'cold': rec['temps'][0][1], 'rest': [round(float(v), 5) for v in rest],   # the bed before heating (ADR-054)
            'covered': [{'target': rec['bed'], 'low': round(min(beds), 1), 'high': round(max(beds), 1)}],
            'up': [round(float(v), 4) for v in up], 'down': [round(float(v), 4) for v in down], 'parts': parts}


def probed(mesh):
    """The probed values as the mesh was built from them (get_probed_matrix() rounds them to 6 digits)."""
    raw = getattr(mesh, 'probed_matrix', None)
    return raw if raw is not None else mesh.get_probed_matrix()


def snake(nx, ny):
    """Mesh index (row-major) of every probe in the order Klipper probes them: rows along X, every other row backwards."""
    order = []
    for j in range(ny):
        cols = range(nx) if j % 2 == 0 else range(nx - 1, -1, -1)
        order.extend(j * nx + i for i in cols)
    return np.array(order)


def cells(axis, values):
    """First and last index of the mesh lines around these positions."""
    low, high = np.clip([min(values), max(values)], axis[0], axis[-1])
    return int(np.searchsorted(axis, low, 'right')) - 1, int(np.searchsorted(axis, high, 'left'))


def spread(cal, values, px, py):
    """A value per calibration point, bilinear at the points (px, py); outside the calibrated area the edge value."""
    return grid(cal['x'], cal['y'], values, px, py)


def grid(xs, ys, values, px, py):
    """Values on the grid xs x ys (row-major), bilinear at the points (px, py); outside it the edge value."""
    v = np.asarray(values, float).reshape(len(ys), len(xs))
    fx = np.interp(px, xs, np.arange(len(xs)))
    fy = np.interp(py, ys, np.arange(len(ys)))
    i0 = np.minimum(np.floor(fx).astype(int), len(xs) - 2)
    j0 = np.minimum(np.floor(fy).astype(int), len(ys) - 2)
    a, b = fx - i0, fy - j0
    return ((1 - a) * (1 - b) * v[j0, i0] + a * (1 - b) * v[j0, i0 + 1] +
            (1 - a) * b * v[j0 + 1, i0] + a * b * v[j0 + 1, i0 + 1])


def load_config(config):
    return DynamicBedMesh(config)
