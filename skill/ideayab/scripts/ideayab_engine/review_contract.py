"""Versioned, closed review language. Synthetic inputs only.

Capture bytes and a separate reservation are immutable inputs. Parsing is local,
bounded and lossless. No field is copied into a missing position. Authority is
always provided by the caller's already validated durable attempt.
"""
from __future__ import annotations
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import Any
from .models import fingerprint as digest


ENABLED = ('BZ-J/1','MK-I/1','MK-C/1','HOST-S/1','IOS-H/1')
MAX_DEPTH = 32
MAX_EDGES = 8
MAX_BLOCKS = 16
LIMITS = dict(json_depth=MAX_DEPTH, identity_edges=MAX_EDGES, scripts=MAX_BLOCKS)
# Slots and edge grammar are the document contract, not heuristics based on key substrings.
SLOTS = {'store': ['source', 'store', 'provider', 'target_provider', 'target_store'],
 'package': ['scope', 'package', 'packageName', 'package_name', 'target_package', 'bundleId'],
 'listing_id': ['listing_id', 'listingId', 'target_listing_id', 'listingID', 'targetListingId'],
 'listing_url': ['url', 'listingUrl', 'listing_url', 'target_url', 'source_url', 'locator'],
 'listing_version': ['version',
                     'listingVersion',
                     'softwareVersion',
                     'listing_version',
                     'target_profile_version',
                     'profile_version'],
 'job_id': ['job', 'job_id', 'target_job_id', 'target_job'],
 'job_hash': ['target_job_sha256', 'job_sha256'],
 'purpose': ['purpose'],
 'pdp_receipt_hash': ['profile_receipt_sha256', 'product_receipt_sha256', 'listing_receipt_sha256'],
 'pdp_task_id': ['profile_task', 'profile_receipt_id'],
 'pdp_attempt_id': ['profile_attempt'],
 'task_hash': ['target_authority', 'task_sha256'],
 'task_id': ['task_id', 'route_receipt_key'],
 'attempt_id': ['attempt_id'],
 'page_no': ['page', 'page_number', 'pageNumber'],
 'page_start': ['start'],
 'page_end': ['end'],
 'observed_endpoint': ['endpoint', 'observed_url'],
 'permit_hash': ['permit_sha256'],
 'scope_id': ['scope_id'],
 'approval_hash': ['approval_sha256'],
 'run_id': ['run_id'],
 'stage': ['stage'],
 'dataset': ['dataset'],
 'platform': ['platform'],
 'market': ['market'],
 'checkpoint_hash': ['checkpoint_sha256']}
EDGES = {'envelope': ('provenance',
              'target',
              'authority',
              'metadata',
              'binding',
              'context',
              'listing',
              'source_identity',
              'fields',
              'product',
              'receipt'),
 'review': ('provenance',
            'target',
            'authority',
            'metadata',
            'binding',
            'context',
            'listing',
            'itemReviewed',
            'source_identity',
            'fields',
            'product',
            'receipt'),
 'application': ('metadata',
                 'binding',
                 'target',
                 'provenance',
                 'source_identity',
                 'fields',
                 'listing',
                 'receipt'),
 'provenance': ('product', 'receipt', 'target', 'binding', 'source_identity', 'listing', 'authority'),
 'metadata': ('product', 'receipt', 'binding', 'target', 'listing', 'source_identity'),
 'target': ('authority', 'product', 'receipt', 'listing', 'context'),
 'authority': ('context', 'binding', 'receipt', 'listing'),
 'context': ('listing', 'product', 'receipt'),
 'fields': ('product', 'receipt', 'listing', 'binding'),
 'binding': ('product', 'receipt', 'listing'),
 'source_identity': ('product', 'listing', 'receipt'),
 'itemReviewed': ('product', 'receipt', 'listing'),
 'listing': (),
 'product': (),
 'receipt': ()}
SLOT = {alias:slot for slot,aliases in SLOTS.items() for alias in aliases}
ROLE = {'kind','representation','fromDeveloper'}
REASONS = dict(store='SOURCE',package='PACKAGE',listing_id='LISTING',listing_url='URL',
               listing_version='VERSION',job_id='JOB',job_hash='JOB',purpose='PURPOSE',
               page_no='PAGE',page_start='PAGE',page_end='PAGE',permit_hash='PERMIT',
               observed_endpoint='URL',market='MARKET',stage='TASK',task_id='TASK',
               task_hash='TASK',attempt_id='TASK',checkpoint_hash='TASK')
REASONS.update({s:'PDP' for s in SLOTS if s.startswith('pdp_')})


