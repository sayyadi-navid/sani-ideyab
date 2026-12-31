"""Standalone motion sampler. No report, input data, permissions or network."""
from base64 import b64encode
from hashlib import sha256
from html import escape

from .presence import POSE, verified

_SCRIPT = """const place=document.querySelector('#show'),buttons=[...document.querySelectorAll('button')];
function show(button){
  buttons.forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
  const next=button.nextElementSibling.content.cloneNode(true);
  place.replaceChildren(next);
}
buttons.forEach(b=>b.addEventListener('click',()=>show(b)));
show(buttons[0]);"""

_LABELS = {
    'welcome': ('خوش‌آمد', 'Hello', 'تکان دادن پنجه و دم', 'A friendly wave'),
    'idle': ('آماده', 'Ready', 'نگاه آرام و پلک‌زدن', 'A quiet moment'),
    'thinking': ('فکر', 'Thinking', 'کج کردن سر و بالا بردن پنجه', 'A curious tilt of the head'),
    'research': ('پژوهش', 'Research', 'بررسی از پشت ذره‌بین', 'A closer look'),
    'evidence': ('سرنخ', 'Clue', 'بالا رفتن گوش‌ها و درخشش ستاره‌ها', 'Perked ears and a spark'),
    'decision': ('تصمیم', 'Decision', 'مکث و نگاه پرسشگر', 'A questioning glance'),
    'waiting': ('انتظار', 'Waiting', 'تنفس آرام در خواب', 'A sleepy sigh'),
    'complete': ('پایان', 'Finish', 'پرش و فرود', 'A joyful leap'),
}


def gallery(locale='fa', reduce=False):
    en = int(locale == 'en')
    lang, direction = ('en', 'ltr') if en else ('fa', 'rtl')
    title = ('ژست‌های سانی', 'Meet Sani')[en]
    note = ('برای پخش یا تکرار، ژست را انتخاب کنید. این گالری مستقل از وضعیت پژوهش است.',
            'Choose a pose to play or replay it. This gallery is independent of your research.')[en]
    items = []
    for i, (state, labels) in enumerate(_LABELS.items(), 1):
        pose = POSE[state]
        label, caption = map(escape, (labels[en], labels[2+en]))
        png = verified(pose, 'png')
        moving = None if reduce else verified(pose, 'webp')
        picture = ''
        if png:
            picture = f'<img alt="{caption}" src="data:image/png;base64,{b64encode(png[1]).decode()}">'
            if moving:
                src = b64encode(moving[1]).decode()
                picture = f'<picture><source media="(prefers-reduced-motion: no-preference)" type="image/webp" srcset="data:image/webp;base64,{src}">{picture}</picture>'
        items.append(f'<button type="button" aria-controls="show"><small>0{i}</small>{label}</button>'
                     f'<template><figure>{picture}<figcaption><b>{label}</b> {caption}</figcaption></figure></template>')
    digest = b64encode(sha256(_SCRIPT.encode()).digest()).decode()
    return f"""<!doctype html><html lang="{lang}" dir="{direction}"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;font:16px/1.8 Tahoma,Arial,sans-serif;background:#f5f7f5;color:#142d37}}
main{{margin:4vh auto;width:min(94%,760px);padding:clamp(12px,4vw,36px)}}
header{{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}}
h1{{font-size:clamp(22px,4vw,32px);margin:0}}header b{{font:bold 12px Arial;letter-spacing:2px;color:#10665e}}
p{{color:#405861;font-size:14px;margin:12px 0 20px}}
#show{{padding:22px 10px;border-radius:26px;background:radial-gradient(ellipse at 50% 85%,#fff5d9,transparent 55%),linear-gradient(125deg,#d9f3ee,#fbf7e9)}}
figure{{margin:0;text-align:center}}figcaption b{{display:block;font-size:22px}}
img{{width:min(100%,240px);aspect-ratio:1;object-fit:contain;filter:drop-shadow(0 10px 9px #8f52151c)}}
nav{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:18px}}
button{{border:1px solid #d6e2de;background:white;color:#16333a;font:inherit;cursor:pointer;border-radius:14px;padding:12px 6px}}
small{{display:block;font:12px monospace;opacity:.8;margin-bottom:3px}}
button[aria-pressed=true]{{background:#105d56;color:white;border-color:#105d56}}button:hover,button:focus-visible{{outline:3px solid #d18b36;outline-offset:1px}}
@media(max-width:520px){{nav{{grid-template-columns:repeat(2,1fr)}}main{{margin:1vh auto}}button{{padding:6px}}small{{display:none}}img{{width:174px}}}}
</style></head><body><main><header><h1>{title}</h1><b dir="ltr">SANI / IDEYAB</b></header>
<p>{note}</p><div id="show" aria-live="polite">{title}</div><nav aria-label="{title}">{''.join(items)}</nav></main>
<script>{_SCRIPT}</script></body></html>"""
