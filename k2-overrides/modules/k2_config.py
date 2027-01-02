# Copyright (c) 2026 Alexander Martin, MIT License
# https://github.com/xeladotbe/k2-override-stick
#
# K2_SET changes any setting from the console, K2_SAVE writes it to 00_user_config.cfg (docs/DESIGN.md: "Saving settings")
#
# K2_SAVE writes the copy the printer uses and, if it is there, the user's file on the stick. It also keeps a Z-offset that was
# set on the display during a print. A new Z-offset is also used for the running print, if it is meant for it. All files are read and written in one background thread, so a slow stick can't hold up a
# print. How the file is changed is in the bootstrap's user_config.py, installed next to this module as k2_user_config.py.
import importlib.util, json, logging, os, queue, threading

NAME = '00_user_config'
SAY = '[K2_OVERRIDES] '
SETS = (('MATERIAL', 'MATERIAL'), ('PROFILE', 'FILAMENT_PROFILE'), ('PLATE', 'BED_TYPE'))   # K2_SET's names, START_PRINT's names
MOVED = 0.0005                                        # mm: less than any step of the display
JUMP = 0.1                                            # mm: a bigger step during a print is rather a typo (0.2 for 0.02)
NEXT = 'Counts from the next print on, until the next restart. K2_SAVE keeps it'


