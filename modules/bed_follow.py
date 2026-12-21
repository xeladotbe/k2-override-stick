# Moves the active bed mesh along with the bed while it warms up or cools down (proof of concept, ADR-034)
#
# Every point of a freshly probed mesh moves by its own share of how the bed's warmth has changed since it was probed. The
# shares come from a calibration file the module makes itself from full meshes measured while the bed warms up
# (BED_FOLLOW RECORD=START / STOP). Only the interpolated mesh Klipper follows is changed: the probed values and the saved
# profiles stay as they were. Whenever the module can't predict the bed, it does nothing.
#
# [bed_follow]
# calibration: bed_follow.json     # next to printer.cfg unless the path is absolute
import itertools, json, logging, math, os, re, threading, time
import numpy as np

PROBE = re.compile(r'probe at ([-\d.]+),([-\d.]+) is z=([-\d.]+)')
TICK, APPLY, KEEP, SAVE = 5., 10., 7200., 60.  # seconds: warmth step, mesh update, history kept, state file and log
NEAR, FRESH = 1.0, 0.5                         # mm to a mesh point; share of the points that need a probe line
UNSURE = 0.01                                  # mm: what the bed's unknown past may change at most, else nothing is done
SMALL = 0.01                                   # mm: a correction below this is left out, a mesh scatters as much
COLDER = 5.                                    # C: a start this much colder than the measurement still counts as covered
EVEN, STILL, STILL_S = 2., 0.5, 600.           # bed this close to the chamber (C), changed less than this in STILL_S s
COOL_S = 10800.                                # s: an unheated bed in a closed printer cools at least this fast (it follows the chamber, about 100 min)
TEST_Z, TEST_OK = 3., 0.002                    # BED_FOLLOW TEST: nozzle height (mm) and the allowed difference (mm)
CHAMBER = 'temperature_sensor chamber_temp'
# Calibration (the same model as devtools/bed_movement/bed_measure.py)
FAST, SLOW = (2, 3, 4, 6, 8, 11, 15, 20), (20, 30, 45, 65, 90, 130, 200, 300)  # minutes
MIX = [i / 20. for i in range(-10, 21)]
WILD = 0.05                                    # mm: a single measurement this far off its point's curve is ignored
CAP, DOWN = 0.25, 0.02                         # mm: no point moves further up; how much lower than measured it may go
CONTROL, PRINT_MESH, MIN_CAL = 3, 1, 4         # meshes: the check's control at the end, a print's mesh, fewest to calibrate
MARGIN, NEEDED = 0.5, 0.02                     # follow must leave at most this share of the soak's error; less is no use
CHECK_MM, CHECK_POINTS = 0.01, 9               # run time check: predicted change of shape (RMS, mm) and points it needs
CHECK_LOW, CHECK_HIGH, STRIKES = 0.5, 1.5, 2   # share of the predicted movement that must happen; misses in a row to stop
VERSION, STATE_VERSION = 2, 1
wall = time.time                               # the time of day; the test replaces it


