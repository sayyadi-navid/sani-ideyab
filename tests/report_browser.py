"""Render the generated study in an offline browser, both wide and narrow."""
from pathlib import Path
import os
import shutil
import sys
from playwright.sync_api import sync_playwright


def check(file, executable='auto'):
    path=Path(file).resolve()
    candidates=[os.getenv('SANI_TEST_BROWSER'),shutil.which('google-chrome'),shutil.which('chromium')]
    for k in ('ProgramFiles','ProgramFiles(x86)'):
        if os.getenv(k):
            candidates.append(Path(os.environ[k])/'Google/Chrome/Application/chrome.exe')
    if executable!='auto':candidates=[executable]
    browser=next(Path(v).resolve() for v in candidates if v and Path(v).is_file())
    network=[]
    with sync_playwright() as pw:
        b=pw.chromium.launch(executable_path=str(browser),headless=True,
            args=['--disable-background-networking','--disable-sync','--disable-component-update'])
        try:
            ctx=b.new_context(offline=True,service_workers='block',accept_downloads=False)
            def guard(r):
                if r.request.url==path.as_uri():
                    return r.continue_()
                network.append(r.request.resource_type)
                r.abort()
            ctx.route('**/*',guard)
            pg=ctx.new_page()
            pg.goto(path.as_uri(),timeout=10000)
            pg.evaluate('document.fonts.ready.then(()=>true)')
            for width in (1280,375):
                pg.set_viewport_size(dict(width=width,height=850))
                result=pg.evaluate("""() => {
                    const all=s=>[...document.querySelectorAll(s)]
                    return {
                      rtl:document.documentElement.dir==='rtl',
                      font:[...document.fonts].filter(f=>f.family==='Sani'&&f.status==='loaded').length,
                      broken:all('a[href^="#"]').filter(a=>!document.getElementById(a.hash.slice(1))).length,
                      portraits:all('section img.pet').filter(im=>im.complete&&im.naturalWidth>40).length,
                      sheets:all('section').length,
                      links:all('a[rel="noreferrer"]').length,
                      references:all('.links a').length,
                      overflow:document.documentElement.scrollWidth>innerWidth+1||
                        all('.story').some(c=>c.scrollWidth>c.clientWidth+2),
                      overlap:all('section').some(x=>x.querySelector('footer').getBoundingClientRect().top<
                        x.querySelector('.blocks').getBoundingClientRect().bottom-1)
                    }
                }""")
                compact=path.name=='concise.html'
                if (not result['rtl'] or result['font']!=2 or result['broken'] or
                    result['sheets']!=result['portraits'] or result['references']<(6 if compact else 10) or
                    result['links']!=(4 if compact else 12) or result['overflow'] or result['overlap']):
                    raise ValueError(result)
                if path.name=='study.html' or compact:
                    chapters=pg.locator('nav.chapters a')
                    if chapters.count()!=4:raise ValueError('missing chapter link')
                    for i in range(4):
                        chapter=chapters.nth(i)
                        dest=chapter.get_attribute('href')
                        chapter.click(timeout=3000)
                        pg.wait_for_function('h=>location.hash===h',arg=dest,timeout=3000)
                        if chapter.inner_text() not in pg.locator(dest+' .eyebrow').inner_text():
                            raise ValueError('chapter drift')
                a=pg.locator('.links a[href^="#r"]').first
                target=a.get_attribute('href')
                a.click(timeout=3000)
                pg.wait_for_function('h=>location.hash===h',arg=target,timeout=3000)
                if not pg.locator(target).is_visible():raise ValueError('missing target')
                print('HTML offline layout',width,result,flush=True)
            if network:raise ValueError('external request while viewing report')
        finally:
            b.close()


if __name__=='__main__':
    check(*sys.argv[1:])