def load_files():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'k2_user_config.py')
    spec = importlib.util.spec_from_file_location('k2_user_config', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def number(z):
    text = ('%.4f' % z).rstrip('0').rstrip('.')
    return '0' if text == '-0' else text


def slot_of(uc, plan):
    return ((plan.get('material') or '').upper() or None, uc.profile_key(plan.get('filament_profile') or '') or None,
            plan.get('bed_type') or None)


class Settings:
    """The files. Only the background thread uses it. open: changes by K2_SET that are not saved yet."""
    def __init__(self, uc, custom, stick, state, lock):
        self.uc, self.custom, self.stick, self.state, self.lock = uc, custom, stick, state, lock
        self.open = []

    def _read(self, folder):
        try:
            return self.uc.read_bytes(os.path.join(folder, NAME + '.cfg'))
        except FileNotFoundError:
            return b''

    def _now(self):
        """(defaults, the printer's file, the stick's file or None, is the printer's the translation of the stick's)"""
        defaults = self.uc.read_config(os.path.join(self.custom, '00_defaults.cfg'))
        printer, stick = self._read(self.custom), None
        if os.path.isdir(self.stick):
            try:
                stick = self._read(self.stick)
            except OSError as e:                      # pulled without unmounting
                logging.info('k2_config: cannot read the stick: %s', e)
        return defaults, printer, stick, stick is not None and self.uc.translate(stick, defaults) == printer

    def _apply(self, changes, defaults, printer, stick, same):
        """(new file for the stick or None, new file for the printer)"""
        new = None if stick is None else self.uc.changed(stick, changes, defaults)
        if same:                                      # exactly what the next bootstrap makes of it, so it changes nothing
            return new, self.uc.translate(new, defaults)
        return new, self.uc.changed(printer, changes, defaults, readable=True)

    def _get(self, values, name, slot, schema):
        return self.uc.lookup(values[name], slot) if name in schema.per_material else values[name]

    def _lines(self, changes, before, after, schema):
        lines, seen = [], []
        for c in changes:
            key = (c['name'], slot) = (c['name'], self.uc.heading(c['section']))
            if key not in seen:
                seen.append(key)
                old, new = self._get(before, c['name'], slot, schema), self._get(after, c['name'], slot, schema)
                lines.append('[%s] %s: %s%s' % (c['section'], c['name'], '' if old == new else '%s -> ' % (old,), new))
        return lines

    def set(self, changes):
        """{setting: its new value for the macros}, lines for the console"""
        defaults, printer, stick, same = self._now()
        _, new = self._apply(self.open + changes, defaults, printer, stick, same)
        before = self._apply(self.open, defaults, printer, stick, same)[1] if self.open else printer
        before, after = self.uc.values_of(before, defaults), self.uc.values_of(new, defaults)
        self.open = self.open + changes
        return {c['name']: after[c['name']] for c in changes}, self._lines(changes, before, after, self.uc.Schema(defaults))

    def _display(self, live, defaults, printer, stick, same):
        """(the change that keeps the display's Z-offset for this material and plate or None, a remark or None)"""
        uc = self.uc
        slot = live['slot']
        def values(changes):
            content = self._apply(changes, defaults, printer, stick, same)[1] if changes else printer
            return uc.values_of(content, defaults)['z_offset']
        def z(changes):
            return uc.lookup(values(changes), slot)
        now = values(self.open)
        if any(uc.decides(now, uc.heading(c['section']), slot) for c in live['later']):
            return None, 'Z-offset of the display not saved: K2_SET changed it afterwards for this material and plate, that counts'
        if uc.lookup(now, slot) == live['value']:
            return None, None
        # Material and plate, unless the profile has a value of its own, which would win over it.
        for name in (None, live['profile']):
            change = {'name': 'z_offset', 'section': uc.section_name(slot[0], name, slot[2]), 'value': number(live['value'])}
            if z(self.open + [change]) == live['value']:
                return change, None
        raise uc.Rejected('z_offset', 'the Z-offset for this material and plate could not be entered')

    def save(self, live):
        """{setting: its new value for the macros}, lines for the console"""
        if os.path.isdir(self.lock):
            raise self.uc.Rejected('busy', 'the stick is being read in right now, try again in a minute')
        defaults, printer, stick, same = self._now()
        schema, changes, remarks = self.uc.Schema(defaults), list(self.open), []
        if live is not None:
            change, remark = self._display(live, defaults, printer, stick, same)
            changes += [change] if change else []
            remarks += [remark] if remark else []
        if not changes:
            return {}, remarks + ['Nothing to save: no change by K2_SET, and no new Z-offset set on the display during the print']

        before = self.uc.values_of(printer, defaults)
        waiting = self._waiting()
        left = []
        if waiting and stick is not None:             # an earlier K2_SAVE could not write the stick
            stick, left = self.uc.carry(stick, waiting, defaults)
            same = self.uc.translate(stick, defaults) == printer
        new_stick, new = self._apply(changes, defaults, printer, stick, same)
        after = self.uc.values_of(new, defaults)
        lines = self._lines(changes, before, after, schema)
        os.makedirs(self.custom, exist_ok=True)
        self._replace(self.custom, new)
        self.open = []

        where = 'Saved on the printer'
        if new_stick is not None:
            try:
                self._replace(self.stick, new_stick)
                where = 'Saved on the printer and on the stick'
                self._wait([])
            except OSError as e:
                logging.info('k2_config: cannot write the stick: %s', e)
                new_stick = None
                where += ', but the stick could not be written'
        if new_stick is None and os.path.isfile(os.path.join(self.state, 'installed.list')):   # set up from a stick
            for c in changes:
                slot = self.uc.heading(c['section'])
                known = [w for w in waiting if w['name'] == c['name'] and self.uc.heading(w['section']) == slot]
                old = known[0]['before'] if known else self._get(before, c['name'], slot, schema)
                waiting = [w for w in waiting if w not in known] + [dict(c, before=old)]
            self._wait(waiting)
            where += '. The stick gets it when it is plugged in again'
        if left:
            remarks.append('Kept the value on the stick, it was changed there meanwhile: %s' % ', '.join(left))
        return {c['name']: after[c['name']] for c in changes}, lines + remarks + [where]

    def _replace(self, folder, content):
        path = os.path.join(folder, NAME)
        self.uc.replace_file(path + '.cfg', content, path + '.bak')

    def _waiting(self):
        try:
            return json.loads(self.uc.read_bytes(os.path.join(self.state, 'unsaved_settings.json')).decode('utf-8'))
        except (FileNotFoundError, ValueError):
            return []

    def _wait(self, changes):
        path = os.path.join(self.state, 'unsaved_settings.json')
        if changes:
            self.uc.replace_file(path, json.dumps(changes).encode('utf-8'))
        elif os.path.exists(path):
            os.remove(path)


class K2Config:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor, self.gcode = self.printer.get_reactor(), self.printer.lookup_object('gcode')
        custom = os.path.join(os.path.dirname(self.printer.get_start_args()['config_file']), 'custom')
        self.uc = load_files()
        self.files = Settings(self.uc, config.get('custom', custom), config.get('stick', '/mnt/exUDISK/k2-overrides'),
                              config.get('state', '/mnt/UDISK/.k2-overrides'), config.get('lock', '/tmp/k2-overrides.lock'))
        self.kept = None                              # the display's Z-offset of the last print, until it is saved or replaced
        self.later = []                               # [Z-offset changes by K2_SET, the display's Z-offset at that moment]
        self.unsaved = []
        self.jobs = queue.Queue()
        self.thread = threading.Thread(target=self._work, daemon=True)
        self.thread.start()
        self.printer.register_event_handler('klippy:disconnect', lambda: self.jobs.put((None, None)))
        for name in ('K2_SET', 'K2_SAVE', '_K2_KEEP_Z_OFFSET'):
            self.gcode.register_command(name, getattr(self, 'cmd_' + name), desc=getattr(self, 'cmd_%s_help' % name))

    def _work(self):
        while True:
            job, done = self.jobs.get()
            if job is None:                           # Klipper restarts, the next one has its own thread
                return
            try:
                values, lines = job()
                error = None
            except self.uc.Rejected as e:
                values, lines, error = {}, [], e.why
            except Exception as e:
                logging.exception('k2_config')
                values, lines, error = {}, [], '%s (klippy.log)' % (e,)
            unsaved = ['%s: %s' % (c['name'], c['value']) for c in self.files.open]
            self.reactor.register_async_callback(lambda now, a=(values, lines, error, unsaved): done(*a))

    def _finish(self, values, lines, error, unsaved, last):
        """Back in Klipper's own thread: the macros get the new values, the console the answer."""
        self.unsaved = unsaved
        if error:
            self.gcode.respond_info(SAY + 'ERROR: nothing changed: ' + error)
            return
        if values:
            macro = self.printer.lookup_object('gcode_macro USER_CONFIG')
            macro.variables = dict(macro.variables, **values)
        last = last() if callable(last) else last
        if values.get('macro_cache') is not None:
            last = last + ['macro_cache needs a run of the bootstrap: once saved, switch the printer off and on with the stick plugged in']
        follow = values.get('dynamic_bed_mesh')
        if follow and self.printer.lookup_object('dynamic_bed_mesh', None) is None and any(self._numbers(follow)):
            last = last + ['The dynamic_bed_mesh module is not installed yet: once saved, switch the printer off and on with the stick plugged in']
        self.gcode.respond_info('\n'.join([SAY + lines[0]] + lines[1:] + last if lines else [SAY + 'done']))

    def _numbers(self, value):
        return [n for v in value.values() for n in self._numbers(v)] if isinstance(value, dict) else [value]

    cmd_K2_SET_help = ('Changes settings until the next restart, K2_SAVE keeps them: <SETTING>=<value> [MATERIAL=] [PLATE=] '
                       '[PROFILE=], e.g. K2_SET Z_OFFSET=0.02 MATERIAL=PETG PLATE="High Temp Plate"')

    def cmd_K2_SET(self, gcmd):
        params = dict(gcmd.get_command_parameters())
        where = {name: (params.pop(name, '') or params.pop(other, '')).strip() for name, other in SETS}
        for name, other in SETS:
            params.pop(other, None)
        try:
            schema = SchemaOf(self.printer.lookup_object('gcode_macro _K2_SETTINGS').variables['schema'], self.uc)
            if not params:
                raise self.uc.Rejected('', 'no setting given, e.g. K2_SET Z_OFFSET=0.02 MATERIAL=PETG. Settings: %s'
                                       % ', '.join(schema.names).upper())
            material = where['MATERIAL'].upper()
            material = '' if material == 'DEFAULT' else material
            for name in where:
                if where[name] and not self.uc.PROFILE_CHARS.match(self.uc.profile_key(where[name])):
                    raise self.uc.Rejected('', '%s: letters, digits, spaces and _ . + - only' % name)
            if where['PROFILE'] and not material:
                raise self.uc.Rejected('', 'PROFILE needs MATERIAL')
            profile = where['PROFILE'].split('@')[0].strip()
            section = self.uc.section_name(material, profile, where['PLATE'])
            changes = [{'name': name.lower(), 'section': section, 'value': value.strip()} for name, value in params.items()]
            for change in changes:
                slot = self.uc.check_change(change, schema)
                if slot != (material or None, self.uc.profile_key(profile) or None, where['PLATE'] or None):
                    raise self.uc.Rejected('', '[%s] would be read as something else, please check the names' % section)
        except self.uc.Rejected as e:
            raise gcmd.error('%sK2_SET: %s' % (SAY, e.why))
        z = [c for c in changes if c['name'] == 'z_offset']
        later, note = None, None
        if z and self._k2()['phase'] == 'printing':
            later, note = self.later, [z, self._offset()]
        elif z and self.kept is not None:
            later, note = self.kept['later'], [z, self.kept['z']]
        if note:
            later.append(note)

        def done(values, lines, error, unsaved):
            if error and note in (later or []):
                later.remove(note)
            self._finish(values, lines, error, unsaved, last=lambda: self._use(z, len(z) < len(changes)))
        self.jobs.put((lambda: self.files.set(changes), done))

    def _k2(self):
        return self.printer.lookup_object('gcode_macro _K2').variables

    def _status(self, name, key):
        return self.printer.lookup_object(name).get_status(self.reactor.monotonic())[key]

    def _offset(self):
        return self._status('gcode_move', 'homing_origin')[2]

    def _use(self, z, more):
        """Lines for the console. The running print takes over a new Z-offset, everything else waits for the next print."""
        if not z:
            return [NEXT]
        with self.gcode.get_mutex():                  # not in the middle of a macro, which may be working with the plan
            try:
                used, text = self._use_now(z)
            except self.printer.command_error as e:
                used, text = False, 'ERROR: not used for this print: %s' % (e,)
        if not used:
            return ([text] if text else []) + [NEXT]
        return [text, ('The rest counts from the next print on. ' if more else '') + 'Until the next restart, K2_SAVE keeps it']

    def _use_now(self, z):
        """(is it used for this print, what to say about it)"""
        k2 = self._k2()
        plan, phase, shift = k2['plan'], k2['phase'], float(k2['mesh_shift'])
        if (phase not in ('heating', 'soaking', 'starting', 'printing') or 'z_offset' not in plan
                or self._status('print_stats', 'state') not in ('printing', 'paused')):
            return False, ''
        value = self.printer.lookup_object('gcode_macro USER_CONFIG').variables['z_offset']
        slot = slot_of(self.uc, plan)
        source = 'K2_FILAMENT_Z_OFFSET' if k2['filament_z'] != '' else str(plan.get('z_offset_source', ''))
        if not any(self.uc.decides(value, self.uc.heading(c['section']), slot) for c in z):
            return False, 'This print uses another Z-offset setting (%s on %s)' % (slot[0] or 'unknown material', slot[2] or 'unknown plate')
        if source.startswith('K2_'):
            return False, 'This print keeps its Z-offset, it comes from %s in the slicer' % source
        if phase == 'printing' and self._status('pause_resume', 'is_paused'):   # resuming brings back the old offset
            return False, 'Not used for this print: it is paused. Enter it again once it prints'

        new, low = self.uc.lookup(value, slot), float(plan.get('min_z_offset', -0.05))
        target = round(max(float(new) + shift, low), 4)
        now = self._offset() if phase == 'printing' else max(float(plan['z_offset']) + shift, low)
        if abs(target - now) > JUMP + 1e-6:
            return False, 'Not used for this print: %s mm is more than %s mm away from its Z-offset (%s). A typo?' % (
                number(target), number(JUMP), number(now))
        if phase == 'printing':
            self.gcode.run_script_from_command('SET_GCODE_OFFSET Z=%s MOVE=1' % number(target))
        macro = self.printer.lookup_object('gcode_macro _K2')
        macro.variables = dict(macro.variables, plan=dict(plan, z_offset=new))
        self.later = []
        more = ', with the mesh drift %s' % number(target) if shift else ''
        return True, 'Used for this print from now on: Z-offset %s%s' % (
            number(float(new)), ', but not below min_z_offset (%s)' % number(low) if float(new) + shift < low else more)

    cmd_K2_SAVE_help = ('Writes the changes by K2_SET and the Z-offset set on the display during this or the last print '
                        'to the settings on the printer and on the stick')

    def cmd_K2_SAVE(self, gcmd):
        live = self._display() if self._k2()['phase'] == 'printing' else self.kept
        remarks = []
        if live is not None and live['why_not']:
            remarks, live = ['Z-offset of the display not saved: ' + live['why_not']], None
        if live is not None:                          # K2_SET after the last change on the display
            live = dict(live, later=[c for z, at in live['later'] if abs(at - live['z']) < MOVED for c in z])

        def done(values, lines, error, unsaved):
            if not error:
                self.kept = None
            self._finish(values, lines, error, unsaved, last=remarks)
        self.jobs.put((lambda: self.files.save(live), done))

    cmd__K2_KEEP_Z_OFFSET_help = 'Internal: the print ends, remembers its Z-offset for K2_SAVE'

    def cmd__K2_KEEP_Z_OFFSET(self, gcmd):
        self.kept, self.later = self._display(), []

    def _display(self):
        """The Z-offset of the running print if the user changed it: for what, and why it can't be saved."""
        k2 = self._k2()
        plan, shift = k2['plan'], float(k2['mesh_shift'])
        if 'z_offset' not in plan:
            return None
        live = self._offset()
        filament, low = k2['filament_z'], float(plan.get('min_z_offset', -0.05))
        planned = max(float(filament if filament != '' else plan['z_offset']) + shift, low)
        if abs(live - planned) < MOVED:
            return None
        value = float(number(live - shift))           # without the drift correction, which belongs to that one mesh
        source = str(plan.get('z_offset_source', ''))
        why_not = ''
        if filament != '':
            why_not = "it comes from K2_FILAMENT_Z_OFFSET in the slicer's filament profile, change it there"
        elif source.startswith('K2_Z_OFFSET'):
            why_not = 'it comes from %s in the slicer, change it there' % source
        elif not plan.get('material') or not plan.get('bed_type'):
            why_not = 'the slicer did not send the material and the plate'
        elif value < low:
            why_not = '%s is below min_z_offset (%s), change that first' % (number(value), number(low))
        return {'slot': slot_of(self.uc, plan), 'profile': plan.get('filament_profile', ''), 'value': value, 'z': live,
                'later': self.later, 'why_not': why_not}

    def get_status(self, eventtime=None):
        return {'unsaved': list(self.unsaved)}


class SchemaOf:
    """user_config.py's Schema, from the loaded macros instead of a file."""
    def __init__(self, schema, uc):
        self.names = tuple(schema)
        self.per_material = tuple(n for n in schema if schema[n].get('per_material'))
        self.choices = {n: tuple(schema[n]['choices']) for n in schema if 'choices' in schema[n]}
        self.simple = self.per_material + tuple(self.choices)


def load_config(config):
    return K2Config(config)