class Problem(ValueError):
    """Diagnostics contain grammar positions, never untrusted field values."""
    def __init__(self, disposition, issues, capture=None):
        self.disposition = disposition
        self.issues = issues
        self.capture = capture
        super().__init__(','.join(sorted({v['reason'] for v in issues})))


def unique(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise Problem('quarantined',[dict(reason='DUPLICATE_KEY',path='/')])
    return d


def loads(value):
    def bad(_):
        raise ValueError('nonfinite number')
    return json.loads(value, object_pairs_hook=unique, parse_constant=bad)


def stamp(s):
    v = datetime.fromisoformat(s.replace('Z','+00:00'))
    if v.utcoffset() is None:
        raise ValueError('missing zone')
    return v


def pack(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()


@dataclass(frozen=True)
class Capture:
    body: bytes
    locator: str
    observed_at: str
    receipt: str
    pdp: str

    def signature(self):
        return dict(schema='capture/1',sha256=sha256(self.body).hexdigest(),bytes=len(self.body),
                    locator=self.locator,observed_at=self.observed_at,receipt=self.receipt,pdp=self.pdp)


@dataclass(frozen=True)
class Bound:
    profile: str
    slots: tuple
    name: str | None
    start: str
    end: str

    @classmethod
    def bind(cls,profile,authority,name,start,end):
        if profile not in ENABLED:
            raise Problem('unknown',[dict(reason='UNSUPPORTED_VARIANT',path='/')])
        if authority.get('dataset')!='synthetic':
            raise Problem('unknown',[dict(reason='UNATTESTED',path='/')])
        page=authority['page_no']
        if type(page)!=int or page<1:
            raise ValueError('invalid reserved page')
        return cls(profile,tuple(sorted(dict(authority,page_start=(page-1)*20,page_end=page*20).items())),
                   name,start,end)


@dataclass(frozen=True)
class Observation:
    pointer: str
    role: str
    source_id: str
    text: str
    stars: int
    date: str | None
    store: str
    package: str
    version: str
    url: str
    observed: str
    speaker_proof: tuple

    def stable_key(self):
        return digest([self.store,self.package,self.version,self.source_id])

    def content(self):
        return digest([self.role,self.text,self.stars,self.date])

    def unit(self):
        return digest([self.stable_key(),self.content()])


def unpack(bound, capture):
    """Decode only the explicitly supported media subset. Never resolve a URI."""
    raw=capture.body.decode('utf-8','strict')
    if not bound.profile.startswith('MK-'):
        return loads(raw),''
    from collect_html import Document
    doc=Document()
    doc.feed(raw)
    if len(doc.scripts)>MAX_BLOCKS:
        raise Problem('unknown',[dict(reason='LIMIT',path='/')])
    nodes=[]
    for i,(attrs,text) in enumerate(doc.scripts):
        if attrs.get('type')!='application/ld+json':
            continue
        root=loads(text)
        for j,obj in enumerate(root if type(root)==list else [root]):
            if type(obj)!=dict or '@graph' in obj or obj.get('@context','https://schema.org')!='https://schema.org':
                raise Problem('unknown',[dict(reason='UNSUPPORTED_VARIANT',path='/')])
            nodes.append((obj,'/script/'+str(i)+('/'+str(j) if type(root)==list else '')))
    if len(nodes)!=1:
        raise Problem('unknown' if not nodes else 'quarantined',[dict(reason='AMBIGUOUS_APPLICATION',path='/')])
    return nodes[0]


class Preflight:
    def __init__(self,bound,capture):
        self.bound=bound
        self.profile=bound.profile
        self.host=self.profile in ('HOST-S/1','IOS-H/1')
        self.mk=self.profile.startswith('MK-')
        self.cap=capture
        self.exp=dict(bound.slots)
        self.conflicts=[]
        self.unknown=[]
        self.paths=[]
        self.row_hashes=[]
        self.offer_count=None
        self.rows=[]
        self.speakers=defaultdict(list)

    def issue(self,why,path,slot='',unknown=False):
        dest=self.unknown if unknown else self.conflicts
        dest.append(dict(reason=why,path=path or '/',slot=slot))

    def required(self,obj,path,names):
        for key in names.split():
            if key not in obj or obj[key] is None:
                self.issue('MISSING_REQUIRED',path+'/'+key,key,True)

    def string(self,val,path,maximum=None):
        if type(val)!=str or not val.strip() or maximum and len(val)>maximum:
            self.issue('TYPE',path)
            return False
        return True

    def slot(self,k,v,path):
        key=SLOT[k]
        expected=self.exp.get(key)
        self.paths.append((path,key,digest(v)))
        if v is None:
            self.issue('MISSING_REQUIRED',path,key,True)
        elif type(v) is not (int if key in ('page_no','page_start','page_end') else str):
            self.issue('TYPE',path,key)
        elif expected is None or type(v)!=type(expected) or v!=expected:
            reason=REASONS.get(key,'AUTHORITY')
            if key=='store' and self.profile=='IOS-H/1' and v.startswith('apple.'):
                reason='MARKET'
            self.issue(reason,path,key)
            if key=='listing_url' and isinstance(v,str):
                from urllib.parse import urlsplit
                self.conflicts[-1]['foreign_store']=urlsplit(v).hostname!=urlsplit(expected).hostname

    def scan(self,obj,node,path,allowed=(),row=None,depth=0):
        if depth>MAX_EDGES:
            self.issue('DEPTH',path,unknown=True)
            return
        if type(obj)!=dict:
            self.issue('TYPE',path)
            return
        for k,v in obj.items():
            p=path+'/'+k
            if k in SLOT:
                self.slot(k,v,p)
            elif k in EDGES.get(node,()):
                self.scan(v,k,p,row=row,depth=depth+1)
            elif k in ROLE:
                if row is not None and node in ('review','metadata','binding','provenance','fields'):
                    self.speakers[row].append((k,v,p))
                else:
                    self.issue('UNCLASSIFIED_PATH',path,unknown=True)
            elif k=='@id' and node in ('application','product','listing','itemReviewed'):
                if type(v)==str and v.startswith('#'):
                    self.issue('UNRESOLVED',p,unknown=True)
                else:
                    self.slot('url',v,p)
            elif k=='@id' and node=='review' and self.profile=='MK-C/1':
                self.string(v,p,1024)
            elif k=='@type' and node in ('application','product','listing','itemReviewed'):
                if v!='SoftwareApplication':
                    self.issue('SUBJECT',p)
            elif k=='@type' and node=='review' and self.mk:
                if v!='Review':
                    self.issue('ROLE',p)
            elif k=='display' and node in ('review','application'):
                if type(v)!=dict or set(v)!={'extensions'} or type(v['extensions'])!=dict:
                    self.issue('UNCLASSIFIED_PATH',p,unknown=True)
            elif k in allowed:
                continue
            else:
                self.issue('UNCLASSIFIED_PATH',path,unknown=True)

    def speaker(self,row):
        flags={}
        for k,v,p in self.speakers[row]:
            if type(v) is not (bool if k=='fromDeveloper' else str):
                self.issue('TYPE',p,k)
                continue
            if k in flags and flags[k]!=v:
                self.issue('ROLE',p,k)
            flags[k]=v
        declared=flags.get('fromDeveloper')
        pair=(flags.get('kind'),flags.get('representation'))
        publisher=(pair==('feature','publisher_declaration') and declared is not False or
                   pair==(None,None) and declared is True)
        user=declared is not True and pair[0] in (None,'review') and pair[1] in (None,'raw_public_excerpt')
        if not (user or publisher and not self.host):
            self.issue('ROLE',row,'speaker')
            self.conflicts[-1]['author_conflict']=declared is True and self.host
        return 'publisher' if publisher else 'user'

    def observe(self,x,path,app):
        if type(x)!=dict:
            self.issue('TYPE',path)
            return
        if self.host:
            allowed='schema_version evidence_id source_id observed_at published_at stars text'
            self.required(x,path,'source source_id scope url version market dataset kind representation observed_at stars text')
            rid,txt,date,stars=x.get('source_id'),x.get('text'),x.get('published_at'),x.get('stars')
            store,package,version,url=x.get('source'),x.get('scope'),x.get('version'),x.get('url')
            observed=x.get('observed_at')
            if observed is not None:
                try:
                    if not stamp(self.bound.start)<=stamp(observed)<=stamp(self.bound.end):
                        self.issue('WINDOW',path+'/observed_at')
                except (AttributeError,TypeError,ValueError):
                    self.issue('WINDOW',path+'/observed_at')
            if 'schema_version' in x and (type(x['schema_version'])!=int or x['schema_version']!=1):
                self.issue('TYPE',path+'/schema_version')
        elif self.mk:
            allowed='reviewBody reviewRating datePublished author'
            self.required(x,path,'reviewBody reviewRating'+(' @type' if self.profile=='MK-C/1' else ''))
            txt,date=x.get('reviewBody'),x.get('datePublished')
            score=x.get('reviewRating')
            if type(score)==dict:
                self.required(score,path+'/reviewRating','ratingValue')
                if set(score)-{'ratingValue'}:
                    self.issue('UNCLASSIFIED_PATH',path+'/reviewRating',unknown=True)
                stars=score.get('ratingValue')
            else:
                stars=None
                if score is not None:
                    self.issue('TYPE',path+'/reviewRating')
            if 'author' in x:
                self.aux(x['author'],path+'/author',{'name','url'})
            rid=x.get('@id','fallback:'+digest([txt,date,stars]))
            url,version=app.get('url'),app.get('softwareVersion')
            store,package=self.locator(url,'myket')
            observed=self.cap.observed_at
        else:
            allowed='id comment rate date'
            self.required(x,path,'id comment rate')
            rid,txt,stars,date=x.get('id'),x.get('comment'),x.get('rate'),x.get('date')
            observed=self.cap.observed_at
            url,version=app.get('listingUrl'),app.get('listingVersion')
            store,package=self.locator(url,'bazaar')
        self.scan(x,'review',path,allowed.split(),row=path)
        role=self.speaker(path)
        if rid is not None:
            self.string(rid,path+'/source_id',1024)
        if txt is not None:
            self.string(txt,path+'/text')
        if stars is not None and (type(stars)!=int or not 1<=stars<=5):
            self.issue('TYPE_OR_RANGE',path+'/stars','stars')
        if date is not None:
            self.string(date,path+'/date')
        self.rows.append(Observation(path,role,rid,txt,stars,date,store,package,version,url,observed,
                                     tuple(p for _,_,p in self.speakers[path])))

    def locator(self,url,store):
        if type(url)!=str:
            return None,None
        m=re.fullmatch(r'https://(cafebazaar|myket)\.ir/app/([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)',url)
        if not m:
            self.issue('URL','/application/url')
            return None,None
        return {'cafebazaar':'bazaar','myket':'myket'}[m[1]],m[2]

    def aux(self,obj,path,allowed):
        if type(obj)!=dict or set(obj)-allowed:
            self.issue('UNCLASSIFIED_PATH',path,unknown=True)
        elif not all(type(v)==str for v in obj.values()):
            self.issue('TYPE',path)

    def process(self):
        doc,prefix=unpack(self.bound,self.cap)
        if type(doc)!=dict:
            self.issue('TYPE','/')
            return
        stack=[(doc,0)]
        while stack:
            val,depth=stack.pop()
            if depth>MAX_DEPTH:
                self.issue('LIMIT','/',unknown=True)
                return
            if type(val) in (dict,list):
                stack.extend((u,depth+1) for u in (val.values() if type(val)==dict else val))
        if self.cap.locator!=self.exp.get('observed_endpoint'):
            self.issue('URL','/transport')
        if self.host:
            if self.exp['page_no']!=1:
                self.issue('PAGE_UNPROVEN','/rows',unknown=True)
            keys='source_receipt status tool_calls seconds model_seconds rows'
            self.scan(doc,'envelope','',keys.split())
            self.required(doc,'',keys+' task_id permit_sha256 checkpoint_sha256')
            if doc.get('status')!='ok' or type(doc.get('tool_calls'))!=int or doc['tool_calls']!=1:
                self.issue('TASK','/status')
            if doc.get('source_receipt')!=self.cap.receipt or not self.cap.receipt:
                self.issue('UNATTESTED','/source_receipt',unknown=True)
            rows,base=doc.get('rows'),'/rows'
        elif self.mk:
            if self.exp['page_no']!=1:
                self.issue('PAGE_UNPROVEN',prefix,unknown=True)
            keys='url softwareVersion name review @type'
            self.required(doc,prefix,keys+(' @context' if self.profile=='MK-C/1' else ''))
            allowed='name review description applicationCategory aggregateRating publisher inLanguage image'
            if self.profile=='MK-C/1':
                allowed+=' @context'
            self.scan(doc,'application',prefix,allowed.split())
            if doc.get('name') is not None and doc['name']!=self.bound.name:
                self.issue('PDP',prefix+'/name')
            for k in ('description','applicationCategory','inLanguage','name','image'):
                if k in doc:
                    self.string(doc[k],prefix+'/'+k)
            if 'publisher' in doc:
                self.aux(doc['publisher'],prefix+'/publisher',{'name'})
            if 'aggregateRating' in doc:
                rating=doc['aggregateRating']
                if type(rating)!=dict or set(rating)-{'ratingValue','reviewCount','ratingCount'}:
                    self.issue('UNCLASSIFIED_PATH',prefix+'/aggregateRating',unknown=True)
                elif any(type(v) not in (int,float) for v in rating.values()):
                    self.issue('TYPE',prefix+'/aggregateRating')
            rows,base=doc.get('review'),prefix+'/review'
        else:
            for k in ('singleReply','reviewReply'):
                self.scan(doc,'envelope',prefix,[k])
                self.required(doc,prefix,k)
                doc=doc.get(k)
                prefix+='/'+k
                if type(doc)!=dict:
                    if doc is not None:
                        self.issue('TYPE',prefix)
                    return
            self.scan(doc,'envelope',prefix,['reviews'])
            self.required(doc,prefix,'packageName listingUrl listingVersion reviews')
            if self.exp['page_no']>1 and not (set(doc)&{'page','pageNumber','page_number'} or
                                               {'start','end'}<=set(doc)):
                self.issue('PAGE_UNPROVEN',prefix,unknown=True)
            rows,base=doc.get('reviews'),prefix+'/reviews'
        if not isinstance(rows,list):
            if rows is not None:
                self.issue('TYPE',base)
            return
        self.offer_count=len(rows)
        for i,x in enumerate(rows):
            self.row_hashes.append(sha256(pack(x)).hexdigest())
            self.observe(x,base+'/'+str(i),doc)
        if not rows:
            self.issue('EMPTY',base,unknown=True)

    def run(self):
        try:
            self.process()
        except Problem as exc:
            exc.capture=self.cap.signature()
            raise
        except (TypeError,ValueError,IndexError,KeyError,AttributeError,RecursionError,OverflowError) as exc:
            raise Problem('quarantined',[dict(reason='TYPE',path='/')],self.cap.signature()) from exc
        if self.conflicts or self.unknown:
            raise Problem('quarantined' if self.conflicts else 'unknown',
                          self.conflicts+self.unknown,self.cap.signature())
        return tuple(self.rows)


def fact_index(profile, target, rec, scope, checkpoint):
    t,p=rec['task'],rec['execution_permit']
    return Bound.bind(profile,dict(
        store=target.store,package=target.package,listing_id=target.listing,
        listing_url=target.url,listing_version=target.version,job_id=target.job,
        job_hash=target.job_hash,purpose=target.purpose,pdp_receipt_hash=target.origin,
        pdp_task_id=t['profile_task'],pdp_attempt_id=t['profile_attempt'],
        task_hash=digest(t),task_id=target.task,attempt_id=target.attempt,page_no=target.page,
        observed_endpoint=rec.get('url',target.url),permit_hash=target.permit,
        scope_id=p['scope_id'],approval_hash=p['approval'],run_id=p['run_id'],
        stage=t['stage'],dataset=scope['dataset'],market=scope['market'],platform=scope['platform'],
        checkpoint_hash=checkpoint),rec.get('review_profile_name'),rec['started_at'],rec['finished_at'])


def page_kind(store,raw):
    if store=='bazaar':
        return 'BZ-J/1'
    if store=='myket':
        from collect_html import Document
        page=Document()
        page.feed(raw)
        for a,t in page.scripts:
            if a.get('type')=='application/ld+json':
                payload=loads(t)
                for x in payload if type(payload)==list else [payload]:
                    if type(x)==dict and '@graph' in x:
                        return 'MK-G/1'
                    if type(x)==dict and '@context' in x:
                        return 'MK-C/1'
        return 'MK-I/1'
    if store.startswith('apple.'):
        return 'IOS-H/1'
    if store.startswith('catalog.'):
        return 'HOST-S/1'
    return 'OTHER/0'


def attest(log,rows,locator):
    """Independent, pinned synthetic log. Never synthesize an absent log."""
    def deny(status,reason):
        raise Problem(status,[dict(reason=reason,path='/attestation')])
    if not log or type(log)!=dict:
        deny('unknown','UNATTESTED')
    if log.get('closed') is not False:
        deny('denied','ATTEMPT_CLOSED')
    if log.get('source_receipt') in log.get('consumed',()):
        deny('denied','RECEIPT_REUSE')
    proof=log.get('proof')
    if not proof or not proof.get('observed_locator') or proof.get('issuer')!='independent-fixture-log':
        deny('unknown','UNATTESTED')
    if (proof.get('capture_hash')!=sha256(pack(rows)).hexdigest()
        or proof.get('observed_locator')!=locator or not proof.get('attempt')
        or proof['attempt']!=log.get('attempt') or not proof.get('source_receipt')
        or proof['source_receipt']!=log.get('source_receipt')):
        deny('quarantined','PROOF_DRIFT')
    if not stamp(log['reservation_start'])<=stamp(proof['recorded_at'])<=stamp(log['end']):
        deny('quarantined','WINDOW')
    return proof
