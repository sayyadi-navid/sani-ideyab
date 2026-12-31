"""Launch just the Skill from outside the checkout, without site-packages."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1] / 'skill' / 'ideayab'
env = os.environ.copy()
env['PYTHONPATH'] = str(root / 'scripts')
env.pop('IDEAYAB_TRUST_DIR', None)


def run(*args, expected=0):
    p = subprocess.run([sys.executable, '-B', '-S', '-m', 'ideayab_engine', *args],
                       cwd=tmp, capture_output=True, timeout=60, env=env)
    if p.returncode != expected:
        raise RuntimeError((p.returncode, p.stderr[-350:]))
    return json.loads(p.stdout)


with tempfile.TemporaryDirectory() as tmp:
    env['IDEAYAB_OUTPUT_ROOT'] = str(Path(tmp).resolve())
    workspace = Path(tmp).resolve() / 'پرونده آزمایشی'
    inputs = root / 'examples' / 'config.json'
    probe = subprocess.run([sys.executable,'-I','-S','-B', root/'check_native.py',
                            '--workspace',workspace],capture_output=True,env=env,cwd=tmp,timeout=90)
    report = json.loads(probe.stdout)
    if probe.returncode or report.get('status') != 'READY' or report.get('network_calls') != 0:
        raise RuntimeError(('skill verification failed',report))
    if report.get('grants_authority') or list(workspace.iterdir()):
        raise RuntimeError('preflight must not leave a study or grant')
    print('Manifest and offline preflight verified', report['verified_files'])
    version = run('--build-info')
    if version != {'product': '1.11.3.dev1', 'build': '4NATIVE'}:
        raise RuntimeError('wrong skill version')
    status = run('host-capabilities', '--workspace', workspace)
    if status['storage']['workspace'] != 'SUPPORTED':
        raise RuntimeError('storage unavailable')
    dest = workspace.parent / 'طرح.json'
    plan = run('market-plan', inputs, '--workspace', workspace)
    p = subprocess.run([sys.executable, '-B', '-S', '-m', 'ideayab_engine',
                        'market-plan', inputs, '--workspace', workspace, '--output', dest],
                       cwd=tmp, env=env, check=True, timeout=60, capture_output=True)
    if plan != json.loads(dest.read_bytes()):
        raise RuntimeError('file and console differ')
    blocked = run('market-research', inputs, '--workspace', workspace, expected=2)
    if blocked['reason'] != 'public_access_not_confirmed' or blocked['used_requests'] != 0:
        raise RuntimeError('unsafe consent gate')
    print(version['build'], status['storage']['backend'], 'standalone entry verified')
