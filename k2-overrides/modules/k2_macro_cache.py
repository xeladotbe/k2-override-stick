# Copyright (c) 2026 Alexander Martin, MIT License
# https://github.com/xeladotbe/k2-override-stick
#
# Keeps our macros compiled on disk, so Klipper starts faster (docs/DESIGN.md: "Macro cache")
#
# Klipper compiles every macro with Jinja2 at each start, on the K2 the slowest part of loading the config. This module
# stands before our macros in the config: it takes what is compiled after it from a file and compiles only what changed.
# Creality's macros are loaded before it and stay as they are. Any problem ends in the normal compiling.
import glob, hashlib, logging, marshal, os, sys, threading, time, types
import jinja2

PATH = '/mnt/UDISK/.k2-overrides/macro_cache.bin'
MAGIC = b'K2MC1\n'
DIGEST = hashlib.sha256().digest_size


def origin(thing):
    """Where a filter, test, global or class comes from. Not its repr: that can hold an address, new at every start."""
    named = thing if hasattr(thing, '__qualname__') else type(thing)
    return '%s.%s' % (getattr(named, '__module__', ''), named.__qualname__)


def digest(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def made_by(env):
    """What compiled code depends on besides the macro's text. Jinja2 runs filters on constants while it compiles, so their
    code counts too: the content of every file of Jinja2, of Klipper's gcode_macro.py and of the files the environment's
    classes, extensions, filters, tests and globals come from (not of what those import in turn)."""
    names = ('block_start_string', 'block_end_string', 'variable_start_string', 'variable_end_string', 'comment_start_string',
             'comment_end_string', 'line_statement_prefix', 'line_comment_prefix', 'trim_blocks', 'lstrip_blocks',
             'newline_sequence', 'keep_trailing_newline', 'optimized', 'autoescape', 'is_async', 'sandboxed')
    files = set(glob.glob(os.path.join(os.path.dirname(jinja2.__file__), '*.py')))
    files.add(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gcode_macro.py'))
    things = [env, env.finalize, env.undefined, getattr(env, 'code_generator_class', None)]
    for thing in things + [t for d in (env.extensions, env.filters, env.tests, env.globals) for t in d.values()]:
        kind = thing if isinstance(thing, type) else type(thing)
        for module in [getattr(thing, '__module__', None)] + [c.__module__ for c in kind.__mro__]:   # its base classes too
            files.add(getattr(sys.modules.get(module), '__file__', None) or '')   # none: built into Python, sys.version covers it
    contents = [(f, digest(f)) for f in sorted(files) if os.path.isfile(f)]
    return repr([sys.version, sys.implementation.cache_tag, sys.flags.optimize, jinja2.__version__, contents, origin(env),
                 origin(getattr(env, 'code_generator_class', None)), origin(env.undefined), origin(env.finalize),
                 [str(getattr(env, n, None)) for n in names], sorted((n, origin(e)) for n, e in env.extensions.items()),
                 [sorted((n, origin(f)) for n, f in d.items()) for d in (env.filters, env.tests, env.globals)]])


def read(path, maker):
    """{hash of a macro's text: its compiled code}. The checksum finds accidental damage, which could crash marshal and with it
    Klipper at every start. It is no protection against a file made on purpose: whoever can write here is root anyway."""
    with open(path, 'rb') as f:
        data = f.read()
    start = len(MAGIC) + DIGEST
    body = data[start:]
    if data[:len(MAGIC)] != MAGIC or hashlib.sha256(body).digest() != data[len(MAGIC):start]:
        raise ValueError('damaged file')
    # The maker is plain text in front of the code: code of another Python is never unmarshalled.
    size = int.from_bytes(body[:4], 'big')
    if body[4:4 + size] != maker.encode():
        raise ValueError('made by another version of Python or Jinja2')
    codes = marshal.loads(body[4 + size:])
    if not isinstance(codes, dict) or not all(isinstance(c, types.CodeType) for c in codes.values()):
        raise ValueError('unexpected content')
    return codes


def write(path, maker, codes):
    """Replaces the file in one step. If a power cut still damages it, the checksum fails and the macros are compiled."""
    maker = maker.encode()
    body = len(maker).to_bytes(4, 'big') + maker + marshal.dumps(codes)
    os.makedirs(os.path.dirname(path), exist_ok=True)  # only the bootstrap makes our folder, not a manual installation
    with open(path + '.new', 'wb') as f:
        f.write(MAGIC + hashlib.sha256(body).digest() + body)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + '.new', path)
    try:                                              # the new name should reach the disk as well
        folder = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
    except OSError:                                   # not every file system can do that, the file itself is written
        pass


class MacroCache:
    def __init__(self, config):
        self.path = config.get('path', PATH)
        self.known, self.used = {}, {}                # from the file / what this start needs, that is written back
        self.compiled, self.compile_s = 0, 0.
        self.state = {'cached': 0, 'compiled': 0, 'compile_seconds': 0., 'load_seconds': 0., 'reason': ''}
        self.env = self.maker = self.writer = None
        printer = config.get_printer()
        try:
            self._start(printer.load_object(config, 'gcode_macro').env)
        except Exception as e:                        # an unknown firmware: Klipper compiles as always
            logging.exception('k2_macro_cache: not used')
            self.state['reason'] = 'not used: %s' % (e,)
            return
        printer.register_event_handler('klippy:ready', self._ready)

    def _start(self, env):
        if 'compile' in env.__dict__:
            raise ValueError('another module already replaced compile')
        self.maker = made_by(env)
        began = time.monotonic()
        try:
            self.known = read(self.path, self.maker)
        except FileNotFoundError:
            self.state['reason'] = 'no file yet'
        except Exception as e:
            self.state['reason'] = str(e)
        self.state['load_seconds'] = round(time.monotonic() - began, 3)
        self.original = env.compile
        self.patch = self._compile                    # one object, to recognise it again in _ready
        env.compile = self.patch                      # on this one environment, Environment.from_string calls it
        self.env = env

    def _compile(self, source, *args, **kwargs):
        if self.env is None or args or kwargs or not isinstance(source, str):
            return self.original(source, *args, **kwargs)
        key = hashlib.sha256(source.encode('utf-8', 'surrogatepass')).digest()
        code = self.used.get(key) or self.known.get(key)
        if code is None:
            began = time.monotonic()
            code = self.original(source)              # a mistake in a macro is reported by Klipper as always
            self.compile_s += time.monotonic() - began
            self.compiled += 1
            if not isinstance(code, types.CodeType):
                return code
        else:
            self.state['cached'] += 1
        self.used[key] = code
        return code

    def _ready(self):
        """Every macro is loaded: hand compiling back, then write the file if it changed."""
        if self.env is None:
            return
        if self.env.__dict__.get('compile') is self.patch:
            del self.env.compile                      # else another module put its own on top, ours just passes on from now on
        self.env = None
        self.state.update(compiled=self.compiled, compile_seconds=round(self.compile_s, 2))
        logging.info('k2_macro_cache: %d macros from the cache (read in %.2f s), %d compiled in %.2f s%s', self.state['cached'],
                     self.state['load_seconds'], self.compiled, self.compile_s,
                     ' (%s)' % self.state['reason'] if self.state['reason'] else '')
        if self.used.keys() != self.known.keys():
            self.writer = threading.Thread(target=self._write, args=(self.used,), daemon=True)
            self.writer.start()
        self.known = self.used = {}

    def _write(self, codes):
        try:
            write(self.path, self.maker, codes)
        except Exception:
            logging.exception('k2_macro_cache: could not write %s', self.path)

    def get_status(self, eventtime=None):
        return dict(self.state)


def load_config(config):
    return MacroCache(config)
