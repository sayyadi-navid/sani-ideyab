"""Bounded read-only collector for public JSON endpoints. Verify access permission first.
Records partial/blocked runs, never bypasses access checks. Does not log user names.
"""
import argparse
import datetime as dt
import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MAX_BYTES=5_000_000
def now(): return dt.datetime.now(dt.timezone.utc).isoformat()
def fetch(url):
    with urlopen(Request(url,headers={"Accept":"application/json"}),timeout=15) as response:
        raw=response.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES: raise ValueError("response exceeds cap")
        content=response.headers.get("Content-Type","")
        if "json" not in content.lower(): raise ValueError("non-JSON response; possibly restricted")
        return json.loads(raw)
def parse(source,product,page,data):
    if source=="digikala-reviews" or source=="digikala-questions":
        d=data["data"]; pager=d["pager"]
        if pager["current_page"]!=page: raise ValueError("page mismatch")
        questions=source.endswith("questions")
        items=d["questions" if questions else "comments"]
        rows=[(str(r["id"]),r.get("text" if questions else "body"),r.get("created_at"),None if questions else r.get("rate")) for r in items]
        total=pager.get("total_items")
        kind="question" if questions else "review"
        public=f"https://www.digikala.com/product/dkp-{product}/"
    else:
        d=data["data"]
        if d["pageNumber"]!=page: raise ValueError("page mismatch")
        rows=[(str(r["id"]),r.get("description"),r.get("createdAt"),None) for r in d["items"]]
        total=d.get("totalCount"); kind="review"
        public=f"https://www.khanoumi.com/api/cml/v1/products/id/{product}/comments?page_number={page}&page_size=30"
    return rows,total,kind,public
def endpoint(source,product,page):
    if not re.fullmatch(r"[1-9][0-9]*",product): raise ValueError("positive product ID required")
    if source=="digikala-reviews": return f"https://api.digikala.com/v1/rate-review/products/{product}/?page={page}"
    if source=="digikala-questions": return f"https://api.digikala.com/v1/product/{product}/questions/?page={page}"
    if source=="khanoumi-reviews": return f"https://www.khanoumi.com/api/cml/v1/products/id/{product}/comments?page_number={page}&page_size=30"
    raise ValueError("unsupported source")
def normalize_date(value):
    if not isinstance(value,str): return None
    try: dt.datetime.fromisoformat(value.replace("Z","+00:00")); return value
    except ValueError: return None
def collect(source,product,pages,fetcher=fetch,sleep=time.sleep):
    if not 1<=pages<=5: raise ValueError("pages must be 1..5")
    seen=set(); records=[]; log=[]
    for page in range(1,pages+1):
        try:
            rows,total,kind,public=parse(source,product,page,fetcher(endpoint(source,product,page)))
            stamp=now(); added=0
            for rid,body,date,stars in rows:
                if not isinstance(body,str) or not body.strip() or rid in seen: continue
                seen.add(rid); added+=1
                records.append(dict(schema_version=1,evidence_id=f"{source}:{product}:{rid}",source=source.split("-")[0],source_id=rid,url=public,observed_at=stamp,published_at=normalize_date(date),market="IR",kind=kind,text=body.strip(),scope=product,dataset="real",stars=stars if type(stars) is int and 1<=stars<=5 else None))
            log.append(dict(page=page,status="read",reported_total=total,received=len(rows),new_usable=added))
            if not added: break
            if type(total) is int and len(seen)>=total: break
            if page<pages: sleep(2)
        except HTTPError as e:
            log.append(dict(page=page,status="blocked" if e.code in (401,403,429,490) else "unavailable",http_status=e.code)); break
        except (URLError,TimeoutError,ValueError,TypeError,KeyError,AttributeError) as e:
            log.append(dict(page=page,status="unavailable",reason=type(e).__name__)); break
    status="partial" if records and any(x["status"]!="read" for x in log) else ("sample_read" if records else ("no_usable_text" if all(x["status"]=="read" for x in log) else log[-1]["status"]))
    return records,dict(source=source,product=product,observed_at=now(),status=status,pages=log,extracted=len(records),note="Sample only; no completeness claim. A blocked or empty response is not zero demand.")
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",choices=["digikala-reviews","digikala-questions","khanoumi-reviews"])
    p.add_argument("product"); p.add_argument("--pages",type=int,default=1)
    p.add_argument("--output",required=True); p.add_argument("--log",required=True)
    p.add_argument("--public-access-confirmed",action="store_true",help="Confirm this endpoint is publicly and legitimately accessible; stop when restricted.")
    a=p.parse_args()
    if not a.public_access_confirmed: p.error("verify public access and source terms first")
    if Path(a.output).resolve()==Path(a.log).resolve(): p.error("output and log paths must differ")
    records,log=collect(a.source,a.product,a.pages)
    Path(a.output).write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in records),encoding="utf-8")
    Path(a.log).write_text(json.dumps(log,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(log,ensure_ascii=False))
    return 0 if log["status"]=="sample_read" else 2
if __name__=="__main__": raise SystemExit(main())
