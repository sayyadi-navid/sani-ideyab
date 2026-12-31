"""Scoped open discovery, balanced sampling, and evidence-backed hypotheses.

No embedded language model: the host supplies semantic coding and proposals.
The engine builds bounded discovery plans and checks evidence and scope.
"""
from . import secure_io as sio
from collections import Counter, defaultdict, deque
from pathlib import Path
import json
from evidence import audit, read_rows
from .analysis import scorecard, unique_rows
from .competitors import normalize, run_scan, PACKAGE
from .models import IDENTIFIER, Plan, Job, fingerprint
from .runner import execute
from .store import Ledger
from .workflow import emit, atomic_text, sha, utcnow

# Search families, not predetermined product recommendations.
CATALOG = [
 ("personal-finance","personal", "مالی شخصی", ["مدیریت مالی شخصی","بودجه بندی"], ["مالی","حسابداری","هزینه","بودجه"], "utility"),
 ("micro-business","business","عملیات کسب و کار خرد",["مدیریت فروشگاه","فاکتورساز"],["فروشگاه","فاکتور","موجودی","حسابداری"],"utility"),
 ("productivity","work","بهره‌وری و سازمان‌دهی",["مدیریت کارها","برنامه ریزی روزانه"],["کارها","برنامه ریزی","یادآوری","وظایف"],"utility"),
 ("home-admin","household","امور خانه و خانواده",["مدیریت ساختمان","مدیریت خانه"],["ساختمان","خانه","خانواده","شارژ"],"utility"),
 ("document-tools","work","اسناد و ابزارهای کاربردی",["اسکن اسناد","مدیریت فایل PDF"],["اسکن","سند","pdf","فایل"],"utility"),
 ("learning","education","یادگیری و تمرین",["برنامه آموزش زبان","فلش کارت"],["آموزش","زبان","فلش کارت","تمرین"],"utility"),
 ("creative","creative","تولید محتوا",["ویرایش متن","تولید محتوا"],["نوشتن","متن","محتوا","ویرایش"],"utility"),
 ("word-games","games","سرگرمی کلمات",["بازی کلمات فارسی","بازی جدول کلمات"],["کلمات","جدول","واژه"],"game"),
 ("casual-games","games","بازی شبیه‌سازی",["بازی شبیه سازی فروشگاه","بازی مدیریت کافه"],["فروشگاه","کافه","آشپزی"],"game"),
]
MODELS={"subscription","one_time","freemium","ads","iap","service","b2b","unknown"}
CHECKS={"platform","audience","business_model","team","budget","legal_access"}
STATUSES={"pass","fail","unknown"}

def text(v,name,bound=2000):
    if not isinstance(v,str) or not v.strip() or len(v)>bound:
        raise ValueError(f"{name}: required bounded text")
    return v

def bounded(v,name,lo,hi):
    if type(v) is not int or not lo<=v<=hi:
        raise ValueError(f"{name} must be {lo}..{hi}")
    return v

def string_list(v,name,limit=20):
    if not isinstance(v,list) or len(v)>limit or any(not isinstance(x,str) or not x.strip() or len(x)>200 for x in v):
        raise ValueError(f"{name}: bounded string list required")
    if len(set(v))!=len(v):raise ValueError(f"{name}: duplicates")
    return v

def scope_contract(scope):
    if not isinstance(scope,dict) or scope.get("schema_version")!=1:
        raise ValueError("scope schema_version=1 required")
    for f in ("market","platform","audience","team","objective"):
        text(scope.get(f),f)
    import re
    if not re.fullmatch(r"(?:[A-Z]{2}|GLOBAL)",scope["market"]) or scope["platform"] not in {"android","ios","web","saas","desktop","mixed"}:
        raise ValueError("explicit supported market/platform required")
    if scope.get("dataset") not in {"real","synthetic"}:
        raise ValueError("dataset required")
    if type(scope.get("include_games",False)) is not bool:raise ValueError("include_games boolean")
    models=string_list(scope.get("business_models",[]),"business_models")
    if not models or set(models)-MODELS:
        raise ValueError("explicit supported business models required")
    string_list(scope.get("exclusions",[]),"exclusions")
    if scope.get("budget") is not None:text(scope["budget"],"budget")
    bounded(scope.get("max_areas",4),"max_areas",2,8)
    bounded(scope.get("queries_per_area",2),"queries_per_area",1,3)
    bounded(scope.get("detail_budget_per_area",3),"detail_budget_per_area",1,5)
    bounded(scope.get("review_packages_per_area",2),"review_packages_per_area",1,3)
    return scope

