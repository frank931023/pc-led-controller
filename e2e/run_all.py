"""
Run every browser test (e2e/e2e_*.py) one after another and sum them up.

Each script starts its own copy of the control center on a spare port (5095-5098) with a
throw-away DATA_DIR and a copy of mcc/rig_survey.json, drives the real pages in headless Chromium
(Playwright) and prints one PASS / FAIL line per check. Nothing reaches a real Pi or the
container on 5001; the Pis the position checks talk to are fake_pi_positions.py.

    python e2e/run_all.py              every script
    python e2e/run_all.py sidebar rig  only the scripts whose name has one of these words

Exit status 0 only when every script ran to its end with no FAIL. Screenshots: e2e/out/.
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TIMEOUT = 900          # s per script: the sidebar run takes about 2 minutes


def scripts(words):
    names = sorted(n for n in os.listdir(HERE) if n.startswith('e2e_') and n.endswith('.py'))
    return [n for n in names if not words or any(w in n for w in words)]


def run(name):
    """(passed, failed lines, problem) of one script; problem: why it did not finish, else ''."""
    started = time.monotonic()
    try:
        out = subprocess.run([sys.executable, os.path.join(HERE, name)], capture_output=True, text=True,
                             encoding='utf-8', errors='replace', timeout=TIMEOUT, check=False,
                             env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})   # the pages print ⚙ ⛔ −
    except subprocess.TimeoutExpired:
        return 0, [], f'did not finish within {TIMEOUT} s'
    lines = out.stdout.splitlines()
    passed = sum(line.startswith('PASS ') for line in lines)
    failed = [line for line in lines if line.startswith('FAIL ')]
    problem = ''
    if out.returncode != 0:
        problem = f'exit status {out.returncode}: ' + (out.stderr.strip().splitlines() or ['(no output)'])[-1]
    elif not passed and not failed:
        problem = 'ran no checks'
    print(f'{name:32} {passed:4} passed {len(failed):3} failed  {time.monotonic() - started:5.0f} s'
          + (f'  {problem}' if problem else ''), flush=True)
    return passed, failed, problem


def main(words):
    chosen = scripts(words)
    if not chosen:
        print(f'No e2e script matches {" ".join(words)}')
        return 2
    total, bad = 0, []
    for name in chosen:
        passed, failed, problem = run(name)
        total += passed
        bad += [f'{name}: {line}' for line in failed] + ([f'{name}: {problem}'] if problem else [])
    print(f'\n{total} checks passed, {len(bad)} problems in {len(chosen)} scripts')
    for line in bad:
        print('  ' + line)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main(sys.argv[1:]))
