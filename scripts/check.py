"""
The quality gate: every check a change has to pass, in one command.

    python scripts/check.py          lint + JS syntax + unit / integration tests with coverage
    python scripts/check.py --e2e    the same, then the browser tests (e2e/run_all.py, about 6 minutes)

Steps (each runs even when an earlier one failed, so one run shows every problem):
  1. ruff check            the rules in ruff.toml (real bugs, complexity), Python only
  2. node --check          syntax of every front-end file in static/ (not static/vendor/)
  3. pytest + coverage     tests/ under coverage (.coveragerc); fails below FAIL_UNDER %
  4. e2e (with --e2e)      the real pages in headless Chromium against a throw-away server

Tools: pip install -r requirements-dev.txt (ruff, pytest, coverage, playwright) and node 18+.
A missing tool fails its step: a check that did not run is not a check that passed.
Nothing here talks to a Pi, the rig or the container on port 5001.
Exit status 0 only when every step passed. Coverage HTML: htmlcov/index.html.
"""
import importlib.util
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Measured on 2026-12-21 (see TESTING.md). Raise it when coverage grows; never lower it to pass.
FAIL_UNDER = 89


def _run(cmd):
    print('$ ' + ' '.join(cmd), flush=True)
    return subprocess.run(cmd, cwd=ROOT, check=False).returncode == 0


def _missing(what, how):
    print(f'{what} is not installed: {how}', flush=True)
    return False


def lint():
    if shutil.which('ruff') is None:
        return _missing('ruff', 'pip install -r requirements-dev.txt')
    return _run(['ruff', 'check', '.'])


def js_syntax():
    if shutil.which('node') is None:
        return _missing('node', 'install Node.js 18 or newer')
    files = [os.path.join(folder, name)
             for folder, dirs, names in os.walk(os.path.join(ROOT, 'static'))
             if 'vendor' not in os.path.relpath(folder, ROOT).split(os.sep)
             for name in sorted(names) if name.endswith('.js')]
    bad = [f for f in files if subprocess.run(['node', '--check', f], check=False).returncode != 0]
    print(f'node --check: {len(files) - len(bad)}/{len(files)} files ok', flush=True)
    return not bad


def tests():
    if importlib.util.find_spec('coverage') is None:
        return _missing('coverage', 'pip install -r requirements-dev.txt')
    ran = _run([sys.executable, '-m', 'coverage', 'run', '-m', 'pytest', '-q'])
    _run([sys.executable, '-m', 'coverage', 'html', '-q'])
    covered = _run([sys.executable, '-m', 'coverage', 'report', f'--fail-under={FAIL_UNDER}'])
    return ran and covered


def e2e():
    if importlib.util.find_spec('playwright') is None:
        return _missing('playwright', 'pip install -r requirements-dev.txt && python -m playwright install chromium')
    return _run([sys.executable, os.path.join('e2e', 'run_all.py')])


def main(args):
    steps = [('lint', lint), ('JS syntax', js_syntax), ('tests + coverage', tests)]
    if '--e2e' in args:
        steps.append(('e2e', e2e))
    results = []
    for name, step in steps:
        print(f'\n══ {name} ══', flush=True)
        results.append((name, step()))
    print('\n' + '\n'.join(f'{"PASS" if ok else "FAIL"}  {name}' for name, ok in results))
    return 0 if all(ok for _, ok in results) else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
