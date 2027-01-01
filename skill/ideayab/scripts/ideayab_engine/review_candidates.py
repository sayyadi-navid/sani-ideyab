"""Public review responses and UI observations have different provenance.

Only the browser's already authorized read is eligible. A message shown by
the store on an unchanged window is never a successful page, even if the
HTTP response included review text. Keep the latter separate for inspection.
"""
import json
import re
from hashlib import sha256
from .models import fingerprint
from .execution import require
from .review_shape import _unique
from .review_snapshot import CLIP
from .public_page import clean, PROMOTION

SCHEMA='public-response-observations/1'
PATHS=frozenset({
    ('reviews',), ('reviewlist',),
    ('reviewreply','reviews'), ('reviewresponse','reviews'),
    ('singlereply','reviewreply','reviews'),
    ('singleresponse','reviewresponse','reviews'),
})
# Do not project names, portraits, opaque IDs, links or arbitrary fields.
ALLOWED=frozenset(('user','avatarurl','rate','date','comment','rating','text','id',
                   'username','reviewid','version','versionname','appversion','stars'))
FIELDS=frozenset(('text','stars','ordinal'))
def permitted_text(text):
    return (type(text) is str and 0<len(text)<=4000 and clean(text)
            and not (CLIP.search(text.strip()) or PROMOTION.search(text)
                or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]|https?://|\S+@\S+|\d{9,}',text,re.I)))

def normalize(row):
    pairs={k.lower().replace('_',''):v for k,v in row.items()}
    return pairs if len(pairs)==len(row) else {}

def _public_reply(data, size):
    """A typed list with non-evidence sort controls. Never project metadata."""
    if set(data)!={'properties','singleReply'}:return None
    info, response=data['properties'], data['singleReply']
    if (type(info) is not dict or set(info)!={'statusCode','errorMessage'} or
            type(info['statusCode']) is not int or info['statusCode']!=200 or info['errorMessage']!='' or
            type(response) is not dict or set(response)!={'reviewReply'}):return None
    block=response['reviewReply']
    if type(block) is not dict or set(block)!={'reviews','nextPageCursor','sortByOptions'}:return None
    controls=block['sortByOptions']
    if (type(block['nextPageCursor']) is not str or len(block['nextPageCursor'])>4096 or
            type(controls) is not list or len(controls)>32 or
            not all(type(v) is dict and set(v)=={'title','type'} and type(v['title']) is str
                    and len(v['title'])<=256 and type(v['type']) is int for v in controls)):
        return None
    rows=block['reviews']
    if type(rows) is not list or len(rows)!=size:return None
    schema=dict.fromkeys(('user','comment','date','accountID','badgeIconURL','avatarURL'),str)
    schema.update(dict.fromkeys(('id','likes','total','rate','versionCode','likedByMe','userRepliesCount','reviewAuditState'),int))
    schema.update(userRepliesAvatarUrls=list,fromDeveloper=bool,isEdited=bool)
    projected=[]
    for row in rows:
        if (type(row) is not dict or row.keys()!=schema.keys() or
                any(type(row[k]) is not t for k,t in schema.items()) or
                not all(type(v) is str for v in row['userRepliesAvatarUrls'])):return None
        projected.append({} if row['fromDeveloper'] else {'comment':row['comment'], 'rate':row['rate']})
    return projected


def project(raw, package, size):
    """Typed subset of one collection only, never consumed by the pager or PRD."""
    if not raw or len(raw)>8_000_000 or type(size) is not int or not 1<=size<=100:
        return None
    try:
        data=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique)
    except (ValueError,RecursionError):
        return None
    if type(data) is not dict:return None
    candidate=[]
    def visit(item,path):
        fields=normalize(item)
        if not fields or len(path)>5 or len(fields)>128:return False
        for k,v in fields.items():
            if k in ('package','packagename') and v!=package:return False
            if k in ('challenge','error','errors','errorcode','exception','loginrequired','captcha') and v:return False
            if k in ('otherapps','related','suggested','advertising','replylist','replies','sponsored'):return False
            if type(v) is dict:
                if not visit(v,path+(k,)):return False
            if type(v) is list and v:
                if path+(k,) not in PATHS or len(v)!=size:return False
                candidate.append(v)
        return True
    if 'properties' in data and 'singleReply' in data and isinstance(data['singleReply'],dict) and (
            isinstance(data['singleReply'].get('reviewReply'),dict) and
            set(data['singleReply']['reviewReply']) & {'sortByOptions','nextPageCursor'}):
        typed=_public_reply(data,size)
        if typed is None:return None
        candidate.append(typed)
    elif not visit(data,()) or len(candidate)!=1:return None
    seen=set()
    rows=[]
    for i,rawrow in enumerate(candidate[0]):
        if type(rawrow) is not dict:continue
        q=normalize(rawrow)
        if not q or not set(q)<=ALLOWED:continue
        text=[q[k] for k in ('comment','text') if k in q]
        stars=[q[k] for k in ('stars','rate','rating') if k in q]
        if (len(text)!=1 or not permitted_text(text[0]) or len(stars)!=1 or
                type(stars[0]) is not int or not 1<=stars[0]<=5):continue
        pair=(clean(text[0]),stars[0])
        if pair not in seen:
            seen.add(pair)
            rows.append(dict(text=text[0],stars=stars[0],ordinal=i))
    return dict(schema=SCHEMA,body_sha256=sha256(raw).hexdigest(),rows=rows,
                items=size,package=package) if rows else None


