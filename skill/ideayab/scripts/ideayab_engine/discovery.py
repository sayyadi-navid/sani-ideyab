"""Small, bounded public-discovery adapters; evidence of market attention, not sales.

No account, cookies, arbitrary URL fetching, API keys, or redirects. Search
results are normalized separately from core review/job collection.
"""
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, Request
from .transport import NoRedirect, Result

ENDPOINTS = {
    "appstore": "https://itunes.apple.com/search",
    "github-repos": "https://api.github.com/search/repositories",
    "github-issues": "https://api.github.com/search/issues",
    "hackernews": "https://hn.algolia.com/api/v1/search",
    "hackernews-comments": "https://hn.algolia.com/api/v1/search",
    "stackexchange": "https://api.stackexchange.com/2.3/search/advanced",
}
SUPPORTED = tuple(ENDPOINTS)
UNSUPPORTED = {
    "google-play": "No public unauthenticated consumer search/review API confirmed; manual authorized public research only.",
    "instagram": "No approved anonymous search API implemented.",
    "x": "No approved anonymous search API implemented.",
    "youtube": "No anonymous Data API integration implemented; use approved public research.",
    "reddit": "No approved anonymous search API implemented.",
    "linkedin": "No approved anonymous search API implemented.",
    "telegram": "No approved general public search API implemented.",
    "facebook": "No approved anonymous search API implemented.",
}
MAX_RESPONSE = 3_000_000
MAX_TEXT = 1200
# Public Stack Exchange sites; additional sites require explicit review.
STACK_SITES = {"stackoverflow","superuser","webapps","money","softwareengineering",
               "freelancing","startups","ux","askubuntu","datascience"}

class TextOnly(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]
        self.hidden=0
    def handle_starttag(self, tag, attrs):
        if tag in {"script","style"}: self.hidden+=1
        elif tag in {"br","p","div","li"}: self.parts.append(" ")
    def handle_endtag(self, tag):
        if tag in {"script","style"} and self.hidden: self.hidden-=1
        elif tag in {"p","div","li"}: self.parts.append(" ")
    def handle_data(self,data):
        if not self.hidden: self.parts.append(data)

def clean(value, html=False):
    if not isinstance(value,str): return ""
    if html:
        parser=TextOnly()
        parser.feed(value)
        parser.close()
        value="".join(parser.parts)
    return " ".join(value.split())[:MAX_TEXT]

def iso(value):
    if not isinstance(value,str) or not value.strip(): return None
    try:
        date=datetime.fromisoformat(value.replace("Z","+00:00"))
        if date.tzinfo is None: return None
        return date.astimezone(timezone.utc).isoformat()
    except (ValueError,TypeError,OverflowError): return None

def epoch(value):
    if type(value) is not int or value<0: return None
    try: return datetime.fromtimestamp(value,timezone.utc).isoformat()
    except (ValueError,OverflowError,OSError): return None

def public_url(value, hosts=None):
    if not isinstance(value,str): return None
    try:
        u=urlsplit(value)
        if (u.scheme=="https" and u.hostname and not u.username and not u.password
            and u.port in (None,443) and (hosts is None or u.hostname in hosts)):
            return value
    except ValueError: pass
    return None

def sid(value):
    if type(value) is int and value>0: return str(value)
    if isinstance(value,str) and re.fullmatch(r"[1-9][0-9]{0,20}",value): return value
    return None

def count(value):
    return value if type(value) is int and value>=0 else None

def number(value):
    return value if type(value) in {int,float} and 0<=value<10**13 else None

