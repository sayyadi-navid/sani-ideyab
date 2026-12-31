"""Explicit opt-in setup in a fresh directory. Chrome visits no external page."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--install', action='store_true', required=True)
    parser.add_argument('--wheelhouse')
    parser.add_argument('--browser',default='auto')
    args=parser.parse_args()
    launcher=Path(__file__).resolve().parents[1]/'skill'/'ideayab'/'sani.py'
    with tempfile.TemporaryDirectory() as temp:
        d=Path(temp).resolve()
        new=d/'Sani browser'
        def run(py,*argv):
            r=subprocess.run([py,'-I','-B',launcher,*argv],cwd=d,capture_output=True,timeout=420)
            obj=json.loads(r.stdout)
            if r.returncode or obj.get('store_requests')!=0 or obj['grants_authority']:
                raise RuntimeError(obj.get('reason') or obj.get('interactive',{}).get('reason','check setup'))
            return obj
        cmd=['sani-browser-setup','--runtime',new]
        if args.wheelhouse:
            cmd.extend(['--wheelhouse',args.wheelhouse])
        proposed=run(sys.executable,*cmd)
        if new.exists() or proposed['installed']:
            raise RuntimeError('preview wrote runtime')
        done=run(sys.executable,*cmd,'--install')
        if not done['installed'] or done['lock_sha256']!=proposed['lock_sha256']:
            raise RuntimeError('installer did not use the proposed pins')
        status=run(new/done['python'],'sani-doctor','--workspace',d/'case','--browser',args.browser,'--probe-browser')
        if status['http_plan']!='PLAN_READY' or status['interactive']['check']!='PASS' or not status['python']['venv']:
            raise RuntimeError('failed independent runtime probe')
        print('Isolated Playwright',status['interactive']['playwright'],'offline continuity verified')

if __name__=='__main__':
    main()
