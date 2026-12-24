"""Public search and explainable competitor discovery. No account or hidden endpoints."""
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
    doc=Document();doc.feed(html)
    for blob in doc.jsons():
        for item in blob if isinstance(blob,list) else [blob]:
            if not isinstance(item,dict) or item.get("@type") not in {"SoftwareApplication","MobileApplication","GameApplication"} or package_from_link(store,item.get("url",""))!=package:
                continue
            ag=item.get("aggregateRating") or {}
            def numeric(v):
                if type(v) in (int,float) and math.isfinite(v) and v>=0:return v
                if isinstance(v,str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?",v):return float(v) if "." in v else int(v)
                return None
            def integer(v):
                n=numeric(v)
                return int(n) if n is not None and n==int(n) else None
            cards=AppCards(store);cards.feed(html)
            installs=next((v for k,v in cards.stats if normalize(k) in {"نصب","نصب فعال","تعداد نصب"}),None)
            myket_table=MyketDetailTable()
            if store=="myket":myket_table.feed(html)
            downloads=myket_table.pairs.get("تعداد دانلود") if store=="myket" else None
            author=item.get("publisher") or item.get("author") or {}
            publisher_url=author.get("url") if isinstance(author,dict) else None
            from .credibility import public_url
            publisher_domain=urlsplit(publisher_url).hostname if public_url(publisher_url) else None
            return {"store":store,"market":"IR","package":package,"url":app_url(store,package),"publisher_domain":publisher_domain,
                    "observed_at":observed_at,"name":item.get("name") or "",
                    "description":(plain(item.get("description")) or "")[:3000],
                    "category":item.get("applicationCategory") or item.get("@type"),"version":item.get("softwareVersion"),
                    "published_at":item.get("datePublished"),"updated_at":item.get("dateModified"),
                    "rating":numeric(ag.get("ratingValue")),"rating_count":integer(ag.get("ratingCount")),
                    "review_count":integer(ag.get("reviewCount")),"install_label":installs,"download_label":downloads,
                    "price":numeric((item.get("offers") or {}).get("price")) if isinstance(item.get("offers"),dict) else None,
                    "currency":(item.get("offers") or {}).get("priceCurrency") if isinstance(item.get("offers"),dict) else None}
    return None

def now():
    return datetime.now(timezone.utc).isoformat()

def atomic(path,data):
    path=Path(path);tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    tmp.replace(path)

def search(store,query,page=0,*,transport=request_once,confirmed=False):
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
    terms=[normalize(x) for x in brief.get("relevance_terms",[]) if isinstance(x,str) and normalize(x)]
    excludes=[normalize(x) for x in brief.get("exclusion_terms",[]) if isinstance(x,str) and normalize(x)]
    anchors=[normalize(x) for x in brief.get("specific_terms",[]) if isinstance(x,str) and normalize(x)]
    audience_terms=[normalize(x) for x in brief.get("audience_terms",[]) if isinstance(x,str) and normalize(x)]
    audience_exclusions=[normalize(x) for x in brief.get("audience_exclusions",[]) if isinstance(x,str) and normalize(x)]
    if not terms:terms=[normalize(x["query"]) for x in queries_for(brief)]
    grouped={}
    meta={}
    for l in listings:
        if l.get("market")=="IR" and l.get("store") in HOSTS and PACKAGE.fullmatch(l.get("package","")):
            meta[(l["package"],l["store"])]=l
    for hit in hits:
        if hit["store"] not in HOSTS:continue
        for position,card in enumerate(hit.get("cards",[]),1):
            package=card.get("package","")
            if not PACKAGE.fullmatch(package):continue
            g=grouped.setdefault(package,{"package":package,"names":set(),"observations":[],"stores":set(),"titles":[],"categories":set()})
            hint=card.get("category_hint")
            if not hint:
                # Legacy receipt: only exact known category suffix after the title, not a guess.
                title_normal=normalize(card.get("title",""))
                snippet_normal=normalize(card.get("snippet",""))
                if title_normal and snippet_normal.startswith(title_normal+" "):
                    tail=snippet_normal[len(title_normal):].strip()
                    if category_kind(tail):hint=tail
            if hint:g["categories"].add(hint)
            g["names"].add(card.get("title",""));g["stores"].add(hit["store"]);g["titles"].append(card.get("title",""))
            g["observations"].append({"store":hit["store"],"query":hit.get("query"),"page":hit.get("page"),"rank":position,"url":hit["url"],"type":hit.get("type","search"),"observed_at":hit.get("observed_at"),"evidence_source":hit.get("evidence_source")})
    expected=brief.get("expected_kind")
    if expected not in (None,"game","utility"):raise ValueError("expected_kind must be game, utility or omitted")
    output=[]
    for pkg,g in grouped.items():
        ls=[v for (p,s),v in meta.items() if p==pkg]
        title=normalize(" ".join(g["titles"]+[l["name"] for l in ls if isinstance(l.get("name"),str)]))
        desc=normalize(" ".join(l.get("description","") for l in ls))
        matching=matched_phrases(terms,title+" "+desc,flexible=True)
        title_matches=[t for t in matching if t in matched_phrases(terms,title,flexible=True)]
        specific_matches=matched_phrases(anchors,title+" "+desc,flexible=True)
        audience_matches=matched_phrases(audience_terms,title+" "+desc,flexible=True)
        audience_conflicts=matched_phrases(audience_exclusions,title+" "+desc,flexible=True)
        excluded=matched_phrases(excludes,title+" "+desc)
        repeated=len({normalize(str(o["query"])) for o in g["observations"] if o["type"]=="search"})
        relevance=max(0,min(100, 25*len(title_matches)+12*(len(matching)-len(title_matches))+min(15,5*repeated)-25*len(excluded)))
        sector="direct_candidate" if relevance>=45 and not excluded else "adjacent_candidate" if relevance>=15 else "weak_or_irrelevant"
        verified_kinds={category_kind(l.get("category")) for l in ls}-{None}
        hinted_kinds={category_kind(x) for x in g["categories"]}-{None}
        kind=next(iter(verified_kinds)) if len(verified_kinds)==1 else next(iter(hinted_kinds)) if not verified_kinds and len(hinted_kinds)==1 else None
        kind_status="confirmed_metadata" if len(verified_kinds)==1 else "hint" if kind else "unknown_or_conflict"
        if expected and kind and kind!=expected:
            # Metadata is a useful safeguard, but a manual reviewer may still classify a legitimate hybrid.
            sector="kind_mismatch_review";relevance=min(relevance,10)
        if anchors and not specific_matches and sector not in {"kind_mismatch_review","weak_or_irrelevant"}:
            sector="generic_only_review"
            relevance=min(relevance,20)
        if sector=="weak_or_irrelevant" and not excluded and (repeated>=2 or min(o["rank"] for o in g["observations"])<=3):
            sector="discovery_only_review" # reserve exploration budget, never call this direct
        if (audience_terms or audience_exclusions) and sector not in {"kind_mismatch_review","weak_or_irrelevant"}:
            if audience_conflicts and not audience_matches:
                sector="audience_mismatch_review";relevance=min(relevance,10)
            elif audience_conflicts or (audience_terms and not audience_matches):
                sector="audience_unclear_review";relevance=min(relevance,25)
        if not ls and sector=="direct_candidate":sector="direct_candidate_unverified"
        power=[]
        for l in ls:
            if l.get("rating_count") is not None:
                power.append({"store":l["store"],"rating_count":l["rating_count"],"rating":l.get("rating"),"basis":"public rating count; not sales"})
        output.append({"package":pkg,"names":sorted(g["names"]-{""}),"stores":sorted(g["stores"]),
                       "relevance_score":relevance,"classification":sector,"observed_kind":kind,"kind_evidence":kind_status,"category_hints":sorted(g["categories"]),"specific_matches":specific_matches,"audience_matches":audience_matches,"audience_conflicts":audience_conflicts,"matched_terms":matching,"exclusion_matches":excluded,
                       "query_count":repeated,"observations":g["observations"],"listings":ls,"strength_indicators":power,
                       "growth_status":"unknown_without_comparable_history","identity_status":"unverified","canonical_id":None,
                       "candidate_group_kind":"package_search_worklist_not_canonical_product",
                       "listing_candidates":[{"storefront":s,"market":"IR","platform":"android","package":pkg,"url":app_url(s,pkg),
                                              "publisher":meta.get((pkg,s),{}).get("publisher_domain"),"version":meta.get((pkg,s),{}).get("version"),
                                              "observed_at":meta.get((pkg,s),{}).get("observed_at"),"identity_status":"unverified"} for s in sorted(g["stores"])]})
    return sorted(output,key=lambda x:(-x["relevance_score"],-x["query_count"],x["package"]))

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
    if not confirmed:raise ValueError("public access confirmation required")
    if type(brief.get("track_growth",True)) is not bool:raise ValueError("track_growth must be boolean")
    w=Path(workspace);w.mkdir(parents=True,exist_ok=True)
    qs=queries_for(brief,brief.get("max_queries",20))
    stores=brief.get("stores",list(HOSTS))
    if not isinstance(stores,list) or not stores or len(stores)!=len(set(stores)) or any(s not in HOSTS for s in stores):raise ValueError("invalid stores")
    limit=brief.get("detail_budget",10); pages=brief.get("myket_pages",1);related=brief.get("related_budget",3)
    if type(limit) is not int or not 0<=limit<=30 or type(pages) is not int or not 1<=pages<=4 or type(related) is not int or not 0<=related<=10:raise ValueError("invalid budgets")
    stable=w/"scan-plan.json"
    if stable.exists() and fingerprint(json.loads(stable.read_text()))!=fingerprint(brief):raise ValueError("scan plan changed; use new workspace")
    if not stable.exists():atomic(stable,brief)
    cache=w/"receipts";cache.mkdir(exist_ok=True)
    hits=[];coverage=[];listings=[];blocked=set();seen_by_store={s:set() for s in stores};stop_reasons={}
    def fetch_cached(key,fn):
        p=cache/(key+".json")
        prior=json.loads(p.read_text()) if p.exists() else None
        if prior is not None:
            from .workflow import retry_ready
            wrapper={"result":prior,"attempts":prior.get("attempts",1),"attempted_at":prior.get("observed_at")}
            if not (retry_unavailable and retry_ready(wrapper)):
                return prior
        result=fn();result["attempts"]=prior.get("attempts",1)+1 if prior else 1
        atomic(p,result);sleep(2);return result
    for store in stores:
        quiet_rounds=0
        stop_reasons[store]="query_budget_reached"
        for index,q in enumerate(qs):
            if store in blocked:break
            query_start=len(seen_by_store[store]); returned=0; complete_samples=True
            for page in range(pages if store=="myket" else 1):
                hit=fetch_cached(f"{store}-q{index}-p{page}",lambda:search(store,q["query"],page,transport=transport,confirmed=True))
                hits.append(hit);before=len(seen_by_store[store])
                returned+=len(hit["cards"]);complete_samples &= hit["status"]=="sample"
                seen_by_store[store].update(c["package"] for c in hit["cards"])
                coverage.append({k:hit[k] for k in ("store","query","page","status","http_status","url","observed_at")}|{"attempts":hit.get("attempts",1),"new_packages":len(seen_by_store[store])-before,"returned":len(hit["cards"]),"family":q["family"]})
                if hit["status"]=="blocked":blocked.add(store);stop_reasons[store]="blocked";break
                if not hit["cards"] or (page>0 and before==len(seen_by_store[store])):break
            new=len(seen_by_store[store])-query_start
            quiet_rounds=quiet_rounds+1 if complete_samples and returned and new<=1 and new/returned<=.1 else 0
            if index>=4 and quiet_rounds>=3:
                stop_reasons[store]="marginal_yield_low_sample_not_exhaustive";break
    search_count=len({card["package"] for hit in hits for card in hit["cards"]})
    seeds=brief.get("web_seeds",[])
    if not isinstance(seeds,list) or len(seeds)>20:raise ValueError("web seed limit 20")
    for seed in seeds:
        if not isinstance(seed,dict):raise ValueError("invalid web seed")
        store=seed.get("store")
        if store not in stores:raise ValueError("seed storefront not selected")
        package=package_from_link(store,seed.get("app_url",""))
        u=urlsplit(seed.get("source_url",""))
        if not package or u.scheme!="https" or not u.hostname or u.username or u.password or u.port not in (None,443) or not isinstance(seed.get("title"),str) or not seed["title"].strip():
            raise ValueError("web seed requires same-store app URL and public provenance")
        try:
            datetime.fromisoformat(seed["observed_at"].replace("Z","+00:00"))
        except (ValueError,TypeError,KeyError):raise ValueError("valid seed observation date required")
        hits.append({"store":store,"query":seed["title"],"page":0,"url":seed["app_url"],"type":"host_web_seed","observed_at":seed["observed_at"],
                     "evidence_source":seed["source_url"],"cards":[{"package":package,"title":seed["title"],"url":app_url(store,package)}]})
    pre_related_count=len({card["package"] for hit in hits for card in hit["cards"]})
    ranked=rank_candidates(hits,brief)
    # Detail budget is number of store/package requests, not per candidate.
    selection_file=w/"detail-plan.json"
    if selection_file.exists():
        requests=[tuple(x) for x in json.loads(selection_file.read_text())]
    else:
        requests=detail_selection(ranked,limit,blocked)
        atomic(selection_file,requests)
    detail_coverage=[]
    for s,pkg in requests[:limit]:
        if s in blocked:
            detail_coverage.append({"store":s,"package":pkg,"status":"skipped_blocked","http_status":None});continue
        def detail():
            url=app_url(s,pkg);r=transport(url,"html");at=now()
            listing=parse_listing(s,pkg,r.body or "",at) if r.status=="ok" else None
            # Public detail page cards are suggestions, not automatically direct competitors.
            cards=parse_cards(s,r.body or "",limit=20) if listing else []
            return {"store":s,"package":pkg,"url":url,"status":"sample" if listing else "unverified_empty" if r.status=="ok" else r.status,
                    "http_status":r.http_status,"retryable":r.retryable,"retry_after":r.retry_after,"observed_at":at,"listing":listing,"cards":cards}
        d=fetch_cached("detail-"+fingerprint([s,pkg])[:20],detail)
        if d["status"]=="blocked":blocked.add(s)
        detail_coverage.append({k:d.get(k) for k in ("store","package","url","status","http_status","observed_at")}|{"attempts":d.get("attempts",1)})
        if d["listing"]:listings.append(d["listing"])
        if related>0 and d["cards"]:
            related-=1
            hits.append({"store":s,"query":pkg,"page":0,"url":d["url"],"type":"related_listing",
                         "cards":[c for c in d["cards"] if c["package"]!=pkg]})
    ranked=rank_candidates(hits,brief,listings)
    result={"schema_version":1,"market":"IR","idea":brief["idea"],"queries":qs,"coverage":coverage,"blocked_stores":sorted(blocked),"stop_reasons":stop_reasons,
            "candidate_count":len(ranked),"search_candidate_count":search_count,"web_seeds_added":pre_related_count-search_count,"related_candidates_added":len(ranked)-pre_related_count,"detail_count":len(listings),"detail_coverage":detail_coverage,"candidates":ranked,"snapshots":listings,
            "limitations":["Bounded samples; rankings are relevance heuristics, not market share.",
                           "Public listing counts are not sales; related cards are suggestions.",
                           "Growth needs compatible snapshots at least seven days apart."]}
    result["strength_rankings"]=strength_rank(ranked)
    result["history"]=history_report([result])
    result["recent_activity"]=activity_indicators(listings)
    # A numerical baseline can justify a *proposal*, not an actual host job.
    # A host must check whether monitoring affects the decision and ask once.
    cohort={"schema_version":1,"market":"IR","snapshots":listings}
    result["monitor_recommendation"]={"status":"not_needed_or_no_comparable_baseline",
                                      "reason":"No numeric counters or monitoring disabled; never schedule from missing data."}
    if listings and brief.get("track_growth",True) and any(type(l.get(k)) is int for l in listings for k in ("rating_count","review_count")):
        from .monitor import make_plan
        plan=make_plan(cohort,title="پایش رشد رقبا: "+brief["idea"])
        atomic(w/"snapshot-baseline.json",cohort)
        atomic(w/"monitor-proposal.json",plan)
        result["monitor_recommendation"]={"status":"proposed","plan_id":plan["plan_id"],"due_at":plan["due_at"],
                                          "local_due_at":plan["local_due_at"],"target_count":plan["target_count"],
                                          "baseline_file":"snapshot-baseline.json","proposal_file":"monitor-proposal.json",
                                          "next":"Check decision relevance and existing native task, obtain user approval, register/read back once; no registration yet."}
    atomic(w/"scan-report.json",result)
    return result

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
    """Overlay independently reviewed labels; do not silently make heuristic labels factual."""
    if scan.get("market")!=review.get("market") or review.get("schema_version")!=1:
        raise ValueError("review market/schema mismatch")
    candidates={c["package"]:c for c in scan["candidates"]}
    confirmed={}
    for row in review.get("labels",[]):
        package=row.get("package")
        if package not in candidates or package in confirmed:
            raise ValueError("unknown or duplicate candidate")
        if row.get("label") not in {"direct","adjacent","alternative","irrelevant","unknown"}:
            raise ValueError("unknown label")
        if not isinstance(row.get("reason"),str) or not row["reason"].strip():
            raise ValueError("review rationale required")
        if not isinstance(row.get("url"),str) or not any(package_from_link(s,row["url"])==package for s in HOSTS):
            raise ValueError("review URL must match exact package and storefront")
        confirmed[package]=row
    result={**scan,"candidates":[{**c,"semantic_review":confirmed.get(c["package"],{"label":"unreviewed"})} for c in scan["candidates"]]}
    for c in result["candidates"]:
        c["identity_status"]="unverified";c["canonical_id"]=None
        if c["package"] in confirmed:
            c["semantic_review"]["effective_scope"]="exact_review_url_only"
            c["semantic_review"]["identity_status"]="unverified"
            for listing in c.get("listing_candidates",[]):
                listing["semantic_review"]=confirmed[c["package"]] if listing["url"]==confirmed[c["package"]]["url"] else {"label":"unreviewed"}
    result["reviewed_count"]=len(confirmed)
    result["note_semantic"]="Host reviewer judgments with evidence link; not human gold or market census."
    return result
