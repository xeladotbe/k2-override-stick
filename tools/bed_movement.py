# Copyright (c) 2026 Alexander Martin, MIT License
# https://github.com/xeladotbe/k2-override-stick

"""Measures how the bed of a Creality K2, K2 Pro or K2 Plus moves while it warms up.

    python bed_movement.py 192.168.1.50              bed at 70 C
    python bed_movement.py 192.168.1.50 --bed 50

Runs on your computer and talks to the printer over the network (Moonraker, port 7125). It shows the printer's state and
asks before it does anything. Then it homes, heats the bed (the nozzle stays cold) and measures full bed meshes back to back
for about 50 minutes. At the end it turns the bed off, restarts Klipper (which brings your old mesh back) and leaves one
.json file on your computer. See README.md next to this file.

Python 3.8 or newer, no extra packages. Ctrl+C stops it. Works with and without the K2 Override Stick. MIT License.
"""
import argparse
import http.client
import json
import os
import re
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

VERSION = 1
MINUTES = 45                                         # no new mesh after this minute
POLL, PATIENCE = 5.0, 180.0                          # seconds between two looks, and without any answer before giving up
IDLE_S = 600                                         # the printer turns the bed off itself if this script dies
COLD, STILL, NOZZLE = 30.0, 1.0, 45.0                # C: bed at most, its change in the last 10 minutes, nozzle at most
HEATING_S, MESH_S, RESTART_S = 2400, 900, 180.0      # longest time for the heating, for one mesh and for Klipper's restart
SETTLE_S = 60.0                                      # longest wait for the printer to go idle after the bed is off
CHAMBER = 'temperature_sensor chamber_temp'
POINT = re.compile(r'probe at ([-\d.]+),([-\d.]+) is z=([-\d.]+)\s*$')
LOST = (OSError, http.client.HTTPException, json.JSONDecodeError)  # no answer, or half of one


class PrinterError(Exception):
    pass


class Printer:
    def __init__(self, url):
        self.url = url

    def request(self, path, method='GET', timeout=10):
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + path, method=method), timeout=timeout) as answer:
                return json.loads(answer.read().decode('utf-8', 'replace'))['result']
        except urllib.error.HTTPError as e:
            raise PrinterError(e.read().decode('utf-8', 'replace')[:300])

    def status(self, *objects):
        return self.request('/printer/objects/query?' + '&'.join(urllib.parse.quote(o) for o in objects))['status']

    def run(self, script, timeout=60):
        self.request('/printer/gcode/script?script=' + urllib.parse.quote(script), 'POST', timeout)

    def console(self, count):
        return self.request('/server/gcode_store?count=%d' % count)['gcode_store']


def printing(status):
    return status['print_stats']['state'] in ('printing', 'paused') or bool(status['pause_resume'].get('is_paused'))


def patient(ask):
    """Asks again for up to PATIENCE seconds while there is no connection. Only for what may be sent twice."""
    until = time.monotonic() + PATIENCE
    while True:
        try:
            return ask()
        except LOST as e:
            if time.monotonic() > until:
                raise PrinterError('no answer from the printer for %d s: %s' % (PATIENCE, e))
            time.sleep(POLL)


class Recorder:
    """What the printer reports during the run, on its own clock (eventtime)."""

    def __init__(self, printer, data):
        self.printer, self.data = printer, data
        self.now, self.bed, self.points, self.complete, self.alive, self.ahead = 0.0, 0.0, [], False, time.monotonic(), None
        last = printer.console(1)
        self.last = (last[-1]['time'], last[-1]['message']) if last else None
        self.poll()

    def lines(self):
        """New console lines, oldest first. The printer keeps 1000, a mesh prints about 1800 of them."""
        entries = []
        for count in (200, 1000):
            entries = [(e['time'], e['message']) for e in self.printer.console(count)]
            if self.last in entries:
                return entries[len(entries) - entries[::-1].index(self.last):]
            if len(entries) < count:
                break
        return entries

    def poll(self):
        """Reads the new lines and the temperatures. A lost connection only counts after PATIENCE seconds."""
        try:
            new = self.lines()
            answer = self.printer.request('/printer/objects/query?webhooks&print_stats&pause_resume&heater_bed&extruder&' + urllib.parse.quote(CHAMBER))
        except LOST + (PrinterError,) as e:
            if time.monotonic() - self.alive > PATIENCE:
                raise PrinterError('no answer from the printer for %d s: %s' % (PATIENCE, e))
            return
        before, self.now, s, self.alive = self.now, answer['eventtime'], answer['status'], time.monotonic()
        if s['webhooks']['state'] != 'ready':
            raise PrinterError('Klipper is "%s": %s' % (s['webhooks']['state'], s['webhooks'].get('state_message', '')[:300]))
        if printing(s):
            raise PrinterError('a print has started')

        self.bed = s['heater_bed']['temperature']
        self.data['temps'].append([round(self.now, 1), self.bed, s['heater_bed']['target'], s.get(CHAMBER, {}).get('temperature'), s['extruder']['temperature']])
        if new:
            # The lines only carry the time of day. The newest one can't be from the future, so the smallest difference to the
            # printer's clock is the best one so far; it starts again if the time of day was set back.
            ahead = self.now - new[-1][0]
            if self.ahead is None or ahead < self.ahead or new[-1][0] + self.ahead < before - 1:
                self.ahead = ahead
        for stamp, text in new:
            t = round(min(max(stamp + self.ahead, before), self.now), 1)
            point = POINT.search(text)
            if point:
                self.points.append([t] + [float(v) for v in point.groups()])
            elif 'Mesh Bed Leveling Complete' in text:
                self.complete = True
            elif text.startswith('!!'):
                self.data['log'].append([t, text[:200]])
        if new:
            self.last = new[-1]