def prepare_open(scope):
    scope=scope_contract(scope)
    include=scope.get("include_games",False)
    custom=scope.get("area_definitions")
    catalogue=list(CATALOG);area_audience={}
    if custom is not None:
        if not isinstance(custom,list) or not 2<=len(custom)<=12:raise ValueError("custom area definitions 2..12")
        catalogue=[];ids=set()
        for d in custom:
            if not isinstance(d,dict):raise ValueError("area definition object")
            aid=text(d.get("area_id"),"area_id",64)
            if not IDENTIFIER.fullmatch(aid) or aid in ids:raise ValueError("duplicate or unsafe area ID")
            ids.add(aid);family=text(d.get("family"),"family",64);label=text(d.get("label"),"label",120)
            queries=string_list(d.get("queries",[]),"queries",3)
            terms=string_list(d.get("specific_terms",[]),"specific_terms",20)
            kind=d.get("kind")
            if not queries or not terms or kind not in {"utility","game"}:raise ValueError("query, terms and kind required")
            audience_terms=string_list(d.get('audience_terms',[]),'audience_terms',10)
            audience_exclusions=string_list(d.get('audience_exclusions',[]),'audience_exclusions',10)
            # Qualifying the query is a host decision: audience labels are not guessed by the engine.
            area_audience[aid]={'audience_terms':audience_terms,'audience_exclusions':audience_exclusions}
            catalogue.append((aid,family,label,queries,terms,kind))
    available=[x for x in catalogue if include or x[-1]!="game"]
    chosen=scope.get("areas")
    if chosen is not None:
        string_list(chosen,"areas",8)
        if not 2<=len(chosen)<=scope.get("max_areas",4):raise ValueError("area count outside scope")
        by={x[0]:x for x in available}
        if set(chosen)-by.keys():raise ValueError("unknown or excluded area")
        available=[by[k] for k in chosen]
    else:
        # Diverse family round-robin, not simply take the highest-install sector.
        buckets={}
        for x in available:buckets.setdefault(x[1],deque()).append(x)
        available=[]
        while any(buckets.values()):
            for q in buckets.values():
                if q:available.append(q.popleft())
        limit=scope.get("max_areas",4)
        available=available[:limit]
        if include and not any(x[-1]=="game" for x in available) and any(x[-1]=="game" for x in catalogue):
            available[-1]=next(x for x in catalogue if x[-1]=="game")
    if not 2<=len(available)<=8:raise ValueError("at least two areas required")
    areas=[]
    for aid,family,name,queries,terms,kind in available:
        areas.append(dict(area_id=aid,family=family,label=name,scan_brief=dict(
            idea=queries[0],synonyms=queries[1:],relevance_terms=terms,specific_terms=terms,expected_kind=kind,
            exclusion_terms=scope.get("exclusions",[]),max_queries=scope.get("queries_per_area",2),
            stores=["bazaar","myket"],myket_pages=1,detail_budget=scope.get("detail_budget_per_area",3),related_budget=1,
            **{k:v for k,v in area_audience.get(aid,{}).items() if v})))
    return {"schema_version":1,"scope":scope,"areas":areas,"route":"ir_android_live" if scope["market"]=="IR" and scope["platform"]=="android" else "host_research_import",
            "note":"Diverse search families, not pre-ranked ideas. Host may expand taxonomy and semantic phrases within scope; no demand claim."}

def open_init(scope,workspace):
    w=Path(workspace);sio.mkdir(w)
    plan=prepare_open(scope)
    f=w/"open-plan.json"
    if f.exists():
        prior=json.loads(f.read_text(encoding='utf-8'))
        if "route" not in prior:prior["route"]="ir_android_live" if prior["scope"]["market"]=="IR" and prior["scope"]["platform"]=="android" else "host_research_import"
        if fingerprint(prior)!=fingerprint(plan):raise ValueError("scope differs; use new workspace")
    if not f.exists():emit(f,plan)
    emit(w/"open-analyst-request.json",{"scope":scope,"requirements":[
      "Review candidate relevance; choose bounded, diverse packages per area before reading reviews.",
      "Separate pain, delight, requests, current alternative, contradiction and dates; use multiple stars.",
      "Generate needs clusters with evidence IDs; do not use star rating alone.",
      "Propose distinct solution hypotheses; constraint checks, support/counter, competitor alternatives and falsifier.",
      "Code evidence via selected sample; never claim sales from installs or spend from asking budgets.",
      "Validate with scorecard criteria; unknown remains null, real payment evidence required for paid claim.",
      "No automatic BUILD; promote selected hypothesis into specific-idea feasibility workspace.",
      "Report quality 1.5: classify exact output targets, keep unsupported assertions and proposals distinct; run report-review with exact record hashes. Version 1.6: adaptive-init/step/export before assess, job-level targets and bounded coverage receipts; compile canonical decision dossier after selection."]})
    return plan