class BedFollow:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        path = config.get('calibration', 'bed_follow.json')
        if not os.path.isabs(path):
            path = os.path.join(os.path.dirname(self.printer.get_start_args()['config_file']), path)
        stem = os.path.splitext(path)[0]
        self.path, self.state_path, self.log_path = path, stem + '_state.json', stem + '_log.csv'
        self.record_path = stem + '_record.json'
        self.rec, self.fitting, self.fit_result, self.fit_rec = None, None, None, None
        self.prev, self.strikes = None, 0             # the last followed mesh, for the run time check (ADR-036)
        self.chamber_name = config.get('chamber_sensor', CHAMBER)
        self.tolerance = config.getfloat('target_tolerance', 3., minval=0.)
        self.enabled = config.getboolean('enable', False)
        self.cal = self.heater = self.chamber = self.bed_mesh = self.track = None
        self.lo = self.hi = None                  # warmth if the unknown past was as cold / as warm as it can have been
        self.last, self.history, self.recent = None, [], []
        self.probes, self.started, self.loading = [], None, False
        self.applied, self.next_apply, self.next_save = False, 0., 0.
        self.state = {'enabled': self.enabled, 'active': False, 'reason': 'starting', 'middle': 0., 'largest': 0.,
                      'unsure': None, 'mesh_age': 0., 'matched': 0, 'points': 0, 'covered': [], 'checked': None,
                      'strikes': 0}
        try:
            self.cal = self._load(path)
            self.state['covered'] = [c['target'] for c in self.cal['covered']]
        except Exception as e:
            self.state['reason'] = 'no calibration: %s' % (e,)
            logging.warning('bed_follow: %s', self.state['reason'])
        self.printer.register_event_handler('klippy:ready', self._ready)
        self.printer.register_event_handler('klippy:disconnect', self._disconnect)
        self.gcode = self.printer.lookup_object('gcode')
        self.gcode.register_command('BED_FOLLOW', self.cmd_BED_FOLLOW, desc=self.cmd_BED_FOLLOW_help)

    def _load(self, path):
        with open(path) as f:
            cal = json.load(f)
        if cal.get('version') != VERSION:
            raise ValueError('calibration version %s, expected %d' % (cal.get('version'), VERSION))
        xs, ys = np.array(cal['x'], float), np.array(cal['y'], float)
        n, parts = len(xs) * len(ys), cal['parts']
        one = np.array([p['one'] for p in parts], float)
        two = np.array([p['two'] for p in parts], float)
        up, down = np.array(cal['up'], float), np.array(cal['down'], float)
        covered = [{'target': float(c['target']), 'low': float(c['low']), 'high': float(c['high'])} for c in cal['covered']]
        if not parts or one.shape != (len(parts), n) or two.shape != one.shape or up.shape != (n,) or down.shape != (n,):
            raise ValueError('calibration arrays do not match the %d x %d grid' % (len(xs), len(ys)))
        if not covered or not all(np.isfinite(a).all() for a in (one, two, up, down)):
            raise ValueError('calibration without a covered range or with invalid numbers')
        return {'x': xs, 'y': ys, 'one': one, 'two': two, 'up': up, 'down': down, 'covered': covered,
                'fast': np.array([p['fast'] for p in parts], float) * 60.,
                'slow': np.array([p['slow'] for p in parts], float) * 60.}

    # ----------------------------------------------------------------- hooks

    def _ready(self):
        self.heater = self.printer.lookup_object('heaters').lookup_heater('heater_bed')
        self.chamber = self.printer.lookup_object(self.chamber_name, None)
        self.bed_mesh = self.printer.lookup_object('bed_mesh')
        bm, pmgr = self.bed_mesh, self.bed_mesh.pmgr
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
        if hasattr(self.gcode, 'register_output_handler'):
            self.gcode.register_output_handler(self._output)
        else:
            logging.warning('bed_follow: no output handler, probe times are estimated')
        if self.cal is not None:
            now = self.reactor.monotonic()
            self._restore(now, self.heater.get_temp(now)[0])
            self.state['reason'] = 'no fresh mesh yet'
        self.reactor.register_timer(self._tick, self.reactor.NOW)

    def _disconnect(self):
        if self.lo is not None:
            self._save(self.reactor.monotonic())

    def _guard(self, work, *args):
        try:
            work(*args)
        except Exception as e:
            logging.exception('bed_follow')
            self._drop('error: %s' % (e,), restore=True)

    def _output(self, msg):
        m = PROBE.search(msg)
        if m:
            self.probes.append((self.reactor.monotonic(), float(m.group(1)), float(m.group(2))))

    # ---------------------------------------------------------------- warmth

    def _settled(self, temp):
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

    def _cool(self, x, start, end, gap):
        """x after an unheated bed went from start to end in gap seconds as slowly as it can (time constant COOL_S)."""
        e = np.exp(-gap / COOL_S)
        room = (end - start * e) / (1. - e) if e < 1. else end
        t, step = 0., max(30., gap / 2000.)
        before = start
        while t < gap and t < 12 * COOL_S:
            dt = min(step, gap - t)
            t += dt
            temp = room + (start - room) * np.exp(-t / COOL_S)
            self._step(x, dt, before, temp)
            before = temp
        return self._hold(x, before, gap - t) if t < gap else x

    def _restore(self, now, temp):
        """Warmth at start: from the state file if it is usable, else anything between now and the hottest bed."""
        self.lo, self.hi = self._settled(temp - COLDER), self._settled(getattr(self.heater, 'max_temp', 120.))
        try:
            with open(self.state_path) as f:
                saved = json.load(f)
            gap = wall() - saved['wall']
            if (saved.get('version') != STATE_VERSION or not 0. <= gap <= 30 * 86400.
                    or not np.allclose(saved['fast'], self.cal['fast']) or not np.allclose(saved['slow'], self.cal['slow'])):
                raise ValueError('state file does not fit (gap %.0f s)' % gap)
            # Klipper was not running, so the bed was not heated: at the coldest it dropped to its present temperature at once,
            # at the warmest it cooled as slowly as an unheated bed can.
            self.lo = self._hold(np.array(saved['lo'], float), min(saved['temp'], temp), gap)
            self.hi = self._cool(np.array(saved['hi'], float), max(saved['temp'], temp), temp, gap)
            self.strikes, prev = int(saved.get('strikes', 0)), saved.get('prev')
            if prev is not None:
                self.prev = {k: np.array(v, float) for k, v in prev.items()}
            logging.info('bed_follow: state of %.0f min ago, bed then %.1f C, now %.1f C', gap / 60., saved['temp'], temp)
        except Exception as e:
            logging.info('bed_follow: no usable state (%s), the bed past is unknown', e)
        self.last, self.recent = (now, temp), [(now, temp)]
        self.history = [(now, (self.lo + self.hi) / 2.)]

    def _advance(self, now):
        temp = self.heater.get_temp(now)[0]
        then, before = self.last
        dt = now - then
        if dt <= 0.:
            return
        self._step(self.lo, dt, before, temp)
        self._step(self.hi, dt, before, temp)
        self.last = (now, temp)
        self.recent = [r for r in self.recent if r[0] >= now - STILL_S] + [(now, temp)]
        self._chamber(now, temp)
        self.history.append((now, (self.lo + self.hi) / 2.))
        while len(self.history) > 2 and self.history[1][0] < now - KEEP:
            self.history.pop(0)

    def _chamber(self, now, temp):
        """An unheated bed that has been as warm as the chamber for a while has settled."""
        if self.chamber is None or self.heater.get_temp(now)[1] or self._unsure() <= UNSURE:
            return
        chamber = self.chamber.get_status(now).get('temperature')
        span = [t for _, t in self.recent]
        if (chamber is not None and abs(temp - chamber) <= EVEN and now - self.recent[0][0] >= STILL_S - TICK
                and max(span) - min(span) <= STILL):
            self.lo, self.hi = self._settled(temp), self._settled(temp)
            logging.info('bed_follow: bed as warm as the chamber (%.1f C), taken as settled', temp)

    def _unsure(self):
        """How far apart the two ends of the unknown past put the mesh at its worst point (mm)."""
        d = self.hi - self.lo
        return float(np.abs((self.cal['one'] * d[0][:, None] + self.cal['two'] * d[1][:, None]).sum(0)).max())

    def _at(self, when):
        """Warmth at an earlier time (linear between two steps)."""
        h = self.history
        if when <= h[0][0]:
            return h[0][1]
        for (t0, a), (t1, b) in zip(h, h[1:]):
            if when <= t1:
                return a + (b - a) * (when - t0) / (t1 - t0)
        return h[-1][1]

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

    def _new_mesh(self, mesh):
        now = self.reactor.monotonic()
        if mesh is None:                               # BED_MESH_CALIBRATE starts with this, so does BED_MESH_CLEAR
            self.probes, self.started = [], now
            if self.cal is not None:
                self._drop('no mesh')
            return
        probes, started, self.probes, self.started = self.probes, self.started, [], None
        if self.cal is not None:
            self._drop('mesh not probed just now (loaded or changed)')
        if self.loading:
            return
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
        self.state.update(matched=matched, points=len(px))
        if matched < FRESH * len(px):
            return
        if self.rec is not None:
            self._record_mesh(xs, ys, base, when, started, now)
        if self.cal is None:
            return
        self._advance(now)
        outside = self._outside(now)
        if outside:
            self.state['reason'] = 'not followed: ' + outside
            return
        if started is not None:                        # points without a line: in probing order between start and end
            order = snake(len(xs), len(ys))
            guess = started + (now - started) * (np.arange(len(px)) + 0.5) / len(px)
            when[order] = np.where(np.isfinite(when[order]), when[order], guess)
        when = np.where(np.isfinite(when), when, now)
        at = np.array([self._at(t) for t in when])     # points x 2 x parts
        if self.prev is not None and self.rec is None and self.fitting is None:   # not while a new calibration is made
            prev, self.prev = self.prev, None
            if not self._check(prev, px, py, base.ravel(), at):
                return
        self.track = {
            'mesh': mesh, 'base': base, 'time': now, 'shape': base.shape, 'xs': xs, 'ys': ys,
            'x1': at[:, 0, :].T, 'x2': at[:, 1, :].T,  # parts x points
            'one': np.array([spread(self.cal, row, px, py) for row in self.cal['one']]),
            'two': np.array([spread(self.cal, row, px, py) for row in self.cal['two']]),
            'up': spread(self.cal, self.cal['up'], px, py), 'down': spread(self.cal, self.cal['down'], px, py),
            'middle': int(np.hypot(px - px.mean(), py - py.mean()).argmin())}
        self.state.update(reason='following' if self.enabled else 'off (BED_FOLLOW ENABLE=1)', mesh_age=0.)
        logging.info('bed_follow: fresh %dx%d mesh, %d of %d probe times seen', len(xs), len(ys), matched, len(px))

    def _check(self, prev, px, py, z, at):
        """Run time check (ADR-036): did the shape change between the last followed mesh and this one as predicted? A
        shift and a tilt are left out (homing and Z_TILT between prints). False if the module stopped."""
        xs, ys = prev['xs'], prev['ys']
        inside = ((px >= xs[0] - NEAR) & (px <= xs[-1] + NEAR) & (py >= ys[0] - NEAR) & (py <= ys[-1] + NEAR))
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
        share = float((seen * moved).sum() / (moved * moved).sum())
        ok = CHECK_LOW <= share <= CHECK_HIGH
        self.strikes = 0 if ok else self.strikes + 1
        self.state.update(checked=round(share, 2), strikes=self.strikes)
        text = ('bed_follow check: %d %% of the predicted change of shape (%.3f mm) happened, %s' %
                (round(share * 100), size, 'as expected' if ok else 'miss %d of %d' % (self.strikes, STRIKES)))
        logging.info(text)
        if self.strikes < STRIKES:
            self.gcode.respond_info(text)
            return True
        if os.path.exists(self.path):
            os.replace(self.path, self.path + '.old')  # it no longer fits this bed
        self.cal, self.lo, self.hi, self.prev, self.strikes = None, None, None, None, 0
        self.state.update(active=False, covered=[], strikes=0,
                          reason='no calibration: the bed moved unlike the prediction %d times, run K2_TUNE again' % STRIKES)
        self.gcode.respond_info(text + '; bed_follow is off until K2_TUNE measures the bed again')
        return False

    def _correction(self):
        tr, mid = self.track, (self.lo + self.hi) / 2.
        delta = (tr['one'] * (mid[0][:, None] - tr['x1'])).sum(0) + (tr['two'] * (mid[1][:, None] - tr['x2'])).sum(0)
        return np.clip(delta, -tr['down'], tr['up'])

    def _apply(self, now):
        tr = self.track
        if self.bed_mesh.get_mesh() is not tr['mesh']:
            self._drop('mesh replaced')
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
        new = tr['base'] + delta.reshape(tr['shape'])
        if not np.isfinite(new).all():
            raise ValueError('invalid correction')
        tr['mesh']._sample(new.tolist())
        self.bed_mesh.update_status()
        self.applied = True
        self.state.update(active=True, reason='following', middle=round(float(delta[tr['middle']]), 4),
                          largest=round(largest, 4))

    def _unapply(self, tr):
        if self.applied:
            tr['mesh']._sample(tr['base'].tolist())
            self.bed_mesh.update_status()
        self.applied = False

    def _drop(self, reason, restore=False):
        tr, self.track = self.track, None
        if tr is not None:
            self.prev = {k: tr[k] for k in ('xs', 'ys', 'base', 'x1', 'x2')}
        if tr is not None and (restore or self.bed_mesh.get_mesh() is tr['mesh']):
            try:
                self._unapply(tr)
            except Exception:
                logging.exception('bed_follow: could not restore the mesh')
        self.applied = False
        self.state.update(active=False, reason=reason, middle=0., largest=0.)

    def _tick(self, eventtime):
        if self.rec is not None:
            self._record_temp(eventtime)
        if self.fit_result is not None:
            self._fit_done(self.fit_result)
        if self.cal is None:
            return eventtime + TICK
        try:
            self._advance(eventtime)
            self.state['unsure'] = round(self._unsure(), 4)
            if self.track is not None:
                self.state['mesh_age'] = round((eventtime - self.track['time']) / 60., 1)
                if self.enabled and eventtime >= self.next_apply:
                    self.next_apply = eventtime + APPLY
                    self._apply(eventtime)
            if eventtime >= self.next_save:
                self.next_save = eventtime + SAVE
                self._save(eventtime)
                self._log(eventtime)
        except Exception as e:
            logging.exception('bed_follow')
            self._drop('error: %s' % (e,), restore=True)
        return eventtime + TICK

    def _save(self, now):
        last = self.track if self.track is not None else self.prev     # for the run time check after a restart
        state = {'version': STATE_VERSION, 'wall': wall(), 'temp': self.last[1], 'fast': self.cal['fast'].tolist(),
                 'slow': self.cal['slow'].tolist(), 'lo': self.lo.tolist(), 'hi': self.hi.tolist(), 'strikes': self.strikes,
                 'prev': None if last is None else {k: np.asarray(last[k]).tolist() for k in ('xs', 'ys', 'base', 'x1', 'x2')}}
        try:
            with open(self.state_path + '.new', 'w') as f:
                json.dump(state, f)
            os.replace(self.state_path + '.new', self.state_path)
        except Exception:
            logging.exception('bed_follow: could not save the state')

    def _log(self, now):
        temp, target = self.heater.get_temp(now)
        s = self.state
        line = '%.0f,%.2f,%.0f,%d,%d,%.1f,%.4f,%.4f,%.4f,%s\n' % (
            wall(), temp, target, self.enabled, s['active'], s['mesh_age'], s['middle'], s['largest'], s['unsure'] or 0.,
            s['reason'].replace(',', ';'))
        try:
            new = not os.path.exists(self.log_path)
            with open(self.log_path, 'a') as f:
                if new:
                    f.write('time,bed,target,enabled,active,mesh_age_min,middle_mm,largest_mm,unsure_mm,reason\n')
                f.write(line)
        except Exception:
            pass

    # ----------------------------------------------------------- calibration

    def _record_temp(self, now):
        temp, target = self.heater.get_temp(now)
        chamber = None if self.chamber is None else self.chamber.get_status(now).get('temperature')
        rec = self.rec
        rec['temps'].append([round(now, 1), round(temp, 2), target, chamber, None])
        if rec['start'] is None and temp >= rec['bed'] - 1.:
            rec['start'] = now

    def _record_mesh(self, xs, ys, base, when, started, now):
        rec = self.rec
        if rec['x'] is None:
            rec['x'], rec['y'] = [round(float(v), 3) for v in xs], [round(float(v), 3) for v in ys]
        if len(xs) != len(rec['x']) or len(ys) != len(rec['y']):
            logging.warning('bed_follow: a %dx%d mesh is not recorded, the recording has %dx%d', len(xs), len(ys),
                            len(rec['x']), len(rec['y']))
            return
        t = [None if not np.isfinite(v) else round(float(v), 1) for v in when]
        rec['meshes'].append({'start': started if started is not None else now, 'end': now, 'z': base.tolist(),
                              't': [t[j * len(xs):(j + 1) * len(xs)] for j in range(len(ys))]})
        self.gcode.respond_info('bed_follow: mesh %d recorded' % len(rec['meshes']))

    def _record_stop(self, soak):
        rec, self.rec = self.rec, None
        self.fit_rec = rec
        try:
            with open(self.record_path + '.new', 'w') as f:
                json.dump(rec, f)
            os.replace(self.record_path + '.new', self.record_path)
        except Exception:
            logging.exception('bed_follow: could not save the recording')
        self.fitting = threading.Thread(target=self._fit, args=(rec, soak), daemon=True)
        self.fitting.start()

    def _replay(self, rec, now):
        """The bed's past from the recording: it started as warm as the chamber (K2_TUNE starts cold), so settled there,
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
        self.last, self.recent, self.history = (now, temp), [(now, temp)], [(now, x.copy())]
        self.next_save = 0.                            # into the state file at the next step, in case of a restart
        logging.info('bed_follow: the bed past taken from the recording (started at %.1f C)', rows[0][1])

    def _fit(self, rec, soak):
        """In its own thread, so Klipper keeps running: the check, and the calibration if it passes."""
        try:
            verdict = judge(rec, soak)
            cal = build(rec) if verdict['passed'] else None
            self.fit_result = (verdict, cal)
        except Exception as e:
            logging.exception('bed_follow: calibration')
            self.fit_result = ({'passed': False, 'reason': 'error: %s' % (e,)}, None)

    def _fit_done(self, result):
        verdict, cal = result
        rec, self.fit_result, self.fitting, self.fit_rec = self.fit_rec, None, None, None
        now = self.reactor.monotonic()
        try:
            if cal is not None:
                with open(self.path + '.new', 'w') as f:
                    json.dump(cal, f, separators=(',', ':'))
                os.replace(self.path + '.new', self.path)
            elif os.path.exists(self.path):
                os.replace(self.path, self.path + '.old')  # it no longer fits this bed
            if self.track is not None:
                self._drop('new calibration', restore=True)
            self.cal = self._load(self.path) if cal is not None else None
            self.prev, self.strikes = None, 0
            self.state['covered'] = [] if self.cal is None else [c['target'] for c in self.cal['covered']]
            if self.cal is not None:
                self._restore(now, self.heater.get_temp(now)[0])
                self._replay(rec, now)
                self.prev, self.strikes = None, 0          # the state file still holds the old calibration's
                self.state.update(reason='no fresh mesh yet', strikes=0, checked=None)
            else:
                self.lo = self.hi = None
                self.state.update(active=False, reason='no calibration: ' + verdict['reason'])
        except Exception as e:
            logging.exception('bed_follow: could not use the calibration')
            verdict = dict(verdict, passed=False, reason='error: %s' % (e,))
            self.cal, self.lo, self.hi = None, None, None
        self.gcode.respond_info('bed_follow calibration %s: %s' % ('PASSED' if verdict['passed'] else 'NOT USED', verdict['reason']))
        logging.info('bed_follow: calibration %s: %s', 'passed' if verdict['passed'] else 'not used', verdict['reason'])

    # --------------------------------------------------------------- command

    cmd_BED_FOLLOW_help = ('Move the bed mesh along with the warming or cooling bed: BED_FOLLOW [ENABLE=0|1] [TEST=0.05] '
                           '[RECORD=START TARGET=70 | RECORD=STOP SOAK=15 | RECORD=CANCEL]')

    def cmd_BED_FOLLOW(self, gcmd):
        test = gcmd.get_float('TEST', None, minval=0.01, maxval=0.2)
        if test is not None:
            return self._test(gcmd, test)
        record = gcmd.get('RECORD', None)
        if record is not None:
            return self._record_cmd(gcmd, record.upper())
        enable = gcmd.get_int('ENABLE', None, minval=0, maxval=1)
        if enable is not None and self.cal is not None:
            self.enabled = bool(enable)
            self.state['enabled'] = self.enabled
            if self.track is not None:
                if self.enabled:
                    self.next_apply = 0.
                    self._guard(self._apply, self.reactor.monotonic())
                else:
                    self._guard(self._unapply, self.track)
                    self.state.update(active=False, reason='off (BED_FOLLOW ENABLE=1)', middle=0., largest=0.)
            elif self.enabled and self.lo is not None:
                self.state['reason'] = 'no fresh mesh yet'
        s = self.state
        gcmd.respond_info('bed_follow: %s, %s; middle %+.3f mm, largest %.3f mm, mesh %.1f min old, %d of %d probe times, '
                          'unknown past up to %s mm' % (
                              'on' if s['enabled'] else 'off', s['reason'], s['middle'], s['largest'], s['mesh_age'],
                              s['matched'], s['points'], '-' if s['unsure'] is None else '%.3f' % s['unsure']))

    def _record_cmd(self, gcmd, record):
        if record == 'START':
            if self.rec is not None or self.fitting is not None:
                raise gcmd.error('bed_follow: a recording or its calculation is still running')
            target = gcmd.get_float('TARGET', minval=30., maxval=130.)
            self.rec = {'script': 'bed_follow', 'time': time.strftime('%Y-%m-%d %H:%M'), 'note': gcmd.get('NOTE', ''),
                        'bed': target, 'x': None, 'y': None, 'start': None, 'temps': [], 'meshes': [], 'log': []}
            self._record_temp(self.reactor.monotonic())
            gcmd.respond_info('bed_follow: recording for a bed at %.0f C, full meshes from now on are kept' % target)
        elif record == 'STOP':
            if self.rec is None:
                raise gcmd.error('bed_follow: no recording is running')
            soak = gcmd.get_float('SOAK', 15., minval=0.)
            count = len(self.rec['meshes'])
            self._record_stop(soak)
            gcmd.respond_info('bed_follow: %d meshes recorded, calculating (the result follows in a moment)' % count)
        elif record == 'CANCEL':
            if self.rec is not None:
                self.rec = None
                gcmd.respond_info('bed_follow: recording cancelled, nothing calculated')
        else:
            raise gcmd.error('bed_follow: RECORD=START, STOP or CANCEL')

    def _test(self, gcmd, d):
        """Raises the active mesh by d mm for a moment and checks that the toolhead follows, i.e. that Creality's C code
        reads the buffer _sample() writes. The nozzle stays TEST_Z mm above the bed, nothing is heated."""
        now = self.reactor.monotonic()
        bed_mesh, toolhead = self.printer.lookup_object('bed_mesh'), self.printer.lookup_object('toolhead')
        stats, mesh = self.printer.lookup_object('print_stats', None), bed_mesh.get_mesh()
        if mesh is None:
            raise gcmd.error('bed_follow test: no active mesh, load or probe one first')
        if self.applied or (self.enabled and self.track is not None):
            raise gcmd.error('bed_follow test: turn following off first (BED_FOLLOW ENABLE=0)')
        if stats is not None and stats.get_status(now).get('state') in ('printing', 'paused'):
            raise gcmd.error('bed_follow test: not during a print')
        if 'xyz' not in toolhead.get_status(now).get('homed_axes', ''):
            raise gcmd.error('bed_follow test: home first (G28)')
        factor = bed_mesh.get_z_factor(TEST_Z)
        if factor < 0.5:
            raise gcmd.error('bed_follow test: the mesh is faded out at Z%.0f (fade_start)' % TEST_Z)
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
        gcmd.respond_info('bed_follow test at X%.1f Y%.1f Z%.1f, mesh raised by %.3f mm: Z position %+.4f mm (expected %+.4f), '
                          'calc_z %+.4f mm; after putting it back: Z position %+.4f, calc_z %+.4f. %s'
                          % (x, y, TEST_Z, d, moved, want, calc, back, calc_back, verdict))
        logging.info('bed_follow: test %s', 'passed' if ok else 'failed')

    def get_status(self, eventtime=None):
        up_to = None if self.cal is None else max(c['target'] for c in self.cal['covered']) + self.tolerance
        return dict(self.state, up_to=up_to)                 # up_to: the highest bed target it can follow (C)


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
    return float(np.abs(r).max()), float(np.sqrt((r * r).mean()))


def judge(rec, soak):
    """Self-check (ADR-036): calibrated without the last CONTROL meshes, a print's mesh (PRINT_MESH) plus the predicted
    movement must leave at most MARGIN of what a soak of `soak` minutes leaves at the end."""
    count = len(rec['meshes'])
    if rec.get('start') is None:
        return {'passed': False, 'reason': 'the bed never reached %.0f C' % rec['bed']}
    if count - CONTROL < max(MIN_CAL, PRINT_MESH + 1):
        return {'passed': False, 'reason': 'only %d meshes, at least %d are needed' % (count, MIN_CAL + CONTROL)}
    z, t = arrays(rec)
    calib, late = count - CONTROL, slice(count - CONTROL, count)
    minute = (np.array([m['start'] for m in rec['meshes']]) - rec['start']) / 60.
    k = next((i for i in range(calib) if minute[i] >= soak), None)
    if k is None:
        return {'passed': False, 'reason': 'too short to compare with a %.0f min soak' % soak}
    end = np.median(z[:, late], 1)
    soak_left = worst(end - z[:, k])
    if soak_left[0] < NEEDED:
        return {'passed': False, 'reason': 'after a %.0f min soak the bed moves only %.3f mm, nothing to correct' % (soak, soak_left[0])}
    model, ok = calibrate(z[:, :calib], t[:, :calib], rec['temps'], surface(rec['x'], rec['y']))
    p = predict(model, t, rec['temps'])
    follow_left = worst((end - z[:, PRINT_MESH]) - (np.median(p[:, late], 1) - p[:, PRINT_MESH]))
    passed = follow_left[0] <= MARGIN * soak_left[0]
    return {'passed': passed, 'follow': follow_left, 'soak': soak_left, 'reason':
            'following leaves %.3f mm (RMS %.3f), a %.0f min soak %.3f mm (RMS %.3f); %s' % (
                follow_left[0], follow_left[1], soak, soak_left[0], soak_left[1],
                'at most half, so it is used' if passed else 'more than half, so it is not used')}


def build(rec, meshes=None):
    """Calibration file (version 2) from a recording: per curve the shares, per point the limits, the covered range."""
    z, t = arrays(rec)
    n = meshes or z.shape[1]
    model, ok = calibrate(z[:, :n], t[:, :n], rec['temps'], surface(rec['x'], rec['y']))
    parts, total = [], 0
    for (fast, slow), (base, one, two) in sorted(model['parts'].items()):
        parts.append({'fast': fast, 'slow': slow, 'one': [round(float(v), 7) for v in one], 'two': [round(float(v), 7) for v in two]})
        clock, x1, x2 = warmth(rec['temps'], fast, slow)
        total = total + one[:, None] * x1[None, :] + two[:, None] * x2[None, :]
    rise = (total - np.minimum.accumulate(total, axis=1)).max(1)
    fall = (np.maximum.accumulate(total, axis=1) - total).max(1)
    up, down = np.minimum(rise * 1.25 + 0.01, CAP), np.minimum(fall + DOWN, CAP)
    beds = [r[1] for r in rec['temps']]
    return {'version': VERSION, 'source': rec.get('time', ''), 'note': rec.get('note', ''), 'meshes': n,
            'x': rec['x'], 'y': rec['y'], 'form': list(model['form']), 'scatter': round(model['scatter'], 5),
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
    return BedFollow(config)
