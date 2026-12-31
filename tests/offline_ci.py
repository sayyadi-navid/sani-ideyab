"""Clean offline install on pre-provisioned ephemeral runners."""
from pathlib import Path
import hashlib,sys,os,subprocess,tempfile,shutil
def call(*args):
    print('run',*[Path(s).name for s in args],flush=True)
    subprocess.run(args,check=True,timeout=150)
root=Path(__file__).resolve().parents[1]
if '.'.join(map(str,sys.version_info[:2]))!=sys.argv[1]:raise SystemExit('runner version mismatch')
os.environ.update(PIP_NO_INDEX='1',PIP_DISABLE_PIP_VERSION_CHECK='1',PYTHONDONTWRITEBYTECODE='1',SOURCE_DATE_EPOCH='1798588800')
os.environ.pop('PYTHONPATH',None)
with tempfile.TemporaryDirectory() as tmp:
    d=Path(tmp).resolve()
    os.chdir(d)
    src=Path(shutil.copytree(root,d/'src',ignore=shutil.ignore_patterns('.git','.venv','__pycache__')))
    skill=src/'skill'/'ideayab'
    for row in (skill/'SHA256SUMS').read_text().splitlines():
        digest,name=row.split('  ',1)
        if hashlib.sha256((skill/name).read_bytes()).hexdigest()!=digest:raise SystemExit('skill checksum')
    call(sys.executable,'-m','pip','wheel','--no-build-isolation','--no-index','--no-deps',src)
    wheel,=d.glob('*.whl')
    print(hashlib.sha256(wheel.read_bytes()).hexdigest())
    call(sys.executable,'-m','venv',d/'env')
    binpath=d/'env'/('Scripts' if os.name=='nt' else 'bin')
    py=binpath/('python.exe' if os.name=='nt' else 'python')
    call(py,'-m','pip','install','--no-index','--no-deps',wheel)
    os.environ['PATH']=str(binpath)+os.pathsep+os.environ['PATH']
    for test in ('smoke','preview','repair','storage','standalone','routes','presentation'):
        call(py,src/'tests'/(test+'.py'))
    os.environ['PYTHONPATH']=str(skill/'scripts')
    call(py,src/'tests/repair.py')
    call(py,src/'tests/storage.py')
    os.chdir(root)