def open_discover(workspace,*,confirmed=False,scan_function=run_scan):
    if not confirmed:raise ValueError("public access confirmation required")
    w=Path(workspace);plan=json.loads((w/"open-plan.json").read_text(encoding='utf-8'))
    if plan["scope"]["dataset"]!="real":raise ValueError("no live discovery for synthetic scope")
    if plan.get("route","ir_android_live" if plan["scope"]["market"]=="IR" and plan["scope"]["platform"]=="android" else "host_research_import")!="ir_android_live":raise ValueError("use host research/import for this platform/market; IR store route is not applicable")
    summaries=[];blocked=set()
    for area in plan["areas"]:
        aid=area["area_id"];target=w/"areas"/aid
        brief={**area["scan_brief"]}
        prior=target/"scan-plan.json"
        if prior.exists():brief=json.loads(prior.read_text(encoding='utf-8'))
        else:brief["stores"]=[s for s in brief["stores"] if s not in blocked]
        skipped=sorted(set(area["scan_brief"]["stores"])-set(brief["stores"]))
        if not brief["stores"]:
            summaries.append({"area_id":aid,"status":"blocked_source","candidate_count":None,"coverage":[],"skipped_stores":skipped});continue
        outcome=scan_function(brief,target,confirmed=True)
        blocked.update(outcome.get("blocked_stores",[]))
        dc=outcome.get("detail_coverage",[])
        search_ok=bool(outcome["coverage"]) and all(x["status"]=="sample" for x in outcome["coverage"])
        detail_ok=outcome.get("detail_count",0)>0 and all(x["status"]=="sample" for x in dc)
        status="sample" if search_ok and detail_ok and not skipped else "unverified_detail" if search_ok and not detail_ok else "partial"
        classes=Counter(c.get("classification","unknown") for c in outcome.get("candidates",[]))
        summaries.append({"area_id":aid,"status":status,"candidate_count":outcome["candidate_count"],
                          "detail_count":outcome["detail_count"],"coverage":outcome["coverage"],
                          "detail_coverage":dc,"classification_counts":dict(classes),"skipped_stores":skipped,
                          "scope_drift_warning":bool(outcome.get("candidates")) and classes.get("direct_candidate",0)==0})
    result={"scope":plan["scope"],"areas":summaries,"blocked_stores":sorted(blocked),"observed_at":utcnow(),
            "note":"Discovery results have per-area quotas, bounded sample only."}
    emit(w/"open-discovery-receipt.json",result)
    return result

