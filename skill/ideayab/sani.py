"""Run this exact verified Skill with a selected interpreter, including its optional driver."""
import sys
import json
import runpy
import secrets
from pathlib import Path

if __name__ == '__main__':
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit('Use the selected Python with -I -B and sani.py')
    path = Path(__file__).resolve().parent
    sys.pycache_prefix = str(path / ('.check-' + secrets.token_hex(16)))
    check = runpy.run_path(str(path / 'check_native.py'))
    try:
        check['verify_tree']()
    except (OSError, ValueError):
        print(json.dumps({'status':'UNAVAILABLE','reason':'skill_verification_failed'}))
        raise SystemExit(2)
    sys.path.insert(0,str(path / 'scripts'))
    runpy.run_module('ideayab_engine',run_name='__main__')
