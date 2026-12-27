"""Extract a bounded sample from public HTML, no auth, no retries or identity harvesting."""
from ideayab_engine.secure_io import write as write_local
import argparse
import datetime as dt
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urlsplit
# Collection is archive-only. No HTTP client is imported.
from urllib.error import HTTPError, URLError
from collect import now, normalize_date
LIMIT=8_000_000
def source_url(source,key,page=1):
    if type(page) is not int or not 1 <= page <= 5 or (page != 1 and source not in ('karlancer','ponisha')): raise ValueError('unsupported page')
    if source in ("bazaar","myket"):
        if not re.fullmatch(r"[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)+",key): raise ValueError("app package expected")
        host="cafebazaar.ir" if source=="bazaar" else "myket.ir"
        return f"https://{host}/app/{key}"
    if source=="basalam":
        if not re.fullmatch(r"[\w.-]+/[1-9][0-9]*",key) or key.split("/")[0] in (".",".."): raise ValueError("vendor/product ID expected")
        vendor,pid=key.split("/")
        return f"https://basalam.com/{quote(vendor)}/product/{pid}"
    if not key.strip() or len(key)>200: raise ValueError("search phrase expected")
    if source=="karlancer": return "https://www.karlancer.com/search?q="+quote(key)+(f"&page={page}" if page>1 else "")
    if source=="ponisha": return "https://ponisha.ir/search/projects?query="+quote(key)+(f"&page={page}" if page>1 else "")
    raise ValueError("unsupported source")