def open_collect(workspace,shortlist,*,confirmed=False,merge_round=False):
    if not confirmed:raise ValueError("public access confirmation required")
    w=Path(workspace);plan=json.loads((w/"open-plan.json").read_text(encoding='utf-8'));scope=plan["scope"]
    if scope["dataset"]!="real":raise ValueError("no live collect for synthetic")
    if plan.get("route","ir_android_live" if plan["scope"]["market"]=="IR" and plan["scope"]["platform"]=="android" else "host_research_import")!="ir_android_live":raise ValueError("use host research/import for other platform/market")
    entries=shortlist.get("selected")
    if shortlist.get("schema_version")!=1 or not isinstance(entries,list) or not entries or len(entries)>20:
        raise ValueError("selected shortlist required")
    by={a["area_id"]:a for a in plan["areas"]};seen=set(); counts=Counter();jobs=[];mapping={};roles={}
    discovered=w/"open-discovery-receipt.json"
    blocked=set(json.loads(discovered.read_text(encoding='utf-8')).get("blocked_stores",[])) if discovered.exists() else set()
    for e in entries:
        aid=e.get("area_id");pkg=e.get("package");store=e.get("store")
        if aid not in by or store not in {"bazaar","myket"} or store in blocked or not isinstance(pkg,str) or not PACKAGE.fullmatch(pkg) or (pkg,store) in seen:
            raise ValueError("invalid or duplicate selection")
        text(e.get("reason"),"selection rationale")
        counts[aid]+=1
        if counts[aid]>scope.get("review_packages_per_area",2):raise ValueError("area review budget exceeded")
        scan=json.loads((w/"areas"/aid/"scan-report.json").read_text(encoding='utf-8'))
        existing=next((c for c in scan["candidates"] if c["package"]==pkg and store in c["stores"]),None)
        if existing is None:raise ValueError("package unavailable in observed candidate set")
        if not scope.get("include_games",False) and existing.get("observed_kind")=="game":
            raise ValueError("game outside scope")
        if existing.get("classification") in {"kind_mismatch_review","audience_mismatch_review","weak_or_irrelevant"} and not (e.get("semantic_override") is True and e.get("reviewed_public_url")):
            raise ValueError("classified mismatch requires explicit semantic override and exact reviewed URL")
        if e.get("selection_role") not in (None,"direct","adjacent","alternative"):
            raise ValueError("invalid scope role")
        if not any(l["store"]==store for l in existing.get("listings",[])) and not e.get("reviewed_public_url"):
            raise ValueError("observed listing or explicit reviewed public URL required")
        expected=f"https://{'cafebazaar.ir' if store=='bazaar' else 'myket.ir'}/app/{pkg}"
        if e.get("reviewed_public_url") and e["reviewed_public_url"]!=expected:raise ValueError("reviewed public URL does not match package/store")
        seen.add((pkg,store));source="bazaar-reviews" if store=="bazaar" else "myket"
        jobs.append(Job(f"open-{len(jobs)+1}",source,pkg,1));mapping[(source,pkg)]=aid
        # Both core review adapters normalize Bazaar source to bazaar.
        mapping[("bazaar" if store=="bazaar" else "myket",pkg)]=aid
        roles[("bazaar" if store=="bazaar" else "myket",pkg)]=e.get("selection_role") or "unreviewed"
    run_id=shortlist.get("run_id")
    if not isinstance(run_id,str) or not IDENTIFIER.fullmatch(run_id):raise ValueError("run_id required")
    core=Plan(run_id,"IR","Open discovery bounded review collection",tuple(jobs),max_attempts=1)
    receipt_file=w/"open-collection-receipt.json"
    previous=json.loads(receipt_file.read_text(encoding='utf-8')) if receipt_file.exists() else None
    prior_ids=previous.get("round_ids",[previous["plan"]["run_id"]]) if previous else []
    if previous and run_id not in prior_ids and not merge_round:
        raise ValueError("existing review rounds: use explicit merge_round or new workspace")
    if previous and run_id not in prior_ids and len(prior_ids)>=2:
        raise ValueError("maximum two review rounds per workspace")
    if previous and (not (w/"open-evidence.jsonl").exists() or sha(w/"open-evidence.jsonl")!=previous["evidence_sha256"]):
        raise ValueError("stored evidence hash mismatch on replay")
    if previous and run_id in prior_ids:
        with Ledger(w/"open-reviews.sqlite") as db:
            if db.plan(run_id).as_dict()!=core.as_dict():raise ValueError("round plan changed")
            prior_assign=json.loads((w/"open-assignments.json").read_text(encoding='utf-8'))
            if any(prior_assign.get(r["evidence_id"])!=mapping.get((r["source"],r["scope"])) for r in db.rows(run_id)):
                raise ValueError("round area assignment changed")
        return previous
    previous_rows=read_rows(w/"open-evidence.jsonl") if previous else []
    previous_assign=json.loads((w/"open-assignments.json").read_text(encoding='utf-8')) if previous else {}
    if previous and (sha(w/"open-evidence.jsonl")!=previous["evidence_sha256"] or set(previous_assign)!={r["evidence_id"] for r in previous_rows}):
        raise ValueError("stored evidence or assignment mismatch")
    old_scopes={(r["source"],r["scope"]) for r in previous_rows}
    if previous:
        older=previous.get("round_receipts",[{"plan":previous["plan"],"coverage":previous["coverage"]}])
        rate_blocked={j["source"] for rd in older for j in rd["coverage"]["jobs"] if j["status"]=="blocked"}
        if any(j.source in rate_blocked for j in jobs):raise ValueError("previous round source blocked; no repeat")
        attempted={(j["source"],j["key"]) for rd in older for j in rd["plan"]["jobs"]}
        if any((j.source,j.key) in attempted for j in jobs):
            raise ValueError("follow-up must not repeat previously attempted package/store, even empty; use source retry separately")
    if any((("bazaar" if st=="bazaar" else "myket"),pkg) in old_scopes for pkg,st in seen):
        raise ValueError("follow-up must not repeat already collected package/store")
    with Ledger(w/"open-reviews.sqlite") as db:
        coverage=execute(core,db)
        new_rows=db.rows(core.run_id)
    new_rows=[{**r,"discovery_role":roles.get((r["source"],r["scope"]),"unreviewed")} for r in new_rows]
    new_assign={r["evidence_id"]:mapping.get((r["source"],r["scope"])) for r in new_rows}
    if any(v is None for v in new_assign.values()):raise ValueError("unassigned collected row")
    rows=unique_rows(previous_rows+new_rows)
    assignments={**previous_assign,**new_assign}
    if set(assignments)!={r["evidence_id"] for r in rows}:raise ValueError("merged evidence identity mismatch")
    atomic_text(w/"open-evidence.jsonl","".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows))
    emit(w/"open-assignments.json",assignments)
    rounds=(previous.get("round_receipts",[{"plan":previous["plan"],"coverage":previous["coverage"]}]) if previous else [])+[{"plan":core.as_dict(),"coverage":coverage}]
    result={"plan":core.as_dict(),"coverage":coverage,"round_ids":prior_ids+[run_id],"round_receipts":rounds,"unique_records":len(rows),"new_round_records":len(new_rows),"area_counts":dict(Counter(assignments.values())),"evidence_sha256":sha(w/"open-evidence.jsonl")}
    emit(w/"open-collection-receipt.json",result);return result

