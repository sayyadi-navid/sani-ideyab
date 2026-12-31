"""Public search and explainable competitor discovery. No account or hidden endpoints."""
from . import secure_io as sio
import json
import math
import re
import time
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urlsplit
from collect_html import Document, plain
from .transport import request_once
from .models import fingerprint

HOSTS={"bazaar":"cafebazaar.ir","myket":"myket.ir"}
PACKAGE=re.compile(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+\Z")
DIGITS=str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك","01234567890123456789یک")

def normalize(value):
    value=unicodedata.normalize("NFKC",value).translate(DIGITS).replace("\u200c"," ")
    value="".join(ch for ch in value if unicodedata.category(ch) not in {"Mn","Cf"})
    return " ".join(re.sub(r"[^\w\s]"," ",value,flags=re.UNICODE).split()).casefold()

def queries_for(brief,max_queries=20):
    if not isinstance(brief,dict) or not isinstance(brief.get("idea"),str) or not brief["idea"].strip() or len(brief["idea"])>180:
        raise ValueError("idea required")
    if type(max_queries) is not int or not 1<=max_queries<=20:
        raise ValueError("max_queries 1..20")
    out=[]; seen=set()
    for family,values in [("idea",[brief["idea"]]),("synonyms",brief.get("synonyms",[])),
                          ("jobs",brief.get("jobs",[])),("audience",brief.get("audience_queries",[])),
                          ("adjacent",brief.get("adjacent",[])),("feature",brief.get("feature_queries",[])),
                          ("alternative",brief.get("alternative_queries",[])),
                          ("automatic_variants",["اپلیکیشن "+brief["idea"],"برنامه "+brief["idea"],brief["idea"]+" اندروید"])]:
        if not isinstance(values,list) or any(not isinstance(x,str) or not x.strip() or len(x)>200 for x in values):
            raise ValueError("query family requires bounded strings")
        for value in values:
            key=normalize(value)
            if key and key not in seen:
                seen.add(key);out.append({"query":value.strip(),"family":family})
    return out[:max_queries]

def search_url(store,query,page=0):
    if store not in HOSTS or not isinstance(query,str) or not query.strip() or len(query)>200:
        raise ValueError("invalid store/query")
    if type(page) is not int or page<0 or page>(3 if store=="myket" else 0):
        raise ValueError("unsupported page")
    query=quote(query.strip(),safe="")
    if store=="bazaar": return f"https://cafebazaar.ir/s?q={query}"
    return f"https://myket.ir/Search/Apps?keyword={query}&page={page}"

def app_url(store,package):
    if store not in HOSTS or not isinstance(package,str) or not PACKAGE.fullmatch(package):
        raise ValueError("invalid app identity")
    return f"https://{HOSTS[store]}/app/{package}"

def package_from_link(store,href):
    try:
        u=urlsplit(href)
        if u.netloc and (u.scheme!="https" or u.hostname!=HOSTS[store] or u.username or u.password or u.port not in (None,443)):
            return None
        if not u.netloc and u.scheme:return None
        path=u.path.rstrip("/")
        if not path.startswith("/app/"):return None
        package=path[5:]
        return package if PACKAGE.fullmatch(package) else None
    except (ValueError,TypeError):return None

class AppCards(HTMLParser):
    def __init__(self,store):
        super().__init__(convert_charrefs=True);self.store=store;self.cards=[];self.card=None;self.stat=None;self.stats=[];self.category_tag=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="a":
            classes=a.get("class","").split()
            match="rhyme-app-item__details" if self.store=="bazaar" else "app-detail-link"
            package=package_from_link(self.store,a.get("href",""))
            if match in classes and package:
                self.card={"package":package,"title":a.get("title",""),"text":[],"category_parts":[]}
        if self.card is not None and ("app-group" in a.get("class","").split() or "rhyme-app-item__subtitle" in a.get("class","").split()):
            self.category_tag=tag
        if self.card is not None and tag=="img" and not self.card["title"]:
            self.card["title"]=a.get("alt","")
        if tag=="dl" and "stat" in a.get("class","").lower():self.stat={"key":[],"value":[],"capture":None}
        if self.stat is not None and tag in {"dt","dd"}:self.stat["capture"]="key" if tag=="dt" else "value"
    def handle_data(self,data):
        if self.card is not None and data.strip():
            self.card["text"].append(data.strip())
            if self.category_tag:self.card["category_parts"].append(data.strip())
        if self.stat is not None and self.stat["capture"]:self.stat[self.stat["capture"]].append(data)
    def handle_endtag(self,tag):
        if tag=="a" and self.card is not None:
            c=self.card;self.card=None
            title=c["title"].strip() or (c["text"][0] if c["text"] else "")
            self.cards.append({"package":c["package"],"title":title,"snippet":" ".join(c["text"])[:350],
                               "category_hint":" ".join(c["category_parts"]) or None})
        if tag==self.category_tag:self.category_tag=None
        if self.stat is not None:
            if tag in {"dt","dd"}:self.stat["capture"]=None
            if tag=="dl":self.stats.append(("".join(self.stat["key"]).strip(),"".join(self.stat["value"]).strip()));self.stat=None

def parse_cards(store,html,limit=40):
    doc=AppCards(store);doc.feed(html);seen=set();out=[]
    for card in doc.cards:
        if card["package"] in seen:continue
        seen.add(card["package"]);out.append({**card,"url":app_url(store,card["package"])})
    return out[:limit]

class MyketDetailTable(HTMLParser):
    """Only parse visible table within the app detail container."""
    def __init__(self):
        super().__init__(convert_charrefs=True);self.container=0;self.table=False;self.row=None;self.cell=None;self.pairs={}
    def handle_starttag(self,tag,attrs):
        classes=dict(attrs).get("class","").split()
        if tag=="div":
            if "tbl-app-detail" in classes:self.container=1
            elif self.container:self.container+=1
        if self.container and tag=="table":self.table=True
        if self.table and tag=="tr":self.row=[]
        if self.row is not None and tag=="td":self.cell=[]
    def handle_data(self,data):
        if self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        if tag=="td" and self.cell is not None and self.row is not None:
            self.row.append("".join(self.cell).strip());self.cell=None
        if tag=="tr" and self.row is not None:
            if len(self.row)==2:self.pairs[normalize(self.row[0])]=self.row[1]
            self.row=None
        if tag=="table":self.table=False
        if tag=="div" and self.container:self.container-=1

def parse_listing(store,package,html,observed_at):
    """Compatibility inspection only. It cannot mint a source receipt."""
    from .pdp_validity import validate
    url = app_url(store, package)
    checked = validate(store, package, html, expected_url=url, observed_url=url,
                       http_status=200, observed_at=observed_at,
                       url_observation_method="offline_inspection_no_transport")
    return checked["profile"] if checked["usable"] else None

def now():
    return datetime.now(timezone.utc).isoformat()

def atomic(path,data):
    sio.write(path,json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n",rotate=True)

def search(store,query,page=0,*,transport=request_once,confirmed=False):
    from .execution import require_replay,replay
    require_replay(transport)
    if not confirmed:raise ValueError("public access confirmation required")
    url=search_url(store,query,page)
    r=transport(url,"html")
    cards=parse_cards(store,r.body or "") if r.status=="ok" else []
    # Empty HTML can be a changed layout, not proof of no matching apps.
    status="sample" if cards else "unverified_empty" if r.status=="ok" else r.status
    return {"store":store,"query":query,"page":page,"url":url,"status":status,"http_status":r.http_status,
            "reason":r.reason,"retryable":r.retryable,"retry_after":r.retry_after,"observed_at":now(),"cards":cards}

GAME_CATEGORIES={"gameapplication","بازی","اکشن","ماجرایی","تفننی","معمایی","کلمات و دانستنی ها","کلمات","شبیه سازی","استراتژی","مسابقه ای","ورزشی","نقش آفرینی","آرکید","ترسناک","موزیکال"}
UTILITY_CATEGORIES={"financeapplication","businessapplication","productivityapplication","utilitiesapplication",
                    "امور مالی","کسب و کار","ابزارها","ابزارهای کاربردی","بهره وری","آموزشی","شخصی سازی","ارتباطات"}
def category_kind(category):
    if not isinstance(category,str):return None
    n=normalize(category)
    if n in GAME_CATEGORIES:return "game"
    if n in UTILITY_CATEGORIES:return "utility"
    return None

def near_phrase(term,text,max_gap=2):
    # Ordered token match with limited intervening tokens; no arbitrary fuzzy matching.
    needles=term.split(); tokens=text.split()
    if len(needles)<2:return " "+term+" " in " "+text+" "
    for i,token in enumerate(tokens):
        if token!=needles[0]:continue
        pos=i
        for word in needles[1:]:
            found=next((j for j in range(pos+1,min(len(tokens),pos+max_gap+2)) if tokens[j]==word),None)
            if found is None:break
            pos=found
        else:return True
    return False

def matched_phrases(terms,text,flexible=False):
    # Match token boundaries, then prevent substring double-counting.
    found=[t for t in dict.fromkeys(terms) if (near_phrase(t,text) if flexible else " "+t+" " in " "+text+" ")]
    return [t for t in found if not any(t!=other and " "+t+" " in " "+other+" " for other in found)]

def rank_candidates(hits,brief,listings=()):
    """Raw cards are leads only. Use the schema-5 evidence-bound frontier."""
    from .execution import archive_only
    archive_only()


def growth(history,min_days=7):
    """Like-for-like public counters only; a change in review count is not sales or users."""
    if type(min_days) is not int or min_days<1:raise ValueError("min_days positive integer")
    groups={}
    for l in history:
        for metric in ("rating_count","review_count"):
            v=l.get(metric)
            if type(v) is not int or v<0:continue
            key=(l["store"],l["market"],l["package"],metric)
            try:d=datetime.fromisoformat(l["observed_at"].replace("Z","+00:00"))
            except (ValueError,TypeError,KeyError):continue
            if d.tzinfo is None:continue
            groups.setdefault(key,[]).append((d,v,l))
    out=[]
    for k,values in sorted(groups.items()):
        values=sorted(values,key=lambda x:(x[0],x[1]))
        start,end=values[0],values[-1];days=(end[0]-start[0]).total_seconds()/86400
        # Same-day counters and decreases/reset may be source corrections.
        status="insufficient_history" if days<min_days else "counter_decrease_review" if end[1]<start[1] else "measured_increase" if end[1]>start[1] else "no_observed_change"
        urls={v[2].get("url") for v in values}
        publishers={v[2].get("publisher_domain") for v in values if v[2].get("publisher_domain")}
        versions={v[2].get("version") for v in values if v[2].get("version")}
        same_date=defaultdict(set)
        for dt,count,meta in values:same_date[dt].add((count,meta.get("version"),meta.get("publisher_domain"),meta.get("url")))
        conflicts=[]
        if urls!={app_url(k[0],k[2])}:conflicts.append("noncanonical_or_changed_listing_url")
        if len(publishers)>1:conflicts.append("publisher_changed")
        if any(len(v)>1 for v in same_date.values()):conflicts.append("conflicting_same_timestamp_counters")
        if conflicts and len(values)>1:status="identity_conflict_review"
        change=end[1]-start[1]
        out.append(dict(store=k[0],market=k[1],package=k[2],metric=k[3],status=status,
                        first_at=start[0].isoformat(),last_at=end[0].isoformat(),first=start[1],last=end[1],days=round(days,3),
                        delta=change if status in {"measured_increase","no_observed_change"} else None,
                        per_day=round(change/days,3) if status in {"measured_increase","no_observed_change"} else None,
                        percent=round(change/start[1]*100,3) if start[1]>0 and status in {"measured_increase","no_observed_change"} else None,
                        percent_per_day=round(change/start[1]*100/days,4) if start[1]>0 and status in {"measured_increase","no_observed_change"} else None,
                        small_baseline=start[1]<20,identity_status="unverified",product_growth_status="unknown",
                        version_status="changed" if len(versions)>1 else "reported_same_or_unknown",identity_conflicts=conflicts,
                        metric_scope="exact_listing_counter_only_not_product_growth"))
    return out

def detail_selection(ranked, budget, blocked=()):
    """Blend specific relevance, recurrence, search rank and a reserved exploration slot."""
    if budget<=0:return []
    reviewed=lambda c:c.get("semantic_review",{}).get("label")
    eligible=[c for c in ranked if reviewed(c) not in {"irrelevant","alternative"} and (reviewed(c) in {"direct","adjacent"} or c["classification"] not in {"weak_or_irrelevant","kind_mismatch_review","generic_only_review","discovery_only_review","audience_mismatch_review","audience_unclear_review"})]
    exploratory=sorted([c for c in ranked if reviewed(c) not in {"irrelevant","alternative","direct","adjacent"} and c["classification"] in {"discovery_only_review","generic_only_review","audience_unclear_review"}],
                       key=lambda c:(-c["query_count"],min(o["rank"] for o in c["observations"]),c["package"]))
    reserve=min(max(1,budget//5),len(exploratory)) if budget>=3 or (not eligible and budget>0) else 0
    main_budget=budget-reserve
    selected=[]; packages=set()
    def choose(c):
        if c["package"] in packages:return
        stores=[s for s in c["stores"] if s not in blocked]
        if not stores:return
        stores.sort(key=lambda s:(min(o["rank"] for o in c["observations"] if o["store"]==s),s))
        selected.append((stores[0],c["package"]));packages.add(c["package"])
    for c in ranked:
        if reviewed(c)=="direct":choose(c)
        if len(selected)>=budget:return selected[:budget]
    for c in ranked:
        if reviewed(c) in {"irrelevant","alternative"} or c["classification"] in {"kind_mismatch_review","weak_or_irrelevant"}:continue
        if any(o.get("type")=="host_web_seed" for o in c["observations"]):choose(c)
        if len(selected)>=budget:return selected[:budget]
    paths=[eligible,sorted(eligible,key=lambda c:(-c["query_count"],-c["relevance_score"],c["package"])),
           sorted(eligible,key=lambda c:(min(o["rank"] for o in c["observations"]),-c["query_count"],-c["relevance_score"],c["package"]))]
    for i in range(len(eligible)):
        for path in paths:
            if len(selected)>=main_budget:break
            choose(path[i])
        if len(selected)>=main_budget:break
    explored=0
    for c in exploratory:
        if len(selected)>=budget or explored>=reserve:break
        before=len(selected);choose(c);explored+=len(selected)-before
    for c in eligible:
        if len(selected)>=budget:break
        choose(c)
        for store in c["stores"]:
            if len(selected)>=budget:break
            if (store,c["package"]) not in selected and store not in blocked:
                selected.append((store,c["package"]))
    return selected[:budget]

def run_scan(brief,workspace,*,confirmed=False,retry_unavailable=False,transport=request_once,sleep=time.sleep):
    """Legacy runner cannot replay cached, unbound marketplace records."""
    from .execution import archive_only
    archive_only()


def strength_rank(candidates):
    """Rank public rating-volume separately within each store and counter kind."""
    out=[]
    for store in HOSTS:
        rows=[]
        for c in candidates:
            if c["classification"] in {"weak_or_irrelevant","kind_mismatch_review","generic_only_review","discovery_only_review","audience_mismatch_review","audience_unclear_review"}:continue
            for l in c.get("listings",[]):
                if l["store"]==store and type(l.get("rating_count")) is int:
                    rows.append(dict(package=c["package"],name=l["name"],rating_count=l["rating_count"],
                                     rating=l.get("rating"),install_label=l.get("install_label"),download_label=l.get("download_label"),
                                     relevance_class=c["classification"],observed_at=l["observed_at"],url=l["url"]))
        rows.sort(key=lambda r:(-r["rating_count"],r["package"]))
        out.append({"store":store,"metric":"rating_count","measured_candidates":len(rows),
                    "ranking":rows,"note":"Only enriched candidates; not total users, sales, or market share."})
    return out

def history_report(reports,min_days=7):
    snapshots=[]
    seen={}
    for r in reports:
        if r.get("market")!="IR":raise ValueError("history market mismatch")
        for l in r.get("snapshots",[]):
            if l.get("market")!="IR" or l.get("store") not in HOSTS or not PACKAGE.fullmatch(l.get("package","")):
                raise ValueError("invalid snapshot")
            key=(l["store"],l["package"],l["observed_at"])
            if key not in seen:
                snapshots.append(l);seen[key]=l
            elif any(l.get(f)!=seen[key].get(f) for f in ("rating_count","review_count","publisher_domain","url","version")):
                snapshots.append(l)
    trends=growth(snapshots,min_days=min_days)
    measured=[x for x in trends if x["status"]=="measured_increase"]
    rank=[]
    for store in HOSTS:
        for metric in ("rating_count","review_count"):
            nodes=[x for x in measured if x["store"]==store and x["metric"]==metric]
            rank.append({"store":store,"metric":metric,"absolute_growth_per_day":sorted(nodes,key=lambda x:(-x["per_day"],x["package"])),
                         "relative_growth_percent_per_day":sorted([x for x in nodes if x["percent_per_day"] is not None],key=lambda x:(-x["percent_per_day"],x["package"]))})
    report={"market":"IR","snapshot_count":len(snapshots),"minimum_days":min_days,"trends":trends,
            "emerging_candidates":[],"listing_counter_candidates":rank,"credibility_status":"review_required","note":"Exact listing counter differences only; canonical product identity, growth, sales and active users remain unverified. Sparse samples, resets and corrections need review."}

    from .report_quality import attach
    return attach(report,mode="refresh")

def activity_indicators(listings):
    """Update/launch age are product activity signals, not measured growth."""
    out=[]
    for l in listings:
        def age(value):
            if not isinstance(value,str):return None
            try:
                obs=datetime.fromisoformat(l["observed_at"].replace("Z","+00:00")).date()
                date=datetime.fromisoformat(value.replace("Z","+00:00")).date()
                diff=(obs-date).days
                return diff if diff>=0 else None
            except (ValueError,TypeError,KeyError):return None
        updated=age(l.get("updated_at")); published=age(l.get("published_at"))
        out.append(dict(store=l["store"],package=l["package"],version=l.get("version"),
                        days_since_update=updated,days_since_published=published,
                        recent_update=updated<=30 if updated is not None else None,
                        possible_new_listing=published<=90 if published is not None else None,
                        note="Recent update or listing date is activity only, not verified growth."))
    return out

def review_plan(scan,run_id,packages,pages=2):
    if scan.get("market")!="IR" or not isinstance(packages,list) or not packages or len(packages)>10 or len(packages)!=len(set(packages)):
        raise ValueError("review shortlist requires 1..10 explicitly selected unique packages")
    from .models import Plan, Job
    candidates={c["package"]:c for c in scan["candidates"]}
    jobs=[]
    for idx,package in enumerate(packages):
        if package not in candidates:
            raise ValueError("unknown candidate")
        c=candidates[package]
        reviewed=c.get("semantic_review",{}).get("label")
        if reviewed=="irrelevant" or (reviewed not in {"direct","adjacent","alternative"} and c["classification"] in {"weak_or_irrelevant","kind_mismatch_review","generic_only_review","discovery_only_review","audience_mismatch_review","audience_unclear_review"}):
            raise ValueError("weak or irrelevant candidate; independent semantic review required")
        for s in c["stores"]:
            source="bazaar-reviews" if s=="bazaar" else "myket"
            jobs.append(Job(f"c{idx}-{s}",source,package,pages if s=="bazaar" else 1))
    return Plan(run_id,"IR","Competitor review shortlist: "+scan["idea"],tuple(jobs)).as_dict()

def semantic_review(scan,review):
    """Use market-intelligence with an attested source receipt instead."""
    from .execution import archive_only
    archive_only()