def request_public_json(url):
    """Fixed-endpoint GET only; stop on HTTP/access limits and malformed responses."""
    try:
        u=urlsplit(url)
        origin_path=f"{u.scheme}://{u.netloc}{u.path}"
        if origin_path not in ENDPOINTS.values() or not u.query or u.fragment:
            raise ValueError
        if not public_url(url): raise ValueError
    except (ValueError,TypeError): return Result("invalid",reason="unapproved_discovery_endpoint")
    from .execution import consume
    timeout=consume(url,"json",None)
    headers={"Accept":"application/json","User-Agent":"Ideayab/1.11 public research"}
    if u.hostname=="api.github.com": headers["Accept"]="application/vnd.github+json"
    try:
        with build_opener(NoRedirect()).open(Request(url,headers=headers,method="GET"),timeout=timeout) as rsp:
            ct=rsp.headers.get("Content-Type","").lower()
            # iTunes Search historically returns application/javascript for JSON.
            if "json" not in ct and not (u.hostname=="itunes.apple.com" and "javascript" in ct):
                return Result("unavailable",http_status=rsp.status,reason="unexpected_content_type")
            from .execution import read_limit
            cap=read_limit(MAX_RESPONSE)
            raw=rsp.read(cap)
            if len(raw)>=cap:
                return Result("unavailable",http_status=rsp.status,reason="size_limit",received_bytes=len(raw))
            try: body=raw.decode("utf-8-sig")
            except UnicodeError: return Result("unavailable",http_status=rsp.status,reason="invalid_encoding",received_bytes=len(raw))
            return Result("ok",body=body,http_status=rsp.status,received_bytes=len(raw),
                          observed_url=rsp.geturl() if callable(getattr(rsp,"geturl",None)) else None)
    except HTTPError as exc:
        after=exc.headers.get("Retry-After") if exc.headers else None
        status="blocked" if exc.code in {401,403,429,490} else "unavailable"
        return Result(status,http_status=exc.code,reason="http_error",retryable=exc.code in {408,425,500,502,503,504},retry_after=after)
    except (TimeoutError,URLError,OSError):
        return Result("unavailable",reason="transport_error",retryable=True)

def _record(source, ident, url, market, scope, text, published, observed, kind, typ, meta):
    if not ident or not url or not text: return None
    return {"schema_version":1,"evidence_id":f"{source}:{market}:{ident}","source":source,
            "source_id":ident,"url":url,"observed_at":observed,"published_at":published,
            "market":market,"kind":kind,"text":text,"scope":scope,"dataset":"real",
            "discovery_type":typ,"discovery_metadata":meta}

