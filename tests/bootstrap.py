"""Explicit opt-in setup in a fresh directory. Chrome visits no external page."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import os
import shutil
import venv


def check_delivery(d, wheelhouse):
    """Install both entry points in isolation and exercise the whole synthetic journey."""
    root=Path(__file__).resolve().parents[1]
    env=d/'delivery'
    venv.EnvBuilder(with_pip=True).create(env)
    binary=env/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    pip=[binary,'-I','-m','pip','install','--disable-pip-version-check','--no-deps']
    if wheelhouse:
        pip+=['--no-index','--find-links',str(Path(wheelhouse).resolve())]
    subprocess.run([*pip,'--only-binary=:all:','--require-hashes','-r',root/'tests/report-lock.txt'],
                   check=True,cwd=d,timeout=240)
    if wheelhouse:
        package,=Path(wheelhouse).resolve().glob('ideayab_engine-1.11.13-*.whl')
    else:
        package=d/'source'
        shutil.copytree(root/'skill',package/'skill',ignore=shutil.ignore_patterns(
            '__pycache__','*.egg-info','*.pyc','build'))
        for name in ('pyproject.toml','LICENSE','NOTICE'):
            shutil.copyfile(root/name,package/name)
    subprocess.run([*pip,package],check=True,cwd=d,timeout=240)
    child=dict(os.environ,PATH=str(binary.parent)+os.pathsep+os.environ.get('PATH',''),
               PYTHONUTF8='1',PIP_NO_INDEX='1')
    child.pop('PYTHONPATH',None)
    child['SANI_TEST_HTML']=str(d/'synthetic.html')
    subprocess.run([binary,'-B',root/'tests/delivery.py'],check=True,cwd=d,env=child,timeout=600)
    subprocess.run([binary,'-B',root/'tests/shared.py','-v'],check=True,cwd=d,env=child,timeout=600)
    # Same pinned driver as the Skill. Synthetic wire, no store access.
    subprocess.run([*pip,'--only-binary=:all:','--require-hashes','-r',
                    root/'skill/ideayab/scripts/ideayab_engine/browser-lock.txt'],check=True,cwd=d,timeout=240)
    child.pop('SANI_TEST_HTML',None)
    subprocess.run([binary,'-B',root/'tests/review_journey.py'],check=True,cwd=d,env=child,timeout=900)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--install', action='store_true', required=True)
    parser.add_argument('--wheelhouse')
    parser.add_argument('--browser',default='auto')
    args=parser.parse_args()
    launcher=Path(__file__).resolve().parents[1]/'skill'/'ideayab'/'sani.py'
    with tempfile.TemporaryDirectory() as temp:
        d=Path(temp).resolve()
        check_delivery(d,args.wheelhouse)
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
        subprocess.run([new/done['python'],'-I','-B',launcher.parents[2]/'tests/report_browser.py',
                        d/'synthetic.html',args.browser],cwd=d,timeout=120,check=True)
        subprocess.run([new/done['python'],'-I','-B',launcher.parents[2]/'tests/report_browser.py',
                        d/'study.html',args.browser],cwd=d,timeout=120,check=True)
        subprocess.run([new/done['python'],'-I','-B',launcher.parents[2]/'tests/report_browser.py',
                        d/'concise.html',args.browser],cwd=d,timeout=120,check=True)
        print('Isolated Playwright',status['interactive']['playwright'],'offline continuity verified')

if __name__=='__main__':
    main()