def counts(mesh):
    """[columns, rows] of the mesh; Klipper also allows one number for both."""
    count = mesh.get('probe_count') or []
    count = [int(n) for n in (count if isinstance(count, (list, tuple)) else [count])]
    return count * 2 if len(count) == 1 else count


def check(printer, say=print):
    """Shows the state; returns what speaks against a measurement. Sends no G-code."""
    info = printer.request('/printer/info')
    if info['state'] != 'ready':
        return ['Klipper is "%s"' % info['state']]
    s = printer.status('print_stats', 'pause_resume', 'idle_timeout', 'heater_bed', 'extruder', 'configfile', CHAMBER, 'gcode_macro _K2', 'gcode_macro _K2_TUNE')
    now, target, nozzle = s['heater_bed']['temperature'], s['heater_bed']['target'], s['extruder']['temperature']
    chamber = s.get(CHAMBER, {}).get('temperature')
    history = [v for v in printer.request('/server/temperature_store').get('heater_bed', {}).get('temperatures', []) if v and v > 5]
    # A cold bed's sensor can flutter by some degrees, so medians of two minutes are compared, not single values.
    change = abs(statistics.median(history[-120:]) - statistics.median(history[:120])) if history else 0.0
    say('printer %s, bed %.1f C (changed %.1f C in the last %.0f min), chamber %s C, nozzle %.1f C' % (
        s['print_stats']['state'], now, change, len(history) / 60, '?' if chamber is None else '%.1f' % chamber, nozzle))

    problems = []
    if printing(s):
        problems.append('a print is running or paused')
    elif s['idle_timeout']['state'] == 'Printing':
        problems.append('the printer is busy')
    if s.get('gcode_macro _K2', {}).get('phase', 'idle') != 'idle' or s.get('gcode_macro _K2_TUNE', {}).get('state', 'idle') != 'idle':
        problems.append('a print start or K2_TUNE is running')
    if target or s['extruder']['target']:
        problems.append('a heater is on')
    if now > COLD or change > STILL or (chamber is not None and now - chamber > 3):
        problems.append('the bed is not cold yet: at most %.0f C, as warm as the chamber and steady' % COLD)
    if nozzle > NOZZLE:
        problems.append('the nozzle is still warm')
    mesh = s['configfile']['settings'].get('bed_mesh', {})
    if not mesh.get('mesh_min') or not mesh.get('mesh_max') or len(counts(mesh)) != 2:
        problems.append('this printer has no [bed_mesh] with mesh_min, mesh_max and probe_count')
    return problems


def times(matrix, points, xs, ys):
    """When each point of the finished mesh was probed: its last console line with the mesh's own value (None: not seen)."""
    found = [[None] * len(xs) for _ in ys]
    for t, x, y, z in points:
        i, j = (min(range(len(a)), key=lambda n: abs(a[n] - v)) for a, v in ((xs, x), (ys, y)))
        if abs(xs[i] - x) < 0.1 and abs(ys[j] - y) < 0.1 and abs(matrix[j][i] - z) < 0.0015:
            found[j][i] = t
    return found