def attach(window, evidence, task, grant):
    """Install a bounded side observation only on a proven unchanged UI error."""
    obs=getattr(window,'candidates',None)
    if not (obs and window.render['delivered'] and not window.block and not window.error
            and task.get('page_action')=='more' and task['provider']=='bazaar'
            and task['package']==obs['package'] and task['listing_id']=='bazaar:'+obs['package']
            and not CLIP.search(evidence['error']) and task['prior_frame_sha256']):return
    limits=grant['resource_limits']
    packet=dict(obs,permit_sha256=grant['permit_sha256'],parent=task['prior_frame_sha256'])
    if (packet['items']>min(grant['max_records'],limits['raw_rows'],limits['quarantine'])
            or len(json.dumps([packet,evidence]).encode())+2048>grant['max_response_bytes']):
        return
    evidence['review_response']=dict(packet,binding=fingerprint(packet))


def packet(row):
    return (((row.get('runtime') or {}).get('ui') or {}).get('review_response'))


def validate(row):
    from .review_envelope import CURRENT
    p=packet(row)
    n=row.get('response_slots',0)
    if p is None:
        require(not n,'unbound response rows')
        return
    rt=row['runtime']
    v=rt['transport']['system_https']
    t=row['task']
    morph=v.get('render',{})
    require(v['public_ui']==CURRENT and v['list_read']['accepted'] and morph.get('delivered') and
        morph['payload']=='collection' and not v['error'] and not v['denied'] and
        rt['outcome']=='ui_error' and row['status']=='unavailable' and not row.get('public_window')
        and t['page_action']=='more' and t['provider']=='bazaar'
        and p['schema']==SCHEMA and p['package']==t['package']
        and t['listing_id']=='bazaar:'+p['package'] and p['parent']==rt['ui']['parent']==t['prior_frame_sha256']
        and p['permit_sha256']==rt['permit'] and type(n) is int
        and 0<n==p['items']==morph['collection_items'] and n<=min(100,row['max_records'])
        and set(p)=={'schema','body_sha256','rows','items','package','permit_sha256','parent','binding'}
        and re.fullmatch('[a-f0-9]{64}',p['body_sha256'])
        and p['binding']==fingerprint({k:v for k,v in p.items() if k!='binding'}),
        'unverified public response')
    used=row['resource_used']
    require(used['raw_rows']==used['quarantine']==n and not used['active']
            and used.get('retain_bytes',0)>=len(json.dumps(p,ensure_ascii=False,separators=(',',':')).encode()),
            'public response accounting drift')
    seen=set()
    prev=-1
    require(type(p['rows']) is list and 0<len(p['rows'])<=n,'invalid candidate volume')
    for r in p['rows']:
        require(set(r)==FIELDS and permitted_text(r['text']) and type(r['stars']) is int
                and 1<=r['stars']<=5 and type(r['ordinal']) is int and prev<r['ordinal']<n,
                'unrecognized candidate')
        identity=clean(r['text']),r['stars']
        require(identity not in seen,'duplicate candidate')
        seen.add(identity)
        prev=r['ordinal']


def pending_rows(receipts):
    """Do not count a repeated or later confirmed text as additional evidence."""
    seen=set()
    for r in receipts:
        frame=(r.get('page_payload') or {}).get('frame') or {}
        for a in frame.get('items',[]):
            if a and type(a[0]) is str:
                seen.add((r['task']['listing_id'],clean(a[0])))
    rows=[]
    for r in receipts:
        p=packet(r)
        if not p:continue
        validate(r)
        lid=r['task']['listing_id']
        for x in p['rows']:
            identity=lid,clean(x['text'])
            if identity in seen:continue
            seen.add(identity)
            rows.append(dict(x,listing_id=lid,receipt_sha256=fingerprint(r),
                response_sha256=p['body_sha256'],state='response_only_ui_unconfirmed',
                eligible_for_analysis=False,terminal=False))
    return rows
