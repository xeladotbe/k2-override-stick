# K2_SET changes any setting from the console, K2_SAVE writes it to 00_user_config.cfg (docs/DESIGN.md: "Saving settings")
#
# K2_SAVE writes the copy the printer uses and, if it is there, the user's file on the stick. It also keeps a Z-offset that was
# set on the display during a print. All files are read and written in one background thread, so a slow stick can't hold up a
# print. How the file is changed is in the bootstrap's user_config.py, installed next to this module as k2_user_config.py.
import importlib.util, json, logging, os, queue, threading

NAME = '00_user_config'
SAY = '[K2_OVERRIDES] '
SETS = (('MATERIAL', 'MATERIAL'), ('PROFILE', 'FILAMENT_PROFILE'), ('PLATE', 'BED_TYPE'))   # K2_SET's names, START_PRINT's names
MOVED = 0.0005                                        # mm: less than any step of the display


def load_files():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'k2_user_config.py')
    spec = importlib.util.spec_from_file_location('k2_user_config', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def number(z):
    text = ('%.4f' % z).rstrip('0').rstrip('.')
    return '0' if text == '-0' else text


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
        profile = live['profile'] and uc.profile_key(live['profile'])
        slot = (live['material'].upper(), profile or None, live['plate'])
        def z(changes):
            content = self._apply(changes, defaults, printer, stick, same)[1] if changes else printer
            return uc.lookup(uc.values_of(content, defaults)['z_offset'], slot)
        if z(self.open) != z([]):
            return None, 'Z-offset of the display not saved: K2_SET changed it for this material and plate, that counts'
        if z([]) == live['value']:
            return None, None
        # Material and plate, unless the profile has a value of its own, which would win over it.
        for name in (None, live['profile']):
            change = {'name': 'z_offset', 'section': uc.section_name(slot[0], name, live['plate']), 'value': number(live['value'])}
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
        last = ['Counts from the next print on, until the next restart. K2_SAVE keeps it']
        self.jobs.put((lambda: self.files.set(changes), lambda *a: self._finish(*a, last=last)))

    cmd_K2_SAVE_help = ('Writes the changes by K2_SET and the Z-offset set on the display during this or the last print '
                        'to the settings on the printer and on the stick')

    def cmd_K2_SAVE(self, gcmd):
        live = self._display() if self.printer.lookup_object('gcode_macro _K2').variables['phase'] == 'printing' else self.kept
        remarks = []
        if live is not None and live['why_not']:
            remarks, live = ['Z-offset of the display not saved: ' + live['why_not']], None

        def done(values, lines, error, unsaved):
            if not error:
                self.kept = None
            self._finish(values, lines, error, unsaved, last=remarks)
        self.jobs.put((lambda: self.files.save(live), done))

    cmd__K2_KEEP_Z_OFFSET_help = 'Internal: the print ends, remembers its Z-offset for K2_SAVE'

    def cmd__K2_KEEP_Z_OFFSET(self, gcmd):
        self.kept = self._display()

    def _display(self):
        """The Z-offset of the running print if the user changed it: for what, and why it can't be saved."""
        k2 = self.printer.lookup_object('gcode_macro _K2').variables
        plan, shift = k2['plan'], float(k2['mesh_shift'])
        if 'z_offset' not in plan:
            return None
        live = self.printer.lookup_object('gcode_move').get_status(self.reactor.monotonic())['homing_origin'][2]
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
        return {'material': plan.get('material', ''), 'plate': plan.get('bed_type', ''), 'value': value,
                'profile': plan.get('filament_profile', ''), 'why_not': why_not}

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
