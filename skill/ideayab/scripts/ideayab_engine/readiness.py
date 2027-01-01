"""Independent, local diagnostics. No network request or research authority."""
import importlib.metadata
import importlib.util
import os
from pathlib import Path
import platform
import sys
import re
from . import __version__, BUILD, secure_io, portable

MESSAGES = {
    'storage': 'پوشهٔ محلی خصوصی و قابل نوشتن را بررسی کنید. در ویندوز NTFS ثابت لازم است.',
    'driver_missing': 'در این پایتون Playwright دیده نشد. برای ادامهٔ تعاملی با اجازهٔ کاربر محیط جدا بسازید.',
    'driver_broken': 'وابستگی‌های پایتون مرورگر کامل نیست. با همان مفسر محیط مستقل را بررسی کنید.',
    'no_site': 'این مفسر با گزینهٔ ‎-S بسته‌های جانبی را نمی‌بیند. بررسی مرورگر را در محیط اجرا تکرار کنید.',
    'browser_missing': 'مسیر مطلق Chrome یا Chromium نصب‌شده و مورد اعتماد را مشخص کنید.',
    'unsupported_policy': 'تنظیمات فعلی مرورگر قابل استفاده نیست. سیاست شبکه را تغییر ندهید.',
    'probe_failed': 'آزمون محلی مرورگر کامل نشد. مسیر برنامه، مجوز اجرا و درایور همان محیط را بررسی کنید.',
    'untested': 'برای سنجش تب و دکمه، آزمون محلی مرورگر را با مسیر مورد اعتماد اجرا کنید.',
    'tested': 'کنترل محلی انجام شد. سلامت اتصال هر منبع و مجوز صف نظرها جدا بررسی می‌شود.',
    'http': 'برای جست‌وجو، شرح و نظرهای نمایان، طرح عمومی و هش آن را به کاربر نشان دهید. مرورگر پیش‌نیاز این مرحله نیست.',
}


def driver():
    if sys.flags.no_site:
        return 'no_site', None
    try:
        if importlib.util.find_spec('playwright') is None:
            return 'driver_missing', None
        version = importlib.metadata.version('playwright')
        if not re.fullmatch(r'[0-9.]{3,30}', version):
            return 'driver_broken', None
        from playwright.sync_api import sync_playwright
        if not callable(sync_playwright):
            return 'driver_broken', None
        return 'untested', version
    except Exception:
        return 'driver_broken', None


def installed():
    # Report standard locations only. Never run from PATH or a research input.
    if os.name == 'nt':
        for name in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
            base = os.environ.get(name)
            if base and Path(base).is_absolute():
                yield name, Path(base) / 'Google/Chrome/Application/chrome.exe'
                yield name, Path(base) / 'Chromium/Application/chrome.exe'
    elif sys.platform.startswith('linux'):
        for p in ('/opt/google/chrome/chrome', '/usr/lib/chromium/chromium',
                  '/usr/lib64/chromium/chromium', '/usr/bin/chromium', '/usr/bin/google-chrome'):
            yield 'system', Path(p)


def locate(explicit=None):
    """Automatic discovery is informational. Launch requires a trusted local path."""
    options = [('explicit', Path(explicit))] if explicit and explicit!='auto' else installed()
    for where, p in options:
        try:
            if not p.is_absolute() or '..' in p.parts:
                continue
            if os.name == 'nt' and (not re.fullmatch(r'[A-Za-z]:',p.drive) or p.suffix.lower() != '.exe'):
                continue
            # This trusted program is an input. An output-only sandbox must
            # never need to include Program Files or the system binary tree.
            if os.name == 'nt':
                from . import windows_io
                windows_io.local_path(p)
                windows_io._disk(p)
                path = windows_io._directories(p)
            else:
                if '\\' in str(p) or any(entry.is_symlink() for entry in (p, *p.parents)):
                    continue
                path = p
            if path.is_file() and os.access(path, os.X_OK):
                return where, path
        except (ValueError, OSError, RuntimeError):
            continue
    return None, None


def _click_test(host):
    """One local synthetic control, in one offline context. Never attest a provider."""
    ctx = host.browser.new_context(offline=True, service_workers='block', accept_downloads=False)
    try:
        ctx.route('**/*', lambda route: route.abort())
        tab = ctx.new_page()
        tab.set_default_timeout(4000)
        tab.set_content('<button onclick="this.textContent=String(++window.clicks)">More</button>'
                        '<script>window.clicks=0</script>')
        control = tab.get_by_role('button', name='More')
        if control.count() != 1 or tab.url != 'about:blank':
            raise ValueError('offline control missing')
        control.click()
        if (ctx.pages != [tab] or tab.url != 'about:blank' or
                [tab.locator('button').inner_text() for _ in range(2)] != ['1','1']):
            raise ValueError('offline continuity failed')
    finally:
        ctx.close()


def inspect(workspace, browser=None, probe=False):
    from .system_browser import recommend
    code = None
    try:
        storage = secure_io.probe(workspace)
    except (OSError, ValueError, RuntimeError) as exc:
        storage = secure_io.inventory()
        storage.update(workspace='UNAVAILABLE',system_code=getattr(exc,'winerror',None) or getattr(exc,'errno',None))
        code = 'storage'
    driver_state, version = driver()
    location, executable = locate(browser)
    reason = driver_state if driver_state != 'untested' else 'untested' if executable else 'browser_missing'
    launch = 'NOT_TESTED'
    if probe and not code and reason == 'untested':
        from .review_supervisor import local_browser, browser_route
        try:
            browser_route(os.environ)
        except (ValueError, OSError):
            reason = 'unsupported_policy'
        else:
            try:
                with local_browser(executable) as host:
                    _click_test(host)
                launch, reason = 'PASS', 'tested'
            except Exception:
                launch, reason = 'FAIL', 'probe_failed'
    ready = storage['workspace'] == portable.YES
    http = 'PLAN_READY' if ready else 'STORAGE_REQUIRED'
    private = dict(version=platform.python_version(), venv=sys.prefix != sys.base_prefix,
                   site_enabled=not sys.flags.no_site, executable=Path(sys.executable).name)
    return dict(schema='sani-doctor/1', product=__version__, build=BUILD, python=private,
                storage=storage, http_plan=http, public_access='NOT_TESTED',
                stores={k:dict(discovery=http,profile=http,visible_text='WITH_VERIFIED_PROFILE',
                        review_continuation='SEPARATE_APPROVAL' if k=='bazaar' else 'PUBLIC_OPEN_ONLY',http_health='UNKNOWN',browser_health='UNKNOWN')
                        for k in ('bazaar','myket')},
                interactive=dict(driver='available' if version else driver_state,playwright=version,location=location,
                       executable_found=bool(executable),binary=executable.name if executable else None,
                       check=launch,reason=reason,route='playwright',handoff='UNKNOWN',
                       can_dispatch=False,help_fa=MESSAGES[reason]),
                next_fa=MESSAGES[code or 'http'], store_requests=0, grants_authority=False,
                preflight={'offline_only': True,'https':'UNKNOWN','store':'UNKNOWN',
                  'next':'seal_and_verify_before_market','transport_recommendation':
                     recommend()},
                automatic_fallback=False)
