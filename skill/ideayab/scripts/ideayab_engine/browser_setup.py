"""Opt-in Playwright bootstrap. No profile, system install, browser download or market call."""
from pathlib import Path
import hashlib
import os
import subprocess
import sys
import re
from . import secure_io as io

LOCK = Path(__file__).with_name('browser-lock.txt')
ERRORS = {
 'destination': 'برای محیط مرورگر مسیر محلی تازه و خصوصی، جدا از اسکیل و پرونده، انتخاب کنید.',
 'venv': 'ساخت محیط مستقل ممکن نشد. پایتون بومی با venv و pip لازم است.',
 'packages': 'بسته‌های معتبر سازگار نصب نشدند. دسترسی مجاز به PyPI یا پوشهٔ محلی بسته‌های مطابق هش را بررسی کنید.',
 'verify': 'محیط تازه را استفاده نکنید. واردسازی درایور یا تطبیق نسخه‌ها ناموفق بود.',
 'permission': 'فقط پس از اجازهٔ نصب وابستگی‌ها، فرمان را با گزینهٔ نصب اجرا کنید.',
 'installed': 'محیط مستقل ساخته شد. با پایتون همین محیط و اسکیل تأییدشده، کنترل آفلاین مرورگر را اجرا کنید.',
}


def _run(python, args, folder, timeout):
    opts = dict(cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, check=True, timeout=timeout)
    subprocess.run([str(python), '-I', '-B', *args], **opts)


def _requirements():
    data = LOCK.read_bytes()
    pins = []
    for line in data.decode('ascii').splitlines():
        if not re.fullmatch(r'[A-Za-z_]+==[0-9.]+(?: --hash=sha256:[0-9a-f]{64})+', line):
            raise ValueError('invalid driver manifest')
        pins.append(line.split()[0])
    if len(pins)!=4 or {x.split('==')[0] for x in pins}!={'playwright','pyee','greenlet','typing_extensions'}:
        raise ValueError('invalid driver manifest')
    return data, pins


def prepare(runtime, install=False, wheelhouse=None):
    raw, pins = _requirements()
    result = dict(schema='sani-setup/1', grants_authority=False, store_requests=0,
                  browser_download=False, packages=pins, source='local' if wheelhouse else 'https://pypi.org/simple',
                  lock_sha256=hashlib.sha256(raw).hexdigest(),
                  python='Scripts/python.exe' if os.name=='nt' else 'bin/python',
                  installed=False)
    if not install:
        return dict(result, status='PREVIEW',reason='permission',next_fa=ERRORS['permission'])
    stage = 'destination'
    try:
        if not Path(runtime).is_absolute():
            raise ValueError('absolute runtime required')
        dst = io.checked(runtime)
        if dst.is_relative_to(Path(__file__).resolve().parents[1]) or dst.exists():
            raise ValueError('fresh private directory required')
        for d in dst.parents:
            if (d/'checkpoints').exists() or (d/'SKILL.md').exists() or (d/'pyvenv.cfg').exists():
                raise ValueError('use a separate runtime')
        if wheelhouse:
            path = Path(wheelhouse)
            if not path.is_absolute() or not path.is_dir() or path.is_symlink() or path.resolve()!=path:
                raise ValueError('bad offline input')
        io.mkdir(dst, exclusive=True)
        if not io.private_dir(dst):
            raise ValueError('private directory required')
        stage = 'venv'
        _run(sys.executable,['-m','venv','--copies',str(dst)],dst,120)
        py = dst/result['python']
        stage = 'packages'
        requirements = dst/'sani-driver.lock'
        io.publish(requirements, raw)
        source = ['--no-index','--find-links',str(path)] if wheelhouse else ['--index-url',result['source']]
        _run(py, ['-m','pip','--isolated','--disable-pip-version-check','--no-input',
                  'install','--only-binary=:all:','--require-hashes','--no-cache-dir',
                  '--no-deps','--retries','0','--timeout','45',*source,'-r',str(requirements)], dst,240)
        stage = 'verify'
        _run(py,['-c',
                 'import sys,importlib.metadata as md; from playwright.sync_api import sync_playwright; '
                 'sys.exit(0 if sys.prefix!=sys.base_prefix and callable(sync_playwright) and '
                 'all(md.version(n)==v for n,v in (p.split("==") for p in sys.argv[1:])) else 1)',*pins],
             dst,30)
        _run(py,['-m','pip','--isolated','--disable-pip-version-check','check'],dst,30)
        io.write(dst/'sani-verified.txt',result['lock_sha256']+'\n')
    except (ValueError,RuntimeError, OSError,subprocess.SubprocessError):
        return dict(result,status='UNAVAILABLE',reason=stage,next_fa=ERRORS[stage])
    return dict(result,status='READY',reason='installed',installed=True,next_fa=ERRORS['installed'])
