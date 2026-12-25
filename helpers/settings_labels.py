#!/usr/bin/env python3
"""The one palette every label's color comes from: declare, check and copy.

    python3 settings_labels.py --selftest
    python3 settings_labels.py --check [PATH]

settings/repository-settings.json holds `label_palette`, mapping each label name to its six-digit
color. `label_palette` decides every label's color. The helpers and stale-pull-requests.yml repeat
the color of each label they create, and script/lint refuses a copy that differs. The key name and
this module's name are provisional until calef's naming pass.

Two kinds of label share the palette: a name listed in `labels` is the first kind, which
script/apply-settings creates when missing and recolors when wrong; every other palette name is the
second kind, which script/apply-settings recolors only where the repository already has it and
never creates, and script/check-settings neither reports missing nor creates. A live label the
palette does not name is never renamed or deleted: script/check-settings reports it and
script/apply-settings leaves it alone.

Name: provisional, minted for #495. calef's naming pass has not ruled on it.
"""

import json
import re
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / 'settings' / 'repository-settings.json'
HEX_COLOR = re.compile(r'[0-9a-fA-F]{6}')
PY_LABEL_COLOR = re.compile(r"^LABEL_COLOR = '([^']*)'", re.M)
PY_LABEL = re.compile(r"^LABEL = '([^']*)'", re.M)
WORKFLOW_COPY = re.compile(r'^[ \t]*gh label create (\S+).*?--color (\S+)', re.M)


class DuplicateKey(Exception):
    """A JSON object in the settings file names one key twice."""

    def __init__(self, names):
        self.names = sorted(set(names))
        super().__init__(f'declared twice: {", ".join(self.names)}')


def _unique_object(pairs):
    seen = {}
    repeated = []
    for key, value in pairs:
        if key in seen:
            repeated.append(key)
        else:
            seen[key] = value
    if repeated:
        raise DuplicateKey(repeated)
    return seen


def load_settings(path):
    return json.loads(Path(path).read_text(), object_pairs_hook=_unique_object)


def palette(settings):
    """The palette without its `_readme` keys."""
    table = settings.get('label_palette')
    if not isinstance(table, dict):
        return {}
    return {name: color for name, color in table.items() if not name.startswith('_')}


def required(settings):
    """The first-kind labels in `labels` order, each with its name and description."""
    out = []
    for entry in settings.get('labels') or []:
        if isinstance(entry, dict):
            out.append({'name': entry.get('name'), 'description': entry.get('description')})
    return out


def file_findings(settings):
    """Every refused entry in the settings file."""
    table = settings.get('label_palette')
    if not isinstance(table, dict):
        return ['label_palette is missing or not an object']
    pal = {name: color for name, color in table.items() if not name.startswith('_')}
    out = []
    for name in sorted(pal):
        color = pal[name]
        if not (isinstance(color, str) and HEX_COLOR.fullmatch(color)):
            out.append(f'label_palette.{name}: {color!r} is not six hexadecimal digits')
    by_color = {}
    for name in sorted(pal):
        color = pal[name]
        if isinstance(color, str) and HEX_COLOR.fullmatch(color):
            by_color.setdefault(color.lower(), []).append(name)
    for color in sorted(by_color):
        names = sorted(by_color[color])
        if len(names) > 1:
            out.append(f'label_palette: {", ".join(names)} share the color {color}')
    labels = settings.get('labels') or []
    counts = {}
    for entry in labels:
        if not isinstance(entry, dict):
            continue
        name = entry.get('name')
        if 'color' in entry:
            out.append(f'labels: {name} declares a color; label_palette decides it')
        if name not in pal:
            out.append(f'labels: required label {name} is not in label_palette')
        counts[name] = counts.get(name, 0) + 1
    for name, count in counts.items():
        if count > 1:
            out.append(f'labels: {name} is listed twice')
    return out


def color_copies(root):
    """(file, label, color) for every color copy in helper modules and workflows."""
    root = Path(root).resolve()
    out = []
    helpers = root / 'helpers'
    if helpers.is_dir():
        for path in sorted(helpers.glob('*.py')):
            text = path.read_text(errors='replace')
            color_match = PY_LABEL_COLOR.search(text)
            if not color_match:
                continue
            label_match = PY_LABEL.search(text)
            label = label_match.group(1) if label_match else None
            out.append((str(path.relative_to(root)), label, color_match.group(1)))
    workflows = root / '.github' / 'workflows'
    if workflows.is_dir():
        for path in sorted(workflows.glob('*.yml')):
            text = path.read_text(errors='replace')
            for match in WORKFLOW_COPY.finditer(text):
                label = match.group(1)
                if label == '"$LABEL"':
                    # stale-pull-requests.yml's blocked-label input is stuck by default.
                    label = 'stuck'
                out.append((str(path.relative_to(root)), label, match.group(2)))
    return out