def balanced_sample(rows,assignments,*,max_per_area=18,max_per_scope=6):
    bounded(max_per_area,"max_per_area",2,100);bounded(max_per_scope,"max_per_scope",1,20)
    if audit(rows)["rejected"]:raise ValueError("invalid evidence")
    rows=unique_rows(rows)
    if set(assignments)!={r["evidence_id"] for r in rows}:raise ValueError("assignments must cover exact unique records")
    groups=defaultdict(lambda:defaultdict(lambda:defaultdict(deque)))
    for r in sorted(rows,key=lambda x:x["evidence_id"]):
        area=assignments[r["evidence_id"]];text(area,"area")
        # Android package is the product independent of storefront. Non-review cohorts stay source-specific.
        scope=("product",r["scope"],r["kind"]) if r["kind"]=="review" else (r["source"],r["scope"],r["kind"])
        strata=(str(r.get("stars") or "unknown"),r["source"])
        groups[area][scope][strata].append(r)
    selected=[];report=[]
    for area,scopes in sorted(groups.items()):
        pools={}
        for scope,stars in sorted(scopes.items()):
            q=deque()
            while any(stars.values()) and len(q)<max_per_scope:
                for star in sorted(stars):
                    if stars[star] and len(q)<max_per_scope:q.append(stars[star].popleft())
            pools[scope]=q
        picked=[]
        while any(pools.values()) and len(picked)<max_per_area:
            for scope in sorted(pools):
                if pools[scope] and len(picked)<max_per_area:picked.append(pools[scope].popleft())
        selected+=picked
        report.append({"area_id":area,"selected":len(picked),"available":sum(1 for r in rows if assignments[r["evidence_id"]]==area),
                       "star_counts":dict(Counter(str(r.get("stars") or "unknown") for r in picked))})
    return selected,{"areas":report,"selected":len(selected),"available":len(rows),"note":"Deterministic stratified selection; cap per product across storefronts; not random or population prevalence."}

