"""Intake only. Never infer consent, research coverage or budget."""
from .execution import require
QUESTIONS={'mode':'ارزیابی یک ایده یا کشف فرصت؟','idea':'ایده و نتیجهٔ مورد انتظار چیست؟',
           'domain':'در چه حوزه‌ای دنبال فرصت هستید؟','audience':'مخاطب چه کسی است؟',
           'market':'بازار هدف کجاست؟','platform':'کدام بستر؟'}
def intake(x):
    require(type(x) is dict and set(x)<=set(QUESTIONS) and
            all(isinstance(v,str) and len(v)<=4096 for v in x.values()),'invalid workflow fields')
    data={k:v.strip() for k,v in x.items() if v.strip()}
    mode=data.get('mode') or (None if ('idea' in data)==('domain' in data) else 'evaluate' if 'idea' in data else 'discover')
    require(mode in (None,'evaluate','discover'),'select evaluate or discover')
    keys=['mode'] if not mode else ['idea' if mode=='evaluate' else 'domain','audience','market','platform']
    missing=[k for k in keys if k not in data]
    return dict(mode=mode,provided=data,missing=missing,questions=[QUESTIONS[k] for k in missing],
        status='needs_input' if missing else 'ready_for_preview',network_calls=0,grants_authority=False)
