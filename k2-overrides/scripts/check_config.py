# Run by bootstrap.sh with Klipper's own Python: check_config.py <00_user_config.cfg>
# Exit 0 = fine, 3 = don't install it (stdout: the setting or "syntax", then why). Anything else = not checked.
# Klipper only literal_evals a variable_ value: {'best'} (a set) loads, then every status reply fails to encode.
import ast
import io
import json
import os
import sys

try:
    import configparser
except ImportError:
    import ConfigParser as configparser


def read_config(path):
    # Like Klipper's configfile.py: '#' comments go first, ';' and '#' also count inline.
    with io.open(path, encoding='utf-8', errors='replace') as f:
        lines = f.read().replace(u'\r\n', u'\n').split(u'\n')
    text = io.StringIO(u'\n'.join(line.split(u'#', 1)[0] for line in lines))

    if sys.version_info[0] >= 3:
        parser = configparser.RawConfigParser(strict=False, inline_comment_prefixes=(';', '#'))
        parser.read_file(text, os.path.basename(path))
    else:
        parser = configparser.RawConfigParser()
        parser.readfp(text, os.path.basename(path))
    return parser


def problem(path):
    try:
        parser = read_config(path)
    except configparser.Error as e:
        return 'syntax', ' '.join(str(e).split())

    for section in parser.sections():
        if not section.startswith('gcode_macro '):
            continue

        for option in parser.options(section):
            if not option.startswith('variable_'):
                continue
            value = parser.get(section, option)

            try:
                json.dumps(ast.literal_eval(value))
            except Exception:
                name = ''.join(c for c in option[len('variable_'):] if c.isalnum() or c == '_')
                return name or 'syntax', '%s: %s is not a valid value' % (option, ' '.join(value.split()))

    return None


if __name__ == '__main__':
    found = problem(sys.argv[1])

    if found:
        print('%s\n%s' % found)
        sys.exit(3)