def assess_open(scope,rows,assignments,proposal):
    from .evidence_authority import require_bound_inputs
    require_bound_inputs(rows or ())
    scope=scope_contract(scope)
    raw_audit=audit(rows)
    if raw_audit["rejected"]:raise ValueError("invalid evidence")
    rows=unique_rows(rows);idx={r["evidence_id"]:r for r in rows}
    if not rows or len(idx)!=len(rows) or set(assignments)!=set(idx):raise ValueError("exact assigned evidence required")
    if any(r["market"]!=scope["market"] or r["dataset"]!=scope["dataset"] for r in rows):raise ValueError("mixed market/dataset")
    if not isinstance(proposal,dict) or proposal.get("schema_version")!=1:raise ValueError("proposal schema 1 required")
    area_kinds={a["area_id"]:a["scan_brief"]["expected_kind"] for a in prepare_open(scope)["areas"]}
    allowed_areas=set(area_kinds)
    if any(a not in allowed_areas for a in assignments.values()):raise ValueError("evidence outside scope plan")
    def refs(values,name):
        if not isinstance(values,list) or len(values)!=len(set(values)) or any(x not in idx for x in values):
            raise ValueError(f"{name}: unknown or duplicate evidence")
        return set(values)
    clusters={}
    for c in proposal.get("clusters",[]):
        cid=text(c.get("id"),"cluster id",64)
        if cid in clusters:raise ValueError("duplicate cluster")
        area=c.get("area_id")
        if area not in allowed_areas:raise ValueError("cluster area not allowed")
        for f in ("need","audience","current_alternative"):text(c.get(f),f)
        support=refs(c.get("support",[]),"support")
        counter=refs(c.get("counter",[]),"counter")
        delight=refs(c.get("delight",[]),"delight")
        if not support or support&counter or any(assignments[x]!=area for x in support|counter|delight):
            raise ValueError("missing support, inconsistent counter or cross-area evidence")
        if not isinstance(c.get("counter_search"),str) or not c["counter_search"].strip():raise ValueError("counter search required")
        clusters[cid]={**c,"support_scopes":len({(idx[x]["source"],idx[x]["scope"]) for x in support}),
                       "support_product_scopes":len({idx[x]["scope"] for x in support if idx[x]["kind"]=="review"}),"support_records":len(support),"counter_records":len(counter),"delight_records":len(delight)}
    if not clusters:raise ValueError("at least one need cluster required")
    area_audit={}
    audit_entries=proposal.get("area_audit",[])
    if not isinstance(audit_entries,list):raise ValueError("area audit must be list")
    for item in audit_entries:
        aid=item.get("area_id")
        if aid not in allowed_areas or aid in area_audit or item.get("status") not in {"matched","partial","mismatch","unverified"}:
            raise ValueError("invalid scope alignment audit")
        text(item.get("rationale"),"scope audit rationale")
        aid_refs=refs(item.get("evidence_ids",[]),"scope audit evidence")
        if any(assignments[x]!=aid for x in aid_refs):raise ValueError("scope audit evidence outside area")
        if item["status"] in {"matched","mismatch"} and not aid_refs:
            raise ValueError("matched/mismatch area audit requires evidence")
        string_list(item.get("refined_queries",[]),"refined query proposals",3)
        area_audit[aid]=item
    out=[];seen=set();titles=set()
    opportunities=proposal.get("opportunities")
    if not isinstance(opportunities,list) or not opportunities:raise ValueError("opportunities required")
    for op in opportunities:
        pid=text(op.get("id"),"opportunity id",64);title=text(op.get("title"),"title")
        if pid in seen or normalize(title) in titles:raise ValueError("duplicate opportunity")
        seen.add(pid);titles.add(normalize(title))
        for f in ("problem","solution","audience","falsifier","competition","mvp","risk","distribution"):text(op.get(f),f)
        model=op.get("business_model")
        if model not in MODELS:raise ValueError("unknown business model")
        cs=op.get("cluster_ids")
        if not isinstance(cs,list) or not cs or len(cs)!=len(set(cs)) or any(c not in clusters for c in cs):raise ValueError("unverified cluster")
        used=[clusters[c] for c in cs]
        source_ids=set().union(*(set(c["support"])|set(c["counter"])|set(c["delight"]) for c in used))
        support_ids=set().union(*(set(c["support"]) for c in used))
        dimensions=op.get("constraints")
        if not isinstance(dimensions,dict) or set(dimensions)!=CHECKS:raise ValueError("all scope checks required")
        for x in dimensions.values():
            if not isinstance(x,dict) or x.get("status") not in STATUSES:raise ValueError("constraint status")
            text(x.get("reason"),"constraint rationale")
        kind_set={area_kinds[c["area_id"]] for c in used}
        declared_kind=op.get("product_kind",next(iter(kind_set)) if len(kind_set)==1 else "unknown")
        if declared_kind not in {"utility","game","unknown"}:raise ValueError("invalid product kind")
        kind_mismatch=declared_kind!="unknown" and declared_kind not in kind_set
        excluded=any(v["status"]=="fail" for v in dimensions.values()) or (model!="unknown" and model not in scope["business_models"]) or (declared_kind=="game" and not scope.get("include_games",False)) or kind_mismatch
        criteria=op.get("criteria",{})
        if not isinstance(criteria,dict):raise ValueError("criteria object required")
        for dim,val in criteria.items():
            rids=refs(val.get("evidence_ids",[]),"score evidence")
            if rids-source_ids:raise ValueError("score evidence outside candidate cluster")
            if dim=="payments" and val.get("score") is not None and not any(idx[i]["kind"]=="purchase" and (idx[i].get("payment_level") or 0)>=4 for i in rids):
                raise ValueError("payment score requires documented purchase; unknown otherwise")
        card=scorecard([idx[i] for i in sorted(source_ids)],{"idea":title,"criteria":criteria,"gates":{}},apply_credibility=False)
        support_scopes=len({(idx[i]["source"],idx[i]["scope"]) for i in support_ids})
        support_product_scopes=len({idx[i]["scope"] for i in support_ids if idx[i]["kind"]=="review" and idx[i].get("discovery_role","legacy_unrecorded") in {"direct","legacy_unrecorded"}})
        role_counts=Counter(idx[i].get("discovery_role","legacy_unrecorded") for i in support_ids)
        # Evidence readiness tier, never a profit or market attractiveness rank.
        area_statuses={c["area_id"]:area_audit.get(c["area_id"],{}).get("status","unverified") for c in used}
        mismatch=any(v=="mismatch" for v in area_statuses.values())
        tier="excluded_by_scope" if excluded else "scope_refinement_required" if mismatch else "deeper_validation_candidate" if support_product_scopes>=2 else "insufficient_evidence"
        out.append({**op,"scorecard":card,"support_scopes":support_scopes,"support_product_scopes":support_product_scopes,"support_records":len(support_ids),"support_role_counts":dict(role_counts),"product_kind":declared_kind,
                    "research_tier":tier,"decision":"SKIP" if excluded else "PIVOT" if mismatch else "VALIDATE","area_alignment":area_statuses,
                    "unknown_constraints":[k for k,v in dimensions.items() if v["status"]=="unknown"],
                    "evidence_links":[{"id":i,"url":idx[i]["url"],"source":idx[i]["source"],"scope":idx[i]["scope"],"published_at":idx[i].get("published_at"),"observed_at":idx[i]["observed_at"]} for i in sorted(source_ids)]})
    order={"deeper_validation_candidate":0,"insufficient_evidence":1,"scope_refinement_required":2,"excluded_by_scope":3}
    for o in out:
        o["related_hypotheses"]=[p["id"] for p in out if p["id"]!=o["id"] and set(p["cluster_ids"])&set(o["cluster_ids"])]
        o["scope_exclusion_text_flags"]=[x for x in scope.get("exclusions",[]) if normalize(x) in normalize(o["title"]+" "+o["solution"])]
        if o["scope_exclusion_text_flags"] and o["research_tier"] not in {"excluded_by_scope","scope_refinement_required"}:
            o["research_tier"]="insufficient_evidence"
            o["decision"]="VALIDATE"
    from .credibility import identity_audit, claim_audit, support, section_receipt, qualify_scores, linked_review
    identity=identity_audit(rows,proposal.get("identity_registry"),duplicate_audit=raw_audit)
    ledger=claim_audit(rows,proposal["credibility_claims"],identity) if "credibility_claims" in proposal else None
    reviewed_clusters=set()
    for c in clusters.values():
        target=next(x for x in proposal["clusters"] if x["id"]==c["id"])
        matched=linked_review(ledger,"clusters",target,c["support"],kinds={"observation","review_report"})
        if matched and any(set(x["counter"]["reported_ids"])==set(c["counter"]) for x in matched):reviewed_clusters.add(c["id"])
        c["credibility"]=section_receipt(identity,"clusters/"+c["id"],c["support"],c["counter"])
        if scope["dataset"]=="real":
            c["reported_support_product_scopes"]=c["support_product_scopes"]
            c["support_product_scopes"]=support(identity,[i for i in c["support"] if idx[i]["kind"]=="review"])["canonical_product_count"]
    for op in out:
        used=[clusters[c] for c in op["cluster_ids"]]
        support_ids=sorted(set().union(*(set(c["support"]) for c in used)))
        counter_ids=sorted(set().union(*(set(c["counter"]) for c in used)))
        eligible_direct=[i for i in support_ids if idx[i]["kind"]=="review" and idx[i].get("discovery_role","legacy_unrecorded")=="direct"]
        op["credibility"]=section_receipt(identity,"opportunities/"+op["id"],support_ids,counter_ids)
        op["verified_direct_product_count"]=support(identity,eligible_direct)["canonical_product_count"]
        if scope["dataset"]=="real":
            op["reported_support_product_scopes"]=op["support_product_scopes"]
            op["support_product_scopes"]=op["verified_direct_product_count"]
            if op["research_tier"] in {"deeper_validation_candidate","insufficient_evidence"}:
                op["research_tier"]="deeper_validation_candidate" if op["support_product_scopes"]>=2 and not op["credibility"]["support"]["unknown_ids"] and set(op["cluster_ids"])<=reviewed_clusters and all(v=="matched" for v in op["area_alignment"].values()) and not op.get("scope_exclusion_text_flags") else "insufficient_evidence"
            op["scorecard"]=qualify_scores(op["scorecard"],identity,ledger)
            op["mvp_status"]="proposal_only"
            op["sections"]=[section_receipt(identity,name,support_ids,counter_ids,proposal=name in {"mvp","commercial_plan","risks","features"}) for name in ("competitors","strength","weakness","gap","features","mvp","commercial_plan","risks","gate")]
    out.sort(key=lambda x:(order[x["research_tier"]],-x["support_product_scopes"],-x["support_scopes"],-x["scorecard"]["coverage_percent"],x["id"]))
    qa=None
    if "annotations" in proposal or "claims" in proposal:
        from .quality import quality_audit
        doc=proposal.get("claims")
        if not isinstance(doc,dict) or doc.get("market")!=scope["market"] or doc.get("dataset")!=scope["dataset"]:
            raise ValueError("claim ledger scope mismatch")
        qa=quality_audit(rows,proposal.get("annotations"),doc)
    if scope["dataset"]=="real" and (qa is None or qa["status"]=="blocked"):
        for op in out:
            if op["research_tier"]=="deeper_validation_candidate":op["research_tier"]="insufficient_evidence"
        out.sort(key=lambda x:(order[x["research_tier"]],-x["support_product_scopes"],-x["support_scopes"],-x["scorecard"]["coverage_percent"],x["id"]))
    report={"schema_version":1,"scope":scope,"clusters":list(clusters.values()),"opportunities":out,
            "coverage":{"rows":len(rows),"areas":dict(Counter(assignments.values()))},
            "quality_status":qa["status"] if qa else "not_run_review_required","quality":qa,"area_audit":area_audit,
            "credibility":{"schema_version":1,"identity":identity,"claim_ledger":ledger,"status":"review_required","dataset":scope["dataset"]},
            "input_fingerprints":{"scope":fingerprint(scope),"evidence":fingerprint(rows),"proposal":fingerprint(proposal)},
            "limitations":["Research priority orders evidence readiness, not expected profit or market size.",
                           "Unknown dimensions are unscored. No automatic BUILD. Host semantic coding needs independent review.",
                           "Scopes are product/source cohorts, not independent purchasers. No market prevalence estimated."]}

    from .report_quality import attach
    if isinstance(proposal.get("claims"),dict):
        report["claim_targets"]=proposal["claims"].get("claims",[])
    return attach(report,rows,"open")