def one_mesh(printer, rec, command, xs, ys):
    """Runs one full mesh and watches it. The command blocks until the end, so it gets a thread of its own."""
    result, over = [], threading.Event()

    def work():
        while not over.is_set():
            try:
                printer.run(command, MESH_S * 2)
                return result.append(None)
            except urllib.error.URLError:  # the command never got through, so it may be sent again
                over.wait(POLL)
            except Exception as e:
                return result.append(e)

    rec.poll()
    rec.points, rec.complete, start = [], False, rec.now
    threading.Thread(target=work, daemon=True).start()
    try:
        while not rec.complete and result[:1] != [None]:
            if result and isinstance(result[0], PrinterError):
                raise result[0]
            if rec.now - start > MESH_S:
                raise PrinterError('a mesh takes longer than %d s' % MESH_S)
            time.sleep(POLL)
            rec.poll()  # a command that only lost its connection goes on in the printer, its lines still arrive
    finally:
        over.set()
    matrix = patient(lambda: printer.status('bed_mesh'))['bed_mesh']['probed_matrix']
    rec.poll()
    if len(matrix) != len(ys) or any(len(row) != len(xs) for row in matrix):
        raise PrinterError('the mesh has not %d x %d points' % (len(xs), len(ys)))
    return {'start': start, 'end': rec.now, 'z': matrix, 't': times(matrix, rec.points, xs, ys)}


def save(data, path):
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(data, f)
    os.replace(path + '.tmp', path)


def measure(printer, bed, minutes, path, note='', say=print):
    """The whole measurement. However it ends, the bed goes off (not if a print has started)."""
    s = printer.status('configfile', 'toolhead')
    settings = s['configfile']['settings']
    mesh = settings['bed_mesh']
    xs, ys = [[round(low + (high - low) * i / (n - 1), 2) for i in range(n)]
              for low, high, n in zip(mesh['mesh_min'], mesh['mesh_max'], counts(mesh))]
    data = {'script': VERSION, 'time': time.strftime('%Y-%m-%d %H:%M'), 'note': note, 'bed': bed, 'x': xs, 'y': ys,
            'axis_maximum': s.get('toolhead', {}).get('axis_maximum'), 'start': None, 'temps': [], 'meshes': [], 'log': []}
    idle = settings.get('idle_timeout', {}).get('timeout', 600)
    # With the K2 Override Stick the stock command has another name.
    command = 'BED_MESH_CALIBRATE_STOCK' if 'BED_MESH_CALIBRATE_STOCK' in printer.request('/printer/gcode/help') else 'BED_MESH_CALIBRATE'
    rec = Recorder(printer, data)
    try:
        say('homing, the nozzle stays cold')
        printer.run('SET_IDLE_TIMEOUT TIMEOUT=%d' % IDLE_S)
        printer.run('M104 S0\nG28\nBED_MESH_CLEAR\nG90\nG1 Z5 F600\nM400', 400)
        rec.poll()
        say('heating the bed from %.1f to %d C' % (rec.bed, bed))
        printer.run('M140 S%d' % bed)
        began = rec.now
        while rec.bed < bed - 1:
            if rec.now - began > HEATING_S:
                raise PrinterError('the bed only reached %.1f C in %d min' % (rec.bed, HEATING_S / 60))
            time.sleep(POLL)
            rec.poll()
        data['start'] = rec.now

        while (rec.now - data['start']) / 60 < minutes:
            data['meshes'].append(one_mesh(printer, rec, command, xs, ys))
            save(data, path)
            say('mesh %2d finished, minute %.0f of about %.0f' % (len(data['meshes']), (rec.now - data['start']) / 60, minutes + 3))
    except KeyboardInterrupt:
        say('stopped. Waiting for the mesh in progress (up to 5 minutes), then the bed goes off. Please leave this window open')
    except LOST as e:
        raise PrinterError('lost the connection to the printer: %s' % e)
    finally:
        finish(printer, idle, say)
    return data


def finish(printer, idle, say):
    def off():
        restore = 'SET_IDLE_TIMEOUT TIMEOUT=%d' % idle
        if printing(printer.status('print_stats', 'pause_resume')):
            printer.run(restore, 400)  # or a paused print would lose its heaters after 10 minutes
            return 'a print is running, so the bed heater is left alone'
        printer.run('M140 S0\n' + restore, 400)  # waits for a mesh that is still running
        target = printer.status('heater_bed')['heater_bed']['target']
        return 'WARNING: THE BED IS STILL HEATED to %.0f C, please turn it off' % target if target else 'bed off'

    try:
        say(patient(off))
    except Exception as e:
        say('WARNING: could not turn the bed off: %s' % e)
        say('The printer does it itself after %d min without a command. Please check that, and restart the printer before the next print.' % (IDLE_S / 60))


def remember(printer):
    """(points of the mesh 'default', whether Klipper already holds changes that are not saved yet)."""
    s = printer.status('bed_mesh', 'configfile')
    return s['bed_mesh'].get('profiles', {}).get('default', {}).get('points'), bool(s['configfile'].get('save_config_pending'))


