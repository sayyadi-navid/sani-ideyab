"""Read-only offline verifier. Use an independently trusted Python with -I -S.
The expected wheel digest MUST arrive via a trusted receipt. No app imports.
"""
from pathlib import Path
import hashlib, json, os, sys, zipfile
from importlib.machinery import PathFinder


def check(archive, digest, root, mode):
    wheel=Path(archive)
    if (mode not in ('wheel','skill') or root.resolve()!=root or not root.is_dir()
            or not wheel.is_file() or wheel.is_symlink()
            or wheel.name!='ideayab_engine-1.11.2rc1+repair.2-py3-none-any.whl'
            or hashlib.sha256(wheel.read_bytes()).hexdigest()!=digest):
        raise ValueError('invalid input identity')
    with zipfile.ZipFile(wheel) as z:
        files=[n for n in z.namelist() if not n.endswith('/RECORD') and
               (mode=='wheel' or '.dist-info/' not in n)]
        if not files or len(files)!=len(set(files)):
            raise ValueError('invalid input wheel')
        mismatches=[]
        for name in files:
            p=root/name
            if not p.is_relative_to(root) or p.resolve()!=p or not p.is_file() or p.read_bytes()!=z.read(name):
                mismatches.append(name)
    extras=[p.relative_to(root).as_posix() for p in (root/'ideayab_engine').rglob('*')
            if (p.is_file() or p.is_symlink()) and '__pycache__' not in p.parts and
            p.relative_to(root).as_posix() not in files]
    # Simulate the standard module lookup, without executing candidates or .pth files.
    search=[str(Path.cwd())]
    search.extend(p or str(Path.cwd()) for p in os.environ.get('PYTHONPATH','').split(os.pathsep))
    search.append(str(root))
    collisions=[]
    for name in ('ideayab_engine','collect','collect_html','evidence'):
        spec=PathFinder.find_spec(name,search)
        expected=root/(name+'/__init__.py' if name=='ideayab_engine' else name+'.py')
        if not spec or not spec.origin or Path(spec.origin).resolve()!=expected:
            collisions.append(name)
    startup=sorted(p.name for p in root.iterdir() if p.suffix=='.pth' or p.name in ('sitecustomize.py','usercustomize.py'))
    good=not mismatches and not collisions and not extras
    return dict(verified_bytes_and_lookup=good,mode=mode,checked=len(files),sha256=digest,
                mismatches=mismatches,extra_files=extras,conflicting_imports=collisions,
                startup_files_for_manual_review=startup,all_startup_code_trusted=None)


if __name__=='__main__':
    try:
        w,d,r,m=sys.argv[1:]
        report=check(w,d,Path(r),m)
    except (ValueError, OSError,zipfile.BadZipFile):
        report={'verified_bytes_and_lookup':False,'reason':'invalid_inputs'}
    print(json.dumps(report))
    sys.exit(0 if report['verified_bytes_and_lookup'] else 2)