def promote(report,opportunity_id,run_id,*,allow_provisional=False):
    if not isinstance(run_id,str) or not IDENTIFIER.fullmatch(run_id):raise ValueError("run_id")
    op=next((x for x in report.get("opportunities",[]) if x.get("id")==opportunity_id),None)
    if not op or op["research_tier"] in {"excluded_by_scope","scope_refinement_required"}:raise ValueError("unknown, excluded or misaligned opportunity")
    if report.get("quality_status")=="blocked":raise ValueError("quality gate blocked; repair claims before promotion")
    if report.get("quality_status")=="review_required":
        qa=report.get("quality")
        if not isinstance(qa,dict) or qa.get("status")!="review_required" or any(x.get("severity")=="block" for x in qa.get("issues",[])):
            raise ValueError("missing or inconsistent QA receipt")
    elif not allow_provisional:
        raise ValueError("run structural QA first or explicitly request provisional research draft")
    scope=report["scope"]
    if scope.get("dataset")=="real" and not allow_provisional:
        raise ValueError("v1.4 semantic/identity review required; only explicit provisional research promotion is allowed")
    return {"schema_version":1,"run_id":run_id,"idea":op["title"],"audience":op["audience"],
            "market":scope["market"],"dataset":scope["dataset"],"objective":"Feasibility of selected open discovery hypothesis: "+op["problem"],
            "business_plan":True,"queries":[],"origin":{"opportunity":opportunity_id,"cluster_ids":op["cluster_ids"],
                "evidence_links":op["evidence_links"],"falsifier":op["falsifier"],"scope_constraints":op["constraints"],"decision":"VALIDATE","quality_status":report.get("quality_status","not_run"),"provisional":bool(allow_provisional and (scope.get("dataset")=="real" or report.get("quality_status")!="review_required"))}}

