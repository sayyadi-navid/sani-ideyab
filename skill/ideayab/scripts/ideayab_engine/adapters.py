"""Adapter registry; existing validated parsers reused, no second network path."""
from dataclasses import dataclass
import json
import re
from uuid import uuid5,NAMESPACE_URL
from collect import endpoint, parse as parse_json, normalize_date, now
from collect_html import source_url, parse as parse_html
JSON_SOURCES = {'digikala-reviews', 'digikala-questions', 'khanoumi-reviews'}

@dataclass(frozen=True)
class Page:
    rows: list[dict]
    reported_count: int | None
    counter_type: str
    raw_count: int
    notes: tuple[str, ...] = ()

def address(job, page):
    if job.source=='bazaar-reviews':
        if not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+',job.key): raise ValueError('invalid package')
        return 'https://api.cafebazaar.ir/rest-v1/process/ReviewRequest','json'
    if job.source in JSON_SOURCES:
        return (endpoint(job.source, job.key, page), 'json')
    return (source_url(job.source, job.key, page), 'html')

def bazaar_payload(job,page,run_id):
    if job.source!='bazaar-reviews': return None
    cid=uuid5(NAMESPACE_URL,'ideayab:'+run_id).hex
    return {'properties':{'clientVersion':'web','language':2,'clientID':cid,'deviceID':cid},'singleRequest':{'reviewRequest':{'packageName':job.key,'start':(page-1)*20,'end':page*20}}}

def decode(job, page, body):
    if job.source=='bazaar-reviews':
        candidates=json.loads(body)['singleReply']['reviewReply']['reviews']
        rows=[]
        for r in candidates:
            text=r.get('comment'); rid=r.get('id'); stars=r.get('rate'); date=r.get('date')
            if r.get('fromDeveloper') or rid is None or not isinstance(text,str) or not text.strip():continue
            rows.append(dict(schema_version=1,evidence_id=f'bazaar:{job.key}:{rid}',source='bazaar',source_id=str(rid),url='https://cafebazaar.ir/app/'+job.key,observed_at=now(),published_at=normalize_date(date),published_at_raw=date,market='IR',kind='review',text=text.strip(),scope=job.key,dataset='real',stars=stars if type(stars) is int and 1<=stars<=5 else None))
        return Page(rows,None,'unknown',len(candidates),('Public review page; total not supplied by this endpoint.',))
    if job.source in JSON_SOURCES:
        candidates, total, kind, public = parse_json(job.source, job.key, page, json.loads(body))
        rows = []
        for rid, text, date, stars in candidates:
            if not isinstance(text, str) or not text.strip():
                continue
            rows.append(dict(schema_version=1, evidence_id=f'{job.source}:{job.key}:{rid}', source=job.source.split('-')[0], source_id=rid, url=public, observed_at=now(), published_at=normalize_date(date), market='IR', kind=kind, text=text.strip(), scope=job.key, dataset='real', stars=stars if type(stars) is int and 1 <= stars <= 5 else None))
        return Page(rows, total, 'reported_total', len(candidates))
    rows, log = parse_html(job.source, job.key, body, page)
    return Page(rows, log.get('reported_count'), log.get('counter_type') or 'unknown', len(rows), tuple(log.get('notes', [])))