def put_back(printer, before, say):
    """Every mesh replaces 'default', and the firmware refuses to save under that name. But nothing here was written to
    printer.cfg, so a restart of Klipper loads the old mesh from there."""
    points, pending = before
    try:
        # Right after our own last command the printer still reports 'Printing' for a moment, so give it time.
        until = time.monotonic() + SETTLE_S
        while True:
            s = patient(lambda: printer.status('print_stats', 'pause_resume', 'idle_timeout', 'heater_bed', 'extruder'))
            busy = s['idle_timeout']['state'] == 'Printing'
            if printing(s) or s['heater_bed']['target'] or s['extruder']['target'] or busy and time.monotonic() > until:
                return say('the printer is in use, so Klipper is not restarted. Your old mesh is back after the next restart')
            if not busy:
                break
            time.sleep(min(POLL, 2))
        if pending:
            return say('Klipper held unsaved changes before the measurement, so it is not restarted. Your old mesh is back after the next restart')

        say('restarting Klipper to get your old mesh back')
        try:
            printer.request('/printer/restart', 'POST', 60)
        except LOST + (PrinterError,):
            pass  # the answer can get lost in the restart, what counts is the check below
        until = time.monotonic() + RESTART_S
        while time.monotonic() < until:
            time.sleep(min(POLL, 2))
            try:
                if printer.request('/printer/info')['state'] == 'ready' and remember(printer)[0] == points:
                    return say('your old mesh is back')
            except LOST + (PrinterError, KeyError):
                pass
        say('WARNING: the old mesh could not be confirmed. Please restart the printer, or run your usual leveling')
    except Exception as e:
        say('WARNING: the old mesh was not restored: %s. Please restart the printer' % e)


def summary(data, say=print):
    """How far the middle, the edges and the corners moved since the first mesh."""
    rows, cols = len(data['y']), len(data['x'])
    r, c = rows // 2, cols // 2
    places = ([(r, c), (r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)], [(0, c), (rows - 1, c)], [(r, 0), (r, cols - 1)],
              [(0, 0), (0, cols - 1), (rows - 1, 0), (rows - 1, cols - 1)])
    say('moved since the first mesh, in mm')
    say('minute   middle  front/back  left/right  corners')
    first = data['meshes'][0]['z']
    for mesh in data['meshes']:
        moved = [sum(mesh['z'][j][i] - first[j][i] for j, i in spots) / len(spots) for spots in places]
        say('%6.0f   %+.3f    %+.3f      %+.3f     %+.3f' % (((mesh['end'] - data['start']) / 60,) + tuple(moved)))


def stay_awake():
    """Windows doesn't go to sleep while this program runs."""
    if os.name == 'nt':
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


def ask(question):
    try:
        return input(question).strip()
    except EOFError:
        return ''


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('printer', help="the printer's IP address")
    p.add_argument('--bed', type=int, default=70, help='bed temperature, 50 to 100 (default 70)')
    a = p.parse_args()
    if not 50 <= a.bed <= 100:
        p.error('--bed has to be between 50 and 100')

    def say(text):
        print('%s  %s' % (time.strftime('%H:%M:%S'), text), flush=True)

    url = a.printer.rstrip('/') if '://' in a.printer else 'http://' + a.printer.rstrip('/')
    printer = Printer(url if re.search(r':\d+$', url) else url + ':7125')
    try:
        problems = check(printer, say)
        before = remember(printer) if not problems else None
    except LOST + (PrinterError, KeyError) as e:
        problems = ['no usable answer from %s: %s' % (printer.url, e)]
    for problem in problems:
        say('NOT READY: ' + problem)
    if problems:
        return 1

    print('\nThis homes the printer, heats the bed to %d C and measures meshes for about 50 minutes.\n'
          'At the end Klipper restarts once, which brings your old mesh back.\n'
          'Use it at your own risk and stay near the printer.\n'
          'Before you start: usual plate on, empty and clean, nozzle clean, no print planned.\n' % a.bed)
    note = ask('Printer model, firmware and plate (goes into the file): ')
    if ask("Type 'yes' to start: ").lower() != 'yes':
        print('Nothing was sent to the printer.')
        return 1

    path = os.path.abspath(time.strftime('bed_movement_%Y-%m-%d_%H%M') + '_%dc.json' % a.bed)
    stay_awake()
    data, code = None, 0
    try:
        data = measure(printer, a.bed, MINUTES, path, note, say)
    except LOST + (PrinterError,) as e:
        say('STOPPED: %s' % e)
        code = 2
        if os.path.exists(path):  # the meshes so far
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
    put_back(printer, before, say)
    if data and data['meshes']:
        summary(data)
        print('\nSaved: %s' % path)
    return code


if __name__ == '__main__':
    sys.exit(main())