def copy_findings(root, settings):
    """Findings for color copies that differ from the palette, or name no palette label."""
    pal = palette(settings)
    out = []
    for file, label, color in color_copies(root):
        if label is None:
            out.append(f'{file}: LABEL_COLOR without LABEL')
        elif label not in pal:
            out.append(f'{file}: {label} is {color}, label_palette does not name it')
        elif color.lower() != str(pal[label]).lower():
            out.append(f'{file}: {label} is {color}, label_palette says {pal[label]}')
    return out


def label_path(repo, name):
    """The API path for one label, with the name percent-encoded."""
    return 'repos/' + repo + '/labels/' + urllib.parse.quote(name, safe='')


def differences(settings, live):
    """check-settings findings for a live label list, missing required labels first."""
    pal = palette(settings)
    live_by_name = {}
    for item in live or []:
        if isinstance(item, dict) and 'name' in item:
            live_by_name[item['name']] = item
    out = []
    for entry in required(settings):
        name = entry['name']
        if name not in live_by_name:
            out.append(f'label {name}: missing')
    for name in sorted(live_by_name):
        item = live_by_name[name]
        if name not in pal:
            out.append(f'label {name}: not in the palette')
        else:
            color = item.get('color')
            if str(color).lower() != str(pal[name]).lower():
                out.append(f'label {name}: color is {color}, file says {pal[name]}')
    return out


def apply_plan(settings, live):
    """(method, name, body) actions in the order apply-settings sends them."""
    pal = palette(settings)
    live_by_name = {}
    for item in live or []:
        if isinstance(item, dict) and 'name' in item:
            live_by_name[item['name']] = item
    actions = []
    required_names = set()
    for entry in required(settings):
        name = entry['name']
        required_names.add(name)
        description = entry['description']
        item = live_by_name.get(name)
        if item is None:
            actions.append(('POST', name, {'name': name, 'color': pal[name],
                                           'description': description}))
            continue
        current_color = str(item.get('color') or '').lower()
        wanted_color = str(pal[name]).lower()
        current_description = item.get('description')
        if current_description is None:
            current_description = ''
        if current_color != wanted_color or current_description != description:
            actions.append(('PATCH', name, {'color': pal[name], 'description': description}))
    for name in sorted(pal):
        if name in required_names:
            continue
        item = live_by_name.get(name)
        if item is None:
            continue
        if str(item.get('color') or '').lower() != str(pal[name]).lower():
            actions.append(('PATCH', name, {'color': pal[name]}))
    return actions


def check(path, root=ROOT):
    """Run the file rules and then the color-copy comparison; return an exit code."""
    try:
        settings = load_settings(path)
    except DuplicateKey as e:
        print(e)
        return 1
    findings = file_findings(settings)
    if findings:
        for finding in findings:
            print(finding)
        return 1
    copies = copy_findings(root, settings)
    for finding in copies:
        print(finding)
    return 1 if copies else 0