def _normalize(source,item,market,observed):
    if not isinstance(item,dict): return None
    if source=="appstore":
        ident=sid(item.get("trackId"))
        url=public_url(item.get("trackViewUrl"),{"apps.apple.com","itunes.apple.com"})
        title=clean(item.get("trackName"))
        if not title:return None
        desc=clean(item.get("description"))
        text=clean(title+(" — "+desc if desc else ""))
        meta={"title":title,"seller":clean(item.get("sellerName")),
              "rating":number(item.get("averageUserRating")),
              "rating_count":count(item.get("userRatingCount")),"price":number(item.get("price")),
              "currency":clean(item.get("currency")) or None,"version":clean(item.get("version")) or None,
              "last_release_at":iso(item.get("currentVersionReleaseDate")),
              "storefront":market,"claim_type":"store_listing"}
        return _record(source,ident,url,market,ident,text,iso(item.get("releaseDate")),observed,
                       "feature","app_listing",meta)
    if source=="github-repos":
        ident=sid(item.get("id")); url=public_url(item.get("html_url"),{"github.com"})
        repo=clean(item.get("full_name"))
        if not repo or item.get("private") is not False:return None
        desc=clean(item.get("description")); text=clean(repo+(" — "+desc if desc else ""))
        license=item.get("license")
        meta={"repo":repo,"stars":count(item.get("stargazers_count")),"forks":count(item.get("forks_count")),
              "open_issues":count(item.get("open_issues_count")),
              "archived":item.get("archived") if type(item.get("archived")) is bool else None,
              "pushed_at":iso(item.get("pushed_at")),"language":clean(item.get("language")) or None,
              "license_spdx":clean(license.get("spdx_id")) or None if isinstance(license,dict) else None,
              "claim_type":"repository_metadata"}
        return _record(source,ident,url,market,repo,text,iso(item.get("created_at")),observed,
                       "feature","repository_listing",meta)
    if source=="github-issues":
        # Search qualifier is:issue plus defensive PR exclusion.
        if "pull_request" in item: return None
        ident=sid(item.get("id"));url=public_url(item.get("html_url"),{"github.com"})
        title=clean(item.get("title")); repo_url=public_url(item.get("repository_url"),{"api.github.com"})
        if not title or not repo_url:return None
        repo=urlsplit(repo_url).path.removeprefix("/repos/")
        if not re.fullmatch(r"[^/]+/[^/]+",repo):return None
        body=clean(item.get("body"),html=True)
        meta={"repo":repo,"comments":count(item.get("comments")),"state":clean(item.get("state")),
              "updated_at":iso(item.get("updated_at")),"claim_type":"public_issue_report"}
        return _record(source,ident,url,market,repo,clean(title+(" — "+body if body else "")),
                       iso(item.get("created_at")),observed,"question","repository_issue",meta)
    if source.startswith("hackernews"):
        ident=sid(item.get("objectID"));url=f"https://news.ycombinator.com/item?id={ident}" if ident else None
        is_comment=source=="hackernews-comments"
        title=clean(item.get("story_title") if is_comment else item.get("title"),html=True)
        body=clean(item.get("comment_text") if is_comment else item.get("story_text"),html=True)
        if is_comment and not body:return None
        text=clean(title+(" — "+body if body else ""))
        story=sid(item.get("story_id")) if is_comment else ident
        if not story:return None
        meta={"points":count(item.get("points")),"comments":count(item.get("num_comments")),
              "story_id":story,"claim_type":"public_discussion_not_review"}
        return _record(source,ident,url,market,story,text,iso(item.get("created_at")) or epoch(item.get("created_at_i")),
                       observed,"feature","discussion_comment" if is_comment else "discussion_story",meta)
    if source=="stackexchange":
        ident=sid(item.get("question_id"));url=public_url(item.get("link"))
        title=clean(item.get("title"),html=True)
        # no raw user profiles; official default response is question metadata/title
        meta={"score":item.get("score") if type(item.get("score")) is int else None,
              "answer_count":count(item.get("answer_count")),"views":count(item.get("view_count")),
              "is_answered":item.get("is_answered") if type(item.get("is_answered")) is bool else None,
              "claim_type":"question_title_only"}
        return _record(source,ident,url,market,urlsplit(url).hostname if url else "",title,
                       epoch(item.get("creation_date")),observed,"question","specialized_question",meta)
    return None