def refinement_plan(scope,assessment,max_areas=2):
    """Bounded next-query plan for areas explicitly found misaligned. No network action."""
    bounded(max_areas,"max_areas",1,2)
    if assessment.get("scope")!=scope:raise ValueError("scope mismatch")
    initial={a["area_id"]:a for a in prepare_open(scope)["areas"]}
    items=[]
    for aid,review in assessment.get("area_audit",{}).items():
        if aid not in initial:raise ValueError("unknown area")
        if review.get("status") not in {"mismatch","partial","unverified"}:continue
        refined=string_list(review.get("refined_queries",[]),"refined_queries",3)
        if not refined:continue
        brief={**initial[aid]["scan_brief"]}
        original={normalize(x) for x in [brief["idea"]]+brief.get("synonyms",[])}
        queries=[q for q in refined if normalize(q) not in original]
        if not queries:continue
        brief.update(idea=queries[0],synonyms=queries[1:],max_queries=min(2,len(queries)))
        # Reviewer-supplied qualifiers are explicit and bounded.
        for key in ("audience_terms","audience_exclusions"):
            if key in review:brief[key]=string_list(review[key],key,10)
        items.append({"area_id":aid,"reason":text(review.get("rationale"),"alignment rationale"),"scan_brief":brief,
                      "note":"Do not treat consumer-side source as provider demand."})
        if len(items)>=max_areas:break
    return {"scope":scope,"refinements":items,"note":"New bounded query plan only; separate workspace and explicit access needed. No automatic repeat."}
