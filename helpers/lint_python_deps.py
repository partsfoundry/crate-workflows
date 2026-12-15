#!/usr/bin/env python3
"""Declare the python modules script/lint needs, and refuse a run that lacks one.

    python3 lint_python_deps.py --check
    python3 lint_python_deps.py --selftest

script/lint runs on a maintainer's machine as well as in CI, and a gate that cannot import a module
it needs must stop the run, not pass it. MODULES is the one table: each module, the version floor
it needs, what in script/lint needs it, and how to install it. --check imports every module and
exits 0 when all are present; for each missing one it prints one line to stderr and exits 2.
--selftest proves the reporting on a module that cannot import, and that every declared module
imports here.

Name: provisional, from the lint dependency lane (#250).
"""
import importlib
import io
import sys

MODULES = (
    {'module': 'tomllib',
     'floor': 'python 3.11 or newer',
     'needed_by': "script/lint's helpers parse the manifests",
     'install': 'upgrade to python 3.11 or newer; tomllib ships with it'},
    {'module': 'yaml',
     'floor': 'PyYAML 6.0.3',
     'needed_by': "script/lint's workflow-shape sections read .github/workflows/*.yml",
     'install': 'python3 -m pip install -r helpers/lint-requirements.txt'},
)


def missing(rows):
    """The rows whose module does not import here."""
    out = []
    for row in rows:
        try:
            importlib.import_module(row['module'])
        except ImportError:
            out.append(row)
    return out


def report(rows, stream):
    """One line per missing row: the module, its floor, what needs it, and the install command."""
    for row in rows:
        print(f"lint_python_deps: {row['module']} is missing ({row['floor']}): "
              f"{row['needed_by']}; install with: {row['install']}", file=stream)


def check(rows=MODULES):
    """Exit 0 when every declared module imports here, 2 and a reported line for each that does not."""
    absent = missing(rows)
    report(absent, sys.stderr)
    return 2 if absent else 0


def selftest():
    failed = 0

    # A module no interpreter has: the report names it, what needs it and the install command on
    # one line, and the check exits 2.
    fake = {'module': 'lint_python_deps_no_such_module', 'floor': 'none',
            'needed_by': 'the selftest', 'install': 'nothing installs this'}
    saved, sys.stderr = sys.stderr, io.StringIO()
    try:
        code = check([fake])
        printed = sys.stderr.getvalue()
    finally:
        sys.stderr = saved
    if code != 2:
        failed += 1
        print(f'FAIL a missing module exited {code}, not 2', file=sys.stderr)
    lines = printed.splitlines()
    if len(lines) != 1:
        failed += 1
        print(f'FAIL a missing module printed {len(lines)} lines, not 1', file=sys.stderr)
    elif not ('lint_python_deps_no_such_module' in lines[0] and 'the selftest' in lines[0]
              and 'nothing installs this' in lines[0]):
        failed += 1
        print(f'FAIL the report does not name the module, its user and its install: {lines[0]!r}',
              file=sys.stderr)

    # Every declared module imports here.
    absent = missing(MODULES)
    for row in absent:
        failed += 1
        print(f"FAIL {row['module']} is declared and does not import here; "
              f"install with: {row['install']}", file=sys.stderr)

    print('lint_python_deps selftest: %s' % ('FAILED' if failed else 'ok'))
    return 1 if failed else 0


def main(argv):
    args = argv[1:]
    if args == ['--check']:
        return check()
    if args == ['--selftest']:
        return selftest()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