def discover(source,query,*,limit=10,country="us",market=None,site="money",
             public_access_confirmed=False,transport=request_public_json,observed_at=None,
             dataset="real"):
    """Return bounded records plus status, never silently interpret failure as empty.

    No pagination yet: one result page, maximum 20 items. 'partial' is expected
    for a truncated search sample. A storefront query isn't domestic Iran evidence.
    An injected transport is intended for offline fixture tests.
    """
    base={"schema_version":1,"source":source,"query":query,"endpoint":None,"market":market,
          "status":"invalid","reason":None,"records":[],"total_hint":None,"http_status":None,
          "retryable":False,"retry_after":None,"limit":limit,"rejected_items":0}
    if not isinstance(source,str) or source not in ENDPOINTS:
        return {**base,"status":"unsupported","reason":UNSUPPORTED.get(source,"No approved adapter implemented.") if isinstance(source,str) else "Invalid source"}
    if dataset not in ("real","synthetic"):
        return {**base,"reason":"invalid_dataset"}
    if dataset=="synthetic" and transport is request_public_json:
        return {**base,"reason":"synthetic_requires_fixture_transport"}
    if public_access_confirmed is not True:
        return {**base,"reason":"public_access_not_confirmed"}
    if not isinstance(query,str) or not query.strip() or len(query)>200 or any(ord(c)<32 for c in query):
        return {**base,"reason":"invalid_query"}
    if type(limit) is not int or not 1<=limit<=20:
        return {**base,"reason":"limit_must_be_1_to_20"}
    q=query.strip()
    if source=="appstore":
        if not isinstance(country,str) or not re.fullmatch(r"[A-Za-z]{2}",country) or country.upper()=="IR":
            return {**base,"reason":"explicit_supported_storefront_required"}
        derived_market=country.upper()
        params={"term":q,"country":country.lower(),"entity":"software","limit":limit}
    elif source.startswith("github-"):
        derived_market="GLOBAL"
        params={"q":q+(" is:issue" if source=="github-issues" else " is:public"),
                "per_page":limit,"page":1}
    elif source.startswith("hackernews"):
        derived_market="GLOBAL"
        params={"query":q,"tags":"comment" if source=="hackernews-comments" else "story","hitsPerPage":limit,"page":0}
    else:
        derived_market="GLOBAL"
        if not isinstance(site,str) or site not in STACK_SITES:
            return {**base,"reason":"unapproved_stackexchange_site"}
        params={"q":q,"site":site,"pagesize":limit,"page":1,"sort":"relevance","order":"desc"}
    if market is not None and market!=derived_market:
        return {**base,"reason":"market_source_mismatch","market":derived_market}
    url=ENDPOINTS[source]+"?"+urlencode(params)
    now=observed_at or datetime.now(timezone.utc).isoformat()
    if not iso(now):return {**base,"reason":"invalid_observed_at"}
    base.update(endpoint=url,market=derived_market)
    if dataset=="real" and transport is not request_public_json:
        raise ValueError("unapproved discovery transport; explicit synthetic replay only")
    result=transport(url)
    base.update(http_status=result.http_status,retryable=result.retryable,retry_after=result.retry_after)
    if result.status!="ok":
        return {**base,"status":result.status,"reason":result.reason}
    try: payload=json.loads(result.body)
    except (TypeError,ValueError):return {**base,"status":"unavailable","reason":"invalid_json"}
    if not isinstance(payload,dict):return {**base,"status":"unavailable","reason":"invalid_json_shape"}
    if source=="appstore":
        items=payload.get("results"); total=count(payload.get("resultCount"))
        more=bool(isinstance(items,list) and len(items)>=limit)
    elif source.startswith("github-"):
        items=payload.get("items");total=count(payload.get("total_count"))
        more=payload.get("incomplete_results") is True or (total is not None and total>limit)
    elif source.startswith("hackernews"):
        items=payload.get("hits");total=count(payload.get("nbHits"))
        more=bool(total is not None and total>limit)
    else:
        items=payload.get("items");total=None
        more=payload.get("has_more") is True
        if type(payload.get("backoff")) is int:
            base["retry_after"]=str(payload["backoff"])
    if not isinstance(items,list):
        return {**base,"status":"unavailable","reason":"invalid_items"}
    records=[];seen=set(); rejected=0
    for item in items[:limit]:
        row=_normalize(source,item,derived_market,now)
        if row is None: rejected+=1; continue
        row["dataset"]=dataset
        if source=="stackexchange":
            expected_host = site+".com" if site in {"stackoverflow","superuser","askubuntu"} else site+".stackexchange.com"
            if urlsplit(row["url"]).hostname!=expected_host:
                rejected+=1; continue
        if row["source_id"] in seen: continue
        seen.add(row["source_id"]);records.append(row)
    if not records and items:
        status="unavailable";reason="all_items_rejected"
    elif more or len(items)>limit or rejected:
        status="partial";reason="bounded_or_incomplete_sample"
    else:
        status="ok";reason="sample_complete_not_population"
    return {**base,"status":status,"reason":reason,"records":records,"total_hint":total,
            "rejected_items":rejected}
