"""Verify an extracted Skill and run its offline preflight with the selected Python."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT / 'scripts'
EXPECTED = {'product': '1.11.8', 'build': '8DECISION'}


def verify_tree():
    # The outer archive digest still has to be checked independently.
    def require_plain(path):
        st = path.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & 0x400:
            raise ValueError('linked Skill path')

    manifest = ROOT / 'SHA256SUMS'
    require_plain(manifest)
    seen = set()
    for line in manifest.read_text(encoding='ascii').splitlines():
        digest, raw = line.split('  ', 1)
        name = PurePosixPath(raw)
        if (not re.fullmatch(r'[A-Za-z0-9._/-]+', raw) or name.is_absolute() or
                '..' in name.parts or raw != name.as_posix() or raw in seen):
            raise ValueError('invalid Skill manifest')
        seen.add(raw)
        path = ROOT
        for part in name.parts:
            path = path / part
            require_plain(path)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('Skill checksum mismatch')
    if not {'scripts/ideayab_engine/__main__.py', 'examples/config.json',
            'scripts/ideayab_engine/windows_io.py', 'scripts/ideayab_engine/posix_io.py',
            'SKILL.md', 'check_native.py', 'sani.py', 'scripts/ideayab_engine/browser-lock.txt',
            'scripts/ideayab_engine/presence.py', 'references/presence.md',
            'scripts/ideayab_engine/sani_assets/motion.json',
            'scripts/ideayab_engine/fonts/Vazirmatn-Regular.ttf',
            'scripts/ideayab_engine/fonts/Vazirmatn-Bold.ttf',
            'scripts/ideayab_engine/fonts/OFL.txt',
            'scripts/ideayab_engine/delivery_analysis.py','scripts/ideayab_engine/decision_book.py',
            'scripts/ideayab_engine/delivery.py', 'scripts/ideayab_engine/delivery_report.py',
            'references/delivery.md','references/routes.md','references/decision-book.md',
            'scripts/ideayab_engine/review_route.py'} <= seen:
        raise ValueError('incomplete Skill manifest')
    for path in SCRIPTS.rglob('*'):
        require_plain(path)
        if '__pycache__' in path.parts or path.is_dir():
            continue
        if path.suffix.lower() in {'.py', '.pyc', '.pyd', '.so', '.dll'}:
            if path.relative_to(ROOT).as_posix() not in seen:
                raise ValueError('unexpected executable in Skill')
    return len(seen)


def cli(*args):
    bootstrap = ('import runpy,sys,secrets; root=sys.argv.pop(1); '
                 'sys.pycache_prefix=root+"/.probe-"+secrets.token_hex(16); '
                 'sys.path.insert(0,root); runpy.run_module("ideayab_engine",run_name="__main__")')
    p = subprocess.run([sys.executable,'-I','-S','-B','-c',bootstrap,SCRIPTS,*args],
                       capture_output=True, timeout=60)
    if p.returncode not in (0, 2):
        raise ValueError('isolated engine failed')
    result = json.loads(p.stdout or p.stderr)
    if p.returncode and 'storage' not in result:
        raise ValueError('preflight failed')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    workspace = parser.parse_args().workspace
    if not workspace.is_absolute() or workspace.is_relative_to(ROOT):
        parser.error('Choose an absolute private workspace outside this Skill')
    result = dict(status='UNAVAILABLE', network_calls=0, grants_authority=False)
    try:
        result['verified_files'] = verify_tree()
        build = cli('--build-info')
        if build != EXPECTED:
            raise ValueError('unexpected engine build')
        result.update(build)
        caps = cli('host-capabilities','--workspace',workspace)
        result['storage'] = caps['storage']
        if caps['storage']['workspace'] != 'SUPPORTED':
            return 2
        plan = cli('market-plan',ROOT/'examples/config.json','--workspace',workspace)
        if not re.fullmatch('[a-f0-9]{64}',plan['approval_sha256']):
            raise ValueError('invalid sample plan')
        result.update(status='READY', synthetic_plan=True)
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        result.update(error=type(exc).__name__, help='Check the archive, Python version and local workspace.')
        return 2
    finally:
        print(json.dumps(result,ensure_ascii=True,indent=2))


if __name__ == '__main__':
    sys.exit(main())
