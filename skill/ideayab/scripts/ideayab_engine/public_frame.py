"""Transport for a hosted browser that can export visible DOM projections only.

The host is trusted to run the documented selectors. Its SHA-256 checks
transmission, not authenticity. A frame cannot seed a product or supply
an HTTP status. A real native PDP and a fresh one-action host permit are
required. No claims about people, server-side totals, or market coverage.
"""
from datetime import datetime
from hashlib import sha256
import json
import re
from . import public_page as page
from .execution import require
from .models import fingerprint as fp

SCHEMA='visible-review-dom/1'


def digest(x):
    # Same UTF-8 serialization as JSON.stringify for these restricted arrays.
    return sha256(json.dumps(x, ensure_ascii=False, allow_nan=False,
                            separators=(',', ':')).encode()).hexdigest()


def elapsed(start, stamp):
    return (datetime.fromisoformat(stamp)-datetime.fromisoformat(start)).total_seconds()


def response(grant, observation, previous, started_at):
    """Verify a complete snapshot, including any recovered retained row array."""
    t=grant['task']
    head,checksum=observation['observation']
    require(digest(head)==checksum and head[-1]==grant['permit_sha256'] and
            head[0]==t['target_url'] and grant['max_tool_calls']==1, 'wrong observation or reservation')
    old=previous['public_window']
    timing={}
    if grant.get('campaign'):
        from .review_campaign import timeline
        c=grant['campaign']
        require(c['started_at']==started_at,'wrong grant origin')
        stamp=observation['dispatch_at']
        timing['action_timing']=dict(timeline(c,stamp,head[11]),
                                     host_ready_at=c['host_ready_at'],dispatch_at=stamp)
    require(isinstance(observation,dict) and set(observation)==({'observation','snapshot','dispatch_at'} if timing else {'observation','snapshot'})
            and isinstance(observation['snapshot'],list) and len(observation['snapshot'])<=20000,
            'full attested snapshot required')
    rows=observation['snapshot']
    require(t['prior_sha256']==fp(previous) and t['prior_cursor']==old['cursor'] and
            len(rows)==head[7] and digest(rows)==head[8], 'transferred text does not match browser')
    duration=elapsed(started_at,head[11])
    require(0<duration<=min(grant['max_seconds'],grant['max_wall_seconds']),'time exceeded')
    frame=dict(schema=SCHEMA,header=head,items=rows,sha256=checksum)
    return dict(task_id=t['id'],checkpoint_sha256=grant['checkpoint_sha256'],
            permit_sha256=grant['permit_sha256'],tool_calls=1,model_seconds=0,seconds=duration,
            status='ok',source_receipt=checksum,session=head[1],observed_url=head[0],
            frame=frame,document_status=None,action=t['page_action'],
            control=None if t['page_action']=='open' else t['visible_control'],
            prior_cursor=t['prior_cursor'],synthetic=False,public=True,captured_at=head[11],**timing)


def read(root,prev,rec):
    x=rec['page_payload']; t=rec['task']; f=x['frame']
    require(set(f)=={'schema','header','items','sha256'} and f['schema']==SCHEMA
            and x.get('document_status') is None and x['synthetic'] is False
            and root['execution_kind']=='native_http' and root['http_status']==200
            and root['status']=='ok' and root['pdp_validation']['usable'] and root['wire']['sha256']
            and (prev is root or 'frame' in prev['page_payload']),'real profile and continuous frame required')
    a=f['header']; rows=f['items']; store=t['provider']
    require(isinstance(a,list) and len(a)==13 and isinstance(rows,list) and
            len(rows)<=20000 and type(a[7]) is int and len(rows)==a[7] and a[8]==digest(rows)
            and digest(a)==f['sha256']==x['source_receipt'] and a[0]==x['observed_url']==root['pdp_observed_url']
            and a[1]==x['session'] and a[11]==x['captured_at'] and a[12]==x['permit_sha256']
            and elapsed(rec['started_at'],a[11])==rec['seconds']>0 and a[9]==0,
            'bad rendered checksum, access, timing or subject')
    if not rows:
        from .public_walk import empty_origin
        require((empty_origin(prev['public_window'],store) or
                 t['page_action']=='more' and prev is not root and store=='bazaar' or
                 t['page_action']=='open' and store=='bazaar' and t.get('visible_control'))
                and t['visible_control']==prev['public_window']['control'],'unbound zero observation')
    p=root['pdp_validation']['parsed_profile']
    require(p['package']==t['package'] and p['store']==store and page.clean(a[2])==page.clean(p['name'])
            and page.locator_ok(store,p['package'],a[0]) and isinstance(a[3],str)
            and a[3].startswith('نسخه ') and a[3][5:].translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹','0123456789'))==p['version']
            and all(isinstance(a[i],str) and len(a[i])<=500 for i in (2,3,4,5))
            and page.clean(a[4]).startswith('نظرات و امتیازها')
            and isinstance(a[10],list) and all(isinstance(s,str) and len(s)<500 for s in a[10]),
            'rendered title, version or heading changed')
    if prev is not root:
        require(prev['page_payload']['frame']['header'][2:5]==a[2:5] and
                (not t.get('prior_frame_sha256') or t['prior_frame_sha256']==prev['page_payload']['frame']['sha256']),
                'section boundaries changed')
    if store=='myket':
        # The observed web surface confirms embedded texts only. No invented pagination.
        match=re.search(r'([\d٬,]+)\s*نظر\b',a[4])
        require(match and int(re.sub('[٬,]','',match[1]))==root['public_window']['displayed']
                and t['page_action']=='open' and a[6]==[],'unverified Myket control')
    else:
        require(store=='bazaar' and page.clean(a[4])=='نظرات و امتیازها','unsupported surface')
    found=[]
    for i,v in enumerate(rows):
        require(isinstance(v,list) and len(v)==6,'invalid visible review fields')
        text,star,date,version,rid,clip=v
        require(isinstance(text,str) and text.strip() and len(text)<=30000
                and type(clip) is bool and (star is None or type(star) is int and 1<=star<=5)
                and all(s is None or isinstance(s,str) and len(s)<=256 for s in (date,version,rid)),
                'unknown metadata form')
        path=('main/section#reviews/.reviewList/article.review' if store=='bazaar' else
              'main/.user-review-wrapper/.comment-wrapper/.comment-box')+f'[{i}]/p'
        found.append((path,dict(text=text,stars=star,date=date,version=version,source_id=rid,
                                 truncated=clip,author_path=None)))
    controls=[]
    require(type(a[6]) is list and len(a[6])<=len(rows)+1,'invalid control set')
    for tag,label,aria,idx,disabled in a[6]:
        if (store=='bazaar' and tag=='BUTTON' and idx is None and disabled is True
                and label==aria==page.BAZAAR_FINISHED and sum(c[3] is None for c in a[6])==1 and t['page_action'] in ('more','expand')):
            controls.append(dict(label=label,button=True,href=None,index=None,disabled=True))
            continue
        require(tag=='BUTTON' and label and aria in [None,label] and disabled is False
                and (idx is None and label in page.NEXT or
                     type(idx) is int and 0<=idx<len(rows) and label in page.EXPAND)
                and all(c['index']!=idx for c in controls),'unrecognized public control')
        if idx is not None:found[idx][1]['truncated']=True
        controls.append(dict(label=label,button=True,href=None,index=idx,disabled=False))
    return found,page.navigation(store,controls,a[10],root['public_window']['displayed'])