def selftest():
    good = {
        'label_palette': {
            '_readme': 'x',
            'bug': 'd73a4a',
            'help wanted': '008672',
            'stalled': 'ff8800',
            'starved-pool': '553399',
            'triaged': 'fbca04',
            'blocked': '554400',
            'stuck': '6699cc',
        },
        'labels': [
            {'name': 'triaged', 'description': 'assessed'},
            {'name': 'blocked', 'description': 'waits'},
        ],
    }
    ok = True

    def expect(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print(f'FAIL {name}: expected {want!r}, got {got!r}')

    def has(findings, *parts):
        return any(all(part in finding for part in parts) for finding in findings)

    expect('a good palette', file_findings(good), [])
    dup = {'label_palette': dict(good['label_palette'], bug='fbca04'),
           'labels': list(good['labels'])}
    found = file_findings(dup)
    expect('a repeated color names both labels and the color',
           has(found, 'bug', 'triaged', 'fbca04', 'share the color'), True)
    short = {'label_palette': dict(good['label_palette'], bug='12345'),
             'labels': list(good['labels'])}
    expect('a short color is refused',
           has(file_findings(short), 'label_palette.bug', '12345', 'six hexadecimal digits'), True)
    badhex = {'label_palette': dict(good['label_palette'], bug='zzzzzz'),
              'labels': list(good['labels'])}
    expect('a non-hex color is refused',
           has(file_findings(badhex), 'label_palette.bug', 'zzzzzz'), True)
    upper = {'label_palette': dict(good['label_palette'], bug='D73A4A'),
             'labels': list(good['labels'])}
    expect('an uppercase six-digit color is accepted', file_findings(upper), [])
    newline = {'label_palette': dict(good['label_palette'], bug='d73a4a\n'),
               'labels': list(good['labels'])}
    expect('a color with a trailing newline is refused',
           has(file_findings(newline), 'label_palette.bug'), True)
    notstr = {'label_palette': dict(good['label_palette'], bug=123456),
              'labels': list(good['labels'])}
    expect('a color that is not a string is refused',
           has(file_findings(notstr), 'label_palette.bug', 'not six hexadecimal digits'), True)
    missing_palette = dict(good)
    del missing_palette['label_palette']
    expect('a missing palette is refused',
           file_findings(missing_palette), ['label_palette is missing or not an object'])
    absent = {'label_palette': {k: v for k, v in good['label_palette'].items() if k != 'triaged'},
              'labels': list(good['labels'])}
    expect('a required label absent from the palette is refused',
           has(file_findings(absent), 'labels: required label triaged is not in label_palette'), True)
    declares = {'label_palette': dict(good['label_palette']),
                'labels': [{'name': 'triaged', 'description': 'assessed', 'color': 'fbca04'},
                           {'name': 'blocked', 'description': 'waits'}]}
    expect('a required label declaring a color is refused',
           has(file_findings(declares),
               'labels: triaged declares a color; label_palette decides it'), True)
    repeated = {'label_palette': dict(good['label_palette']),
                'labels': [{'name': 'triaged', 'description': 'assessed'},
                           {'name': 'triaged', 'description': 'assessed'},
                           {'name': 'blocked', 'description': 'waits'}]}
    expect('a required label listed twice is refused',
           has(file_findings(repeated), 'labels: triaged is listed twice'), True)
    expect('the shipped file has no file finding',
           file_findings(json.loads(SETTINGS.read_text())), [])

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'settings.json'
        path.write_text('{"label_palette": {"_readme": "x", "bug": "d73a4a",'
                        ' "bug": "111111"}, "labels": []}')
        try:
            load_settings(path)
            expect('a repeated palette key raises', False, True)
        except DuplicateKey as e:
            expect('a repeated palette key names the key', str(e), 'declared twice: bug')
        run = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--check', str(path)],
                             capture_output=True, text=True)
        expect('--check prints the repeated key',
               (run.returncode, run.stdout), (1, 'declared twice: bug\n'))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'helpers').mkdir(parents=True)
        (root / '.github' / 'workflows').mkdir(parents=True)
        (root / 'helpers' / 'ok.py').write_text("LABEL = 'bug'\nLABEL_COLOR = 'd73a4a'\n")
        (root / 'helpers' / 'bad.py').write_text("LABEL = 'bug'\nLABEL_COLOR = '111111'\n")
        (root / 'helpers' / 'upper.py').write_text("LABEL = 'bug'\nLABEL_COLOR = 'D73A4A'\n")
        (root / 'helpers' / 'unnamed.py').write_text(
            "LABEL = 'missing-label'\nLABEL_COLOR = 'abcdef'\n")
        (root / 'helpers' / 'nolabel.py').write_text("LABEL_COLOR = 'd73a4a'\n")
        (root / '.github' / 'workflows' / 'ok.yml').write_text(
            '      gh label create stalled --repo "$REPOSITORY" --color ff8800 \\\n'
            '      gh label create "$LABEL" --repo "$REPOSITORY" --color 6699cc \\\n')
        (root / '.github' / 'workflows' / 'bad.yml').write_text(
            '      gh label create starved-pool --repo "$REPOSITORY" --color 111111 \\\n')
        copies = color_copies(root)
        expect('a matching helper copy is read',
               ('helpers/ok.py', 'bug', 'd73a4a') in copies, True)
        expect('a differing helper copy is read',
               ('helpers/bad.py', 'bug', '111111') in copies, True)
        expect('an uppercase helper copy is read',
               ('helpers/upper.py', 'bug', 'D73A4A') in copies, True)
        expect('a matching workflow copy is read',
               ('.github/workflows/ok.yml', 'stalled', 'ff8800') in copies, True)
        expect('the workflow "$LABEL" is read as stuck',
               ('.github/workflows/ok.yml', 'stuck', '6699cc') in copies, True)
        expect('a differing workflow copy is read',
               ('.github/workflows/bad.yml', 'starved-pool', '111111') in copies, True)
        found = copy_findings(root, good)
        expect('a matching helper copy yields no finding',
               any(f.startswith('helpers/ok.py:') for f in found), False)
        expect('an uppercase matching copy yields no finding',
               any(f.startswith('helpers/upper.py:') for f in found), False)
        expect('a matching workflow copy yields no finding',
               any(f.startswith('.github/workflows/ok.yml:') for f in found), False)
        expect('a differing helper copy is named',
               has(found, 'helpers/bad.py: bug is 111111, label_palette says d73a4a'), True)
        expect('a differing workflow copy is named',
               has(found, '.github/workflows/bad.yml: starved-pool is 111111, '
                          'label_palette says 553399'), True)
        expect('an unnamed copy is named',
               has(found, 'helpers/unnamed.py: missing-label is abcdef, '
                          'label_palette does not name it'), True)
        expect('a helper color without a label is named',
               has(found, 'helpers/nolabel.py: LABEL_COLOR without LABEL'), True)

    live = [
        {'name': 'triaged', 'color': 'fbca04', 'description': 'assessed'},
        {'name': 'blocked', 'color': '554400', 'description': 'waits'},
        {'name': 'bug', 'color': 'd73a4a', 'description': 'a bug'},
        {'name': 'help wanted', 'color': '008672', 'description': 'help'},
    ]
    expect('differences with a matching live list', differences(good, live), [])
    without_blocked = [item for item in live if item['name'] != 'blocked']
    expect('a missing required label is reported',
           differences(good, without_blocked), ['label blocked: missing'])
    wrong_first = [dict(item) for item in live]
    wrong_first[0]['color'] = '000000'
    expect('a wrong first-kind color is reported',
           differences(good, wrong_first),
           ['label triaged: color is 000000, file says fbca04'])
    wrong_second = [dict(item) for item in live]
    wrong_second[3]['color'] = '000000'
    expect('a wrong second-kind color is reported',
           differences(good, wrong_second),
           ['label help wanted: color is 000000, file says 008672'])
    without_bug = [item for item in live if item['name'] != 'bug']
    expect('a missing second-kind label is no finding', differences(good, without_bug), [])
    unknown = live + [{'name': 'mystery', 'color': '123456', 'description': 'unknown'}]
    expect('an unknown live label is reported',
           differences(good, unknown), ['label mystery: not in the palette'])
    upper_live = [dict(item) for item in live]
    upper_live[0]['color'] = 'FBCA04'
    expect('colors compare case-insensitively', differences(good, upper_live), [])
    desc_live = [dict(item) for item in live]
    desc_live[0]['description'] = 'something else'
    expect('a description difference is ignored', differences(good, desc_live), [])

    actions = apply_plan(good, [{'name': 'blocked', 'color': '554400', 'description': 'waits'}])
    expect('a missing required label is created',
           actions, [('POST', 'triaged',
                      {'name': 'triaged', 'color': 'fbca04', 'description': 'assessed'})])
    created = [dict(item) for item in live]
    created[0]['color'] = '000000'
    expect('a wrong first-kind color is patched',
           apply_plan(good, created), [('PATCH', 'triaged',
                                        {'color': 'fbca04', 'description': 'assessed'})])
    described = [dict(item) for item in live]
    described[0]['description'] = 'other'
    expect('a wrong required description is patched',
           apply_plan(good, described), [('PATCH', 'triaged',
                                          {'color': 'fbca04', 'description': 'assessed'})])
    null_desc = [dict(item) for item in live]
    null_desc[0]['description'] = None
    expect('a null description differs from the settings description',
           apply_plan(good, null_desc), [('PATCH', 'triaged',
                                          {'color': 'fbca04', 'description': 'assessed'})])
    second = [dict(item) for item in live]
    second[3]['color'] = '000000'
    second_actions = apply_plan(good, second)
    expect('a present second-kind label patches color only',
           second_actions, [('PATCH', 'help wanted', {'color': '008672'})])
    expect('a second-kind patch carries no description',
           'description' in second_actions[0][2], False)
    absent_second = [item for item in live if item['name'] not in ('bug', 'help wanted')]
    absent_second.append({'name': 'mystery', 'color': '123456'})
    expect('missing second-kind and unknown labels yield no action',
           apply_plan(good, absent_second), [])
    expect('label_path encodes a space',
           label_path('o/r', 'good first issue'), 'repos/o/r/labels/good%20first%20issue')

    print('settings_labels selftest: %s' % ('ok' if ok else 'FAILED'))
    return 0 if ok else 1


def main(argv):
    args = argv[1:]
    if args == ['--selftest']:
        return selftest()
    if args[:1] == ['--check'] and len(args) <= 2:
        path = Path(args[1]) if len(args) == 2 else SETTINGS
        return check(path, ROOT)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