class Document(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.scripts=[]; self.links=[]; self.script=None
        self.article=None; self.articles=[];self.capture=None;self.parts=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="script":
            self.script=(a,[])
        if tag=="a" and a.get("href"): self.links.append(a["href"])
        if tag=="article" and any(c.endswith("__review") for c in a.get("class","").split()):
            self.article={"paras":[],"spans":[],"stars":None}
        if self.article is not None:
            label=a.get("aria-label","")
            match=re.search(r"([1-5]) of 5",label)
            if match:self.article["stars"]=int(match.group(1))
            if tag in ("p","span") and self.capture is None:
                self.capture=tag;self.parts=[]
    def handle_data(self,data):
        if self.script is not None:self.script[1].append(data)
        if self.capture is not None:self.parts.append(data)
    def handle_endtag(self,tag):
        if tag=="script" and self.script is not None:
            a,parts=self.script; self.scripts.append((a,"".join(parts)));self.script=None
        if self.article is not None:
            if tag==self.capture:
                self.article["paras" if tag=="p" else "spans"].append("".join(self.parts).strip());self.capture=None
            if tag=="article":
                self.articles.append(self.article);self.article=None;self.capture=None
    def jsons(self,id=None):
        for attrs,raw in self.scripts:
            if (id is None and attrs.get("type")=="application/ld+json") or (id is not None and attrs.get("id")==id):
                try: yield json.loads(raw)
                except json.JSONDecodeError: continue

def record(source,key,url,kind,body,idx,rid=None,stars=None,date=None,**extra):
    if not isinstance(body,str) or not body.strip(): return None
    row = dict(schema_version=1,evidence_id=f"{source}:{key}:{rid or idx}",source=source,source_id=str(rid) if rid is not None else None,url=url,observed_at=now(),published_at=normalize_date(date),market="IR",kind=kind,text=body.strip(),scope=key,dataset="real",stars=stars if type(stars) is int and 1<=stars<=5 else None,**extra)
    if kind in ('review','question'):
        if date is not None and 'published_at_raw' not in row:row['published_at_raw']=date
        # Low-level parse preserves historical raw extraction semantics.
        # The adapter and standalone ingest normalize before writing evidence.
    return row


def ts_millis(value):
    if type(value) not in (int,float): return None
    try:return dt.datetime.fromtimestamp(value/1000,dt.timezone.utc).isoformat()
    except (ValueError,OverflowError,OSError):return None

class TextOnly(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.parts=[]
    def handle_data(self,value):self.parts.append(value)
def plain(body):
    if not isinstance(body,str):return None
    p=TextOnly();p.feed(body);return " ".join(p.parts)

def parse(source,key,html,page=1):
    url=source_url(source,key,page);doc=Document();doc.feed(html);rows=[];reported=None;counter_type=None;notes=[]
    if source in ("bazaar","myket"):
        raise ValueError("unattested native review archive; use schema 5 with a bound profile and source receipt")
    elif source=="basalam":
        pid=key.split("/")[-1]
        for state in doc.jsons("__NEXT_DATA__"):
            for q in state.get("props",{}).get("pageProps",{}).get("dehydratedState",{}).get("queries",[]):
                d=q.get("state",{}).get("data")
                if not isinstance(d,dict) or str((d.get("core") or {}).get("id"))!=pid:continue
                block=d.get("review",{});reported=block.get("totalCount");counter_type="review.totalCount"
                for i,r in enumerate(block.get("reviews",[]),1):
                    if str(r.get("productId"))!=pid or r.get("parentId") or r.get("isPublic") is False:continue
                    rows.append(record(source,key,url,"review",r.get("description"),i,rid=r.get("id"),stars=r.get("star"),date=r.get("createdAt")))
                notes.append("Only first embedded page. Parent replies excluded.")
    elif source=="karlancer":
        for state in doc.jsons("ng-state"):
            for entry in state.values():
                if not isinstance(entry,dict) or not isinstance(entry.get("b"),dict):continue
                data=entry["b"].get("data")
                if not isinstance(data,dict) or not isinstance(data.get("projects"),dict):continue
                block=data["projects"]
                if block.get("current_page")!=page: raise ValueError("page mismatch")
                reported=block.get("total");counter_type="search total"
                for i,r in enumerate(block.get("data",[]),1):
                    slug=r.get("url")
                    if not isinstance(slug,str) or "/" in slug or slug in (".",".."):continue
                    purl="https://www.karlancer.com/projects/"+quote(slug,safe="")
                    rows.append(record(source,key,purl,"job",plain(r.get("description")),i,rid=r.get("id"),date=r.get("created_at"),title=r.get("title"),raw_budget={"min":r.get("min_budget"),"max":r.get("max_budget"),"currency":None},relative_time=r.get("past_time"),status=r.get("status"),source_page=url))
                notes.append("Search candidates; full project status, currency, dates and budget range require detail verification.")
    elif source=="ponisha":
        for state in doc.jsons("__NEXT_DATA__"):
            for q in state.get("props",{}).get("pageProps",{}).get("dehydratedState",{}).get("queries",[]):
                qkey=q.get("queryKey",[])
                if qkey[:2]!=["search","projects"]:continue
                block=q["state"]["data"];pager=block["meta"]["pagination"]
                if pager.get("current_page")!=page:raise ValueError("page mismatch")
                reported=pager.get("total_items");counter_type="search total"
                for i,r in enumerate(block.get("data",[]),1):
                    rid=str(r["id"])
                    path=next((x for x in doc.links if re.match(r"^/project/"+re.escape(rid)+"/",x)),None)
                    purl="https://ponisha.ir"+path if path else url
                    rows.append(record(source,key,purl,"job",plain(r.get("description")),i,rid=rid,date=ts_millis(r.get("approved_at")),title=r.get("title"),raw_budget={"min":r.get("amount_min"),"max":r.get("amount_max"),"currency":None},source_page=url,link_matched=bool(path)))
                notes.append("Search candidates; currency and actual paid amount not verified.")
    else: raise ValueError("unsupported source")
    rows=[r for r in rows if r is not None]
    return rows,{"source":source,"key":key,"url":url,"status":"sample_read" if rows else "no_usable_text","observed_at":now(),"reported_count":reported,"counter_type":counter_type,"extracted":len(rows),"notes":notes}

def fetch(url):
    from ideayab_engine.execution import archive_only
    archive_only()

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("source",choices=["bazaar","myket","basalam","karlancer","ponisha"]);a.add_argument("key")
    a.add_argument("--html",help="Previously captured authorized HTML (no live fetch)")
    a.add_argument("--public-access-confirmed",action="store_true");a.add_argument("--output",required=True);a.add_argument("--log",required=True)
    opt=a.parse_args()
    if not opt.html and not opt.public_access_confirmed:a.error("verify public access and terms before live fetch")
    if Path(opt.output).resolve()==Path(opt.log).resolve():a.error("output and log paths must differ")
    url=source_url(opt.source,opt.key)
    try:
        if opt.html:
            b=Path(opt.html).read_bytes()
            if len(b)>LIMIT:raise ValueError("HTML exceeds limit")
            html=b.decode("utf-8-sig");method="captured_html"
        else:html=fetch(url);method="live_html"
        rows,log=parse(opt.source,opt.key,html);log["method"]=method
        from evidence import normalize_ingest_date
        rows=[normalize_ingest_date(r) for r in rows]
    except HTTPError as e:
        rows=[];log={"source":opt.source,"url":url,"status":"blocked" if e.code in (401,403,429,490) else "unavailable","http_status":e.code,"extracted":0}
    except (URLError,TimeoutError,ValueError,TypeError,KeyError,AttributeError,OSError) as e:
        rows=[];log={"source":opt.source,"url":url,"status":"unavailable","error":type(e).__name__,"extracted":0}
    write_local(opt.output,"".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows))
    write_local(opt.log,json.dumps(log,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(log,ensure_ascii=False))
    return 0 if log["status"]=="sample_read" else 2
if __name__=="__main__":raise SystemExit(main())
