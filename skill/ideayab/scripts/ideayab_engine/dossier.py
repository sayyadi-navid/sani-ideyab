"""Actionable multidisciplinary dossier; host proposes, engine audits and renders.

This is a planning document, not a product-build authorization. The prior
feasibility/open report supplies the research gate; references and typed
observations are checked but free-text interpretations still need independent
semantic review. No network calls, raw evidence text or financial forecasts.
"""
from collections import Counter
import math
import re
from urllib.parse import urlsplit, parse_qsl
from evidence import audit
from .analysis import unique_rows
from .models import IDENTIFIER, fingerprint

PROFILES = {"utility", "b2b", "game"}
PHASES = ("validate", "mvp", "later", "exclude")
BASES = {"evidence_backed", "hypothesis", "requirement"}
PROFILE_FIELDS = {
    "utility": {"jobs_to_be_done", "workflow", "data_portability"},
    "b2b": {"jobs_to_be_done", "workflow", "data_portability", "roles_permissions",
            "auditability", "integration", "support"},
    "game": {"core_loop", "progression", "economy_fairness", "accessibility", "live_ops", "qa"},
}
STATES = {"loading", "empty", "error", "offline", "success"}
CONCERNS = {"low", "medium", "high", "unknown"}
COMPETITIVE_KINDS = {"strength", "weakness", "gap", "table_stakes", "counter"}
INTENTS = {"preserve_strength", "fix_weakness", "unmet_need", "table_stakes", "experiment"}
DECISIONS = {"VALIDATE", "PIVOT", "SKIP", "BUILD_CANDIDATE"}
MAX_ITEMS = 100
SAFE_FIELDS = {"amount_min", "amount_max", "stars", "discovery_metadata.price",
               "discovery_metadata.rating_count", "discovery_metadata.stars",
               "discovery_metadata.forks", "discovery_metadata.review_count"}
DOLLAR_FIELDS = {"amount_min", "amount_max", "discovery_metadata.price"}
PRIOR_QUALITY_STATES = {"not_run", "not_run_review_required", "review_required", "blocked",
                        "pass", "passed", "ok", "complete", "invalid", "failed", "fail"}

def _object(x, name):
    if not isinstance(x, dict):
        raise ValueError(f"{name}: object required")
    return x

def _schema(x, name):
    if type(x.get("schema_version")) is not int or x["schema_version"] != 1:
        raise ValueError(f"{name}: schema_version=1 required")

def _text(x, name, limit=4000):
    if not isinstance(x, str) or not x.strip() or len(x) > limit:
        raise ValueError(f"{name}: bounded nonempty text required")
    return x

def _list(x, name, low=0, high=MAX_ITEMS):
    if not isinstance(x, list) or not low <= len(x) <= high:
        raise ValueError(f"{name}: list of {low}..{high} items required")
    return x

def _texts(x, name, low=0, high=30):
    return [_text(t, name) for t in _list(x, name, low, high)]

def _ids(x, name, allowed=None, low=0):
    vals = _list(x, name, low)
    for v in vals:
        _text(v, name, 400)
    if len(set(vals)) != len(vals) or (allowed is not None and not set(vals) <= allowed):
        raise ValueError(f"{name}: duplicate or unknown reference")
    return list(vals)

def _item_id(x, name, seen):
    fid = _text(x, name, 64)
    if not IDENTIFIER.fullmatch(fid) or fid in seen:
        raise ValueError(f"{name}: unsafe or duplicate ID")
    seen.add(fid)
    return fid

def _required_fields(doc, fields, name):
    return {f: _text(doc.get(f), f"{name}.{f}") for f in fields}

def _is_number(x):
    try:return type(x) in (int,float) and math.isfinite(x)
    except (OverflowError,TypeError):return False

def _value_at(row, field):
    o=row
    for part in field.split("."):
        if not isinstance(o,dict):return None
        o=o.get(part)
    return o

def _safe_url(value):
    """Don't expose local filesystem paths, credentials or sensitive query values."""
    try:
        u=urlsplit(value)
        if u.scheme not in {"https","http"} or not u.hostname or u.username or u.password:
            return None
        secret=("token","secret","password","auth","signature","sig","key","credential","session")
        if any(any(s in k.lower() for s in secret) for k,_ in parse_qsl(u.query,keep_blank_values=True)):
            return u._replace(query="",fragment="").geturl()
        return u._replace(fragment="").geturl()
    except (ValueError,TypeError):
        return None

def _source_entry(r):
    return {"id":r["evidence_id"],"source":r["source"],"scope":r["scope"],
            "kind":r["kind"],"url":_safe_url(r["url"]),"observed_at":r["observed_at"],
            "published_at":r.get("published_at"),"published_at_raw":r.get("published_at_raw")}

def _gate(prior, proposal, rows, raw_audit):
    """Derive, never accept a host-supplied BUILD authorization.

    Open reports bind exact evidence fingerprints and chosen opportunity.
    Older feasibility reports bind a deterministic audit only; source-byte hash
    verification requires original evidence file, which is not an input here.
    """
    prior=_object(prior,"prior report");_schema(prior,"prior report")
    mode=proposal["mode"]
    warnings=[]
    scope_index={r["evidence_id"]:r for r in rows}
    if mode=="open":
        scope=_object(prior.get("scope"),"prior scope")
        if (scope.get("market"),scope.get("dataset")) != (proposal["market"],proposal["dataset"]):
            raise ValueError("prior scope differs")
        hashes=_object(prior.get("input_fingerprints"),"prior input fingerprints")
        if hashes.get("evidence")!=fingerprint(rows) or hashes.get("scope")!=fingerprint(scope):
            raise ValueError("prior evidence/scope fingerprint mismatch")
        opportunity=proposal.get("opportunity_id")
        if not isinstance(opportunity,str) or not opportunity:
            raise ValueError("selected opportunity_id required in open mode")
        matches=[o for o in _list(prior.get("opportunities"),"prior opportunities",1)
                 if isinstance(o,dict) and o.get("id")==opportunity]
        if len(matches)!=1:
            raise ValueError("unknown or duplicate opportunity in prior")
        chosen=matches[0]
        if chosen.get("title")!=proposal["title"]:
            raise ValueError("proposal title differs from selected opportunity")
        kind=chosen.get("product_kind")
        if (kind=="game" and proposal["profile"]!="game") or (kind=="utility" and proposal["profile"]=="game"):
            raise ValueError("profile incompatible with prior opportunity kind")
        if proposal["profile"]=="game" and not scope.get("include_games",False):
            raise ValueError("game outside prior scope")
        links=_list(chosen.get("evidence_links"),"prior evidence links",1)
        allowed=set()
        for link in links:
            link=_object(link,"prior evidence link")
            eid=link.get("id")
            if not isinstance(eid,str) or eid not in scope_index or eid in allowed:
                raise ValueError("unknown or duplicate prior evidence link")
            row=scope_index[eid]
            for field in ("source","scope","url","published_at","observed_at"):
                if link.get(field)!=row.get(field):
                    raise ValueError("prior evidence provenance mismatch")
            allowed.add(eid)
        quality=prior.get("quality_status","not_run_review_required")
        tier=chosen.get("research_tier")
        if tier not in {"deeper_validation_candidate","insufficient_evidence","scope_refinement_required","excluded_by_scope"}:
            raise ValueError("unrecognized open research tier")
        decision=chosen.get("decision")
        status="blocked" if quality=="blocked" or tier=="excluded_by_scope" else "review_required"
        if tier=="excluded_by_scope":decision="SKIP"
        elif tier=="scope_refinement_required":decision="PIVOT"
        elif decision=="BUILD_CANDIDATE":decision="VALIDATE"
        if tier!="deeper_validation_candidate":
            warnings.append("opportunity_evidence_or_scope_inadequate")
        authority="prior_open_assessment"
        prior_binding="exact_canonical_evidence_and_scope_fingerprints"
    else:
        if proposal.get("opportunity_id") is not None:
            raise ValueError("unexpected opportunity_id in feasibility mode")
        brief=_object(prior.get("brief"),"prior brief")
        if (brief.get("market"),brief.get("dataset"),brief.get("idea")) != (proposal["market"],proposal["dataset"],proposal["title"]):
            raise ValueError("prior brief differs")
        # A compile report stores a deterministic audit, not a canonical
        # evidence fingerprint. Compare its entire audit, then explicitly warn
        # that this cannot prove raw source byte identity.
        if prior.get("evidence_audit")!=raw_audit:
            raise ValueError("prior evidence audit mismatch")
        allowed=set(scope_index)
        status=prior.get("status")
        if status not in {"blocked","review_required","structurally_checked"}:
            raise ValueError("unrecognized feasibility report status")
        quality=prior.get("quality_status","not_run")
        decision=prior.get("decision_proposed")
        tier=None
        authority="prior_feasibility_report"
        prior_binding="deterministic_audit_only"
        warnings.append("prior_source_bytes_not_verified")
    if quality not in PRIOR_QUALITY_STATES or decision not in DECISIONS:
        raise ValueError("unrecognized prior quality or decision")
    if quality in {"blocked","invalid","failed","fail"}:
        status="blocked"
    # This layer creates a document only. Strong evidence can justify a decision
    # review, never automatic approval or operations.
    if decision=="BUILD_CANDIDATE":
        decision="VALIDATE"
        warnings.append("build_candidate_requires_independent_review_and_owner_decision")
    if status=="blocked" and decision not in {"SKIP","PIVOT"}:
        decision="VALIDATE"
    requested=proposal.get("decision")
    if requested is not None and requested!=decision:
        raise ValueError("dossier decision may not upgrade or replace prior research gate")
    return allowed,{"mode":mode,"status":status,"quality_status":quality,
                    "decision_proposed":decision,"research_tier":tier,"authority":authority,
                    "prior_binding":prior_binding,"planning_only":True,
                    "implementation_authorized":False},warnings

def _research_context(prior,proposal,raw_audit):
    """Preserve prior evaluated summaries (authenticated only by prior binding).
    Missing dimensions remain null; scenarios are explicitly hypothetical.
    """
    context={
        "coverage":{"unique_rows":raw_audit["unique_rows"],"groups":[{
            k:g.get(k) for k in ("market","dataset","source","kind","n")
        } for g in raw_audit["groups"]]},
        "market_success":None,"market_share":None,"market_growth":None,
        "github_reuse":None,"competitor_matrix":None,"competition":None,
        "business_scenarios":None,"scorecard":None,"opportunity":None,
        "prior_missing_documents":[],"prior_invalid_documents":[],
        "measurement_note":"Prior observed counts are not market size, growth, sales or paid users. No metrics are invented."
    }
    if proposal["mode"]=="feasibility":
        context["audience"]=prior.get("brief",{}).get("audience")
        context["audience_status"]="brief_hypothesis_not_validated_persona"
        context["objective"]=prior.get("brief",{}).get("objective")
        results=prior.get("results",{})
        if not isinstance(results,dict):raise ValueError("invalid feasibility results")
        context["prior_missing_documents"]=prior.get("missing_documents",[])
        # retain names only; errors may contain private paths
        context["prior_invalid_documents"]=sorted(prior.get("invalid_documents",{}))
        card=results.get("opportunity.json")
        if isinstance(card,dict):
            context["scorecard"]={k:card.get(k) for k in ("score","score_range","coverage_percent","criteria","gates","verdict")}
        matrix=results.get("competitor-matrix.json")
        if isinstance(matrix,dict):
            context["competitor_matrix"]={
                "competitors":[{"id":c.get("id"),"name":c.get("name"),"market":c.get("market"),
                                "url":_safe_url(c.get("url"))} for c in matrix.get("competitors",[])],
                "features":[{k:f.get(k) for k in ("id","name","counts","coverage","table_stakes_candidate")} for f in matrix.get("features",[])],
                "note":matrix.get("note")}
        competition=results.get("competition.json")
        if isinstance(competition,dict):
            context["competition"]={k:competition.get(k) for k in ("score_if_complete","possible_range","coverage_weight_percent","weights","note")}
        economics=results.get("business-scenarios.json")
        if isinstance(economics,dict):
            context["business_scenarios"]={"currency":economics.get("currency"),"model":economics.get("model"),
                "status":"hypothetical_scenarios_not_forecast","note":economics.get("note"),
                "scenarios":[{k:a.get(k) for k in ("name","months","initial_paid","monthly_leads","conversion_bps","churn_bps","price","variable_per_paid","payment_fee_bps","fixed_monthly","cac_per_new","initial_investment","opening_cash","assumption_basis","total_gross","total_operating_cash_flow","ending_cash","unit_contribution_before_cac","static_break_even_paid_before_cac","first_cash_shortfall_month")} for a in economics.get("scenarios",[])]}
    else:
        chosen=next(o for o in prior["opportunities"] if o.get("id")==proposal["opportunity_id"])
        card=chosen.get("scorecard")
        if isinstance(card,dict):context["scorecard"]={k:card.get(k) for k in ("score","score_range","coverage_percent","criteria","gates","verdict")}
        context["opportunity"]={k:chosen.get(k) for k in ("id","problem","solution","audience","business_model","competition","falsifier","constraints","support_product_scopes","support_records","area_alignment","unknown_constraints")}
        context["opportunity"]["alternatives"]=[c.get("current_alternative") for c in prior.get("clusters",[]) if c.get("id") in chosen.get("cluster_ids",[])]
        context["coverage"]["prior_area_coverage"]=prior.get("coverage",{}).get("areas")
    return context

def _check_features(proposal, allowed):
    out=[];seen=set()
    for f in _list(proposal.get("features"),"features",1):
        f=_object(f,"feature");fid=_item_id(f.get("id"),"feature ID",seen)
        fields=_required_fields(f,("name","problem","proposal","rationale"),fid)
        phase=f.get("phase");basis=f.get("basis")
        if not isinstance(phase,str) or not isinstance(basis,str) or phase not in PHASES or basis not in BASES:
            raise ValueError(f"{fid}: invalid phase or basis")
        refs=_ids(f.get("evidence_ids"),fid+".evidence_ids",allowed)
        if basis=="evidence_backed" and not refs:
            raise ValueError(f"{fid}: evidence-backed feature requires references")
        if basis=="hypothesis" and phase=="mvp":
            raise ValueError(f"{fid}: unvalidated hypothesis cannot be committed MVP")
        deps=_ids(f.get("dependencies"),fid+".dependencies")
        acceptance=[_required_fields(_object(x,"acceptance"),("given","when","then"),fid+".acceptance")
                    for x in _list(f.get("acceptance"),fid+".acceptance",1,15)]
        intent=f.get("intent")
        if intent is not None and (not isinstance(intent,str) or intent not in INTENTS):
            raise ValueError(f"{fid}: invalid feature intent")
        if basis=="hypothesis" and intent not in (None,"experiment"):
            raise ValueError(f"{fid}: original hypothesis must be experiment, not proven gap/strength")
        inspiration=f.get("inspiration")
        if inspiration is not None:_text(inspiration,fid+".inspiration")
        effort=f.get("effort","unknown")
        if effort not in ("small","medium","large","unknown"):
            raise ValueError(f"{fid}: effort must be qualitative or unknown")
        owner=f.get("owner","نیازمند تعیین مالک")
        _text(owner,fid+".owner")
        if any(a["then"].strip().casefold().rstrip(".") in {"works well","works","ok","good","کار کند","درست کار کند","خوب کار کند"} for a in acceptance):
            raise ValueError(f"{fid}: vague acceptance result")
        out.append({"id":fid,**fields,"phase":phase,"basis":basis,"intent":intent,"effort":effort,"owner":owner,
                    "inspiration":inspiration,"evidence_ids":refs,
                    "dependencies":deps,"acceptance":acceptance})
    phases={x["id"]:PHASES.index(x["phase"]) for x in out}
    graph={x["id"]:x["dependencies"] for x in out}
    for fid,deps in graph.items():
        if any(d not in graph or d==fid or phases[d]>phases[fid] or
               (phases[fid]!=PHASES.index("exclude") and phases[d]==PHASES.index("exclude")) for d in deps):
            raise ValueError(f"{fid}: invalid, excluded or later dependency")
    done=set()
    def visit(fid,path):
        if fid in path:raise ValueError("feature dependency cycle")
        if fid not in done:
            for dep in graph[fid]:visit(dep,path|{fid})
            done.add(fid)
    for fid in graph:visit(fid,set())
    return out,seen

def _check_flows(proposal, active):
    seen=set();out=[]
    for f in _list(proposal.get("ux_flows"),"ux_flows",1):
        f=_object(f,"ux flow");fid=_item_id(f.get("id"),"UX flow ID",seen)
        states=_object(f.get("states"),fid+".states")
        if set(states)!=STATES:raise ValueError(f"{fid}: all UX states required")
        out.append({"id":fid,**_required_fields(f,("actor","trigger","accessibility"),fid),
                    "steps":_texts(f.get("steps"),fid+".steps",2),
                    "feature_ids":_ids(f.get("feature_ids"),fid+".features",active,1),
                    "states":_required_fields(states,sorted(STATES),fid+".states")})
    return out

def _check_engineering(proposal,active):
    e=_object(proposal.get("engineering"),"engineering")
    controls=_required_fields(e,("security","privacy","testing","operations"),"engineering")
    seen=set();out=[]
    for d in _list(e.get("architecture"),"engineering.architecture",1):
        d=_object(d,"architecture decision");did=_item_id(d.get("id"),"architecture decision ID",seen)
        fields=_required_fields(d,("decision","alternative","tradeoff"),did)
        if fields["decision"].strip()==fields["alternative"].strip():
            raise ValueError(f"{did}: real alternative required")
        out.append({"id":did,**fields,"feature_ids":_ids(d.get("feature_ids"),did+".features",active,1)})
    return {"architecture":out,**controls}

def _check_assumptions(proposal,allowed,idx):
    seen=set();out=[]
    for a in _list(proposal.get("business_assumptions"),"business_assumptions",1):
        a=_object(a,"business assumption");aid=_item_id(a.get("id"),"assumption ID",seen)
        fields=_required_fields(a,("name","rationale"),aid)
        status=a.get("status");value=a.get("value");unit=a.get("unit");metric=a.get("metric")
        if status not in {"unknown","hypothesis","observed"}:
            raise ValueError(f"{aid}: invalid assumption status")
        refs=_ids(a.get("evidence_ids"),aid+".evidence_ids",allowed)
        if metric is not None:_text(metric,aid+".metric",64)
        source_field=a.get("source_field")
        if status=="unknown":
            if value is not None or unit is not None or source_field is not None:
                raise ValueError(f"{aid}: unknown cannot carry value/unit/source field")
        elif status=="hypothesis":
            if value is not None and not (_is_number(value) or isinstance(value,str) and value.strip()):
                raise ValueError(f"{aid}: hypothesis value must be finite scalar")
            if value is None:
                raise ValueError(f"{aid}: hypothesis value required")
            if source_field is not None:
                raise ValueError(f"{aid}: hypothesis cannot masquerade as observed source field")
            if _is_number(value):_text(unit,aid+".unit",64)
            elif unit is not None:_text(unit,aid+".unit",64)
        else:
            if not isinstance(source_field,str) or source_field not in SAFE_FIELDS or not refs or not _is_number(value) or not metric:
                raise ValueError(f"{aid}: observed metric requires typed supported field, evidence, and numeric value")
            _text(unit,aid+".unit",64)
            if value<0:
                raise ValueError(f"{aid}: observed value must be nonnegative")
            for rid in refs:
                row=idx[rid]
                actual=_value_at(row,source_field)
                if not _is_number(actual) or actual!=value:
                    raise ValueError(f"{aid}: observed metric differs from evidence")
                if source_field in DOLLAR_FIELDS:
                    currency=row.get("currency") if not source_field.startswith("discovery_metadata.") else (row.get("discovery_metadata") or {}).get("currency")
                    if currency!=unit:raise ValueError(f"{aid}: observed currency mismatch")
                    if metric=="documented_payment":
                        if row["dataset"]!="real" or row["kind"]!="purchase" or (row.get("payment_level") or 0)<4:
                            raise ValueError(f"{aid}: documented payment requires real purchase evidence")
                    elif metric!="listed_price" or (row["kind"] not in {"price","feature","purchase"}):
                        raise ValueError(f"{aid}: monetary observations restricted to documented payment or listed price")
                elif metric!="public_counter" or unit!="count" or source_field=="stars":
                    # Stars are ordinal ratings, not public demand counters.
                    if source_field=="stars" and metric=="individual_rating" and unit=="stars":pass
                    else:raise ValueError(f"{aid}: counter metrics cannot imply revenue, sales, or payment")
        out.append({"id":aid,**fields,"status":status,"value":value,"unit":unit,
                    "evidence_ids":refs,"metric":metric,"source_field":source_field})
    return out,seen

def _check_validation(proposal,active,assumptions):
    seen=set();out=[]
    for v in _list(proposal.get("validation_plan"),"validation_plan",1):
        v=_object(v,"validation step");vid=_item_id(v.get("id"),"validation step ID",seen)
        fields=_required_fields(v,("hypothesis","method","success","stop","owner","gate"),vid)
        if fields["success"].strip()==fields["stop"].strip():
            raise ValueError(f"{vid}: success and stop must differ")
        frefs=_ids(v.get("feature_ids"),vid+".features",active)
        arefs=_ids(v.get("assumption_ids"),vid+".assumptions",assumptions)
        if not frefs and not arefs:raise ValueError(f"{vid}: validation must link a feature or assumption")
        out.append({"id":vid,**fields,"feature_ids":frefs,"assumption_ids":arefs})
    return out,seen

def _check_risks(proposal,validation_ids):
    seen=set();out=[]
    for r in _list(proposal.get("risks"),"risks",1):
        r=_object(r,"risk");rid=_item_id(r.get("id"),"risk ID",seen)
        fields=_required_fields(r,("description","mitigation","owner"),rid)
        impact=r.get("impact");likelihood=r.get("likelihood")
        if impact not in CONCERNS or likelihood not in CONCERNS:
            raise ValueError(f"{rid}: impact and likelihood required")
        refs=_ids(r.get("validation_ids"),rid+".validation",validation_ids)
        if impact=="high" and not refs:raise ValueError(f"{rid}: high-impact risk needs validation")
        out.append({"id":rid,**fields,"impact":impact,"likelihood":likelihood,"validation_ids":refs})
    return out

def _check_competitive_actions(proposal,allowed,feature_ids):
    seen=set();out=[]
    for a in _list(proposal.get("competitive_actions"),"competitive_actions",1):
        a=_object(a,"competitive action");cid=_item_id(a.get("id"),"competitive action ID",seen)
        fields=_required_fields(a,("competitor","observation","action","verification_needed"),cid)
        kind=a.get("kind");confidence=a.get("confidence")
        if not isinstance(kind,str) or kind not in COMPETITIVE_KINDS or not isinstance(confidence,str) or confidence not in CONCERNS:
            raise ValueError(f"{cid}: invalid competitive action kind or confidence")
        refs=_ids(a.get("evidence_ids"),cid+".evidence_ids",allowed)
        if confidence!="unknown" and not refs:
            raise ValueError(f"{cid}: known confidence requires evidence")
        if kind=="gap" and confidence=="high":
            raise ValueError(f"{cid}: competitor gap needs verification, cannot assert high-confidence absence")
        out.append({"id":cid,**fields,"kind":kind,"confidence":confidence,"evidence_ids":refs,
                    "feature_ids":_ids(a.get("feature_ids"),cid+".features",feature_ids,1)})
    return out

def _check_delivery_plan(proposal,active,validation_ids,phases):
    if "delivery_plan" not in proposal:return []
    seen=set();out=[]
    for m in _list(proposal.get("delivery_plan"),"delivery_plan",1):
        m=_object(m,"delivery milestone");mid=_item_id(m.get("id"),"milestone ID",seen)
        phase=m.get("phase")
        if phase not in PHASES[:-1]:raise ValueError(f"{mid}: delivery phase")
        frefs=_ids(m.get("feature_ids"),mid+".feature_ids",active,1)
        if any(PHASES.index(phases[f])>PHASES.index(phase) for f in frefs):
            raise ValueError(f"{mid}: milestone cannot schedule a later feature")
        out.append({"id":mid,**_required_fields(m,("name","owner","exit_gate"),mid),"phase":phase,
                    "feature_ids":frefs,"validation_ids":_ids(m.get("validation_ids"),mid+".validation",validation_ids,1),
                    "depends_on":_ids(m.get("depends_on"),mid+".depends_on")})
    order={m["id"]:i for i,m in enumerate(out)}
    for m in out:
        if any(d not in order or order[d]>=order[m["id"]] for d in m["depends_on"]):
            raise ValueError("delivery dependency must be an earlier milestone")
    return out

def _check_profile(proposal):
    profile=proposal["profile"]
    details=_object(proposal.get("profile_details"),"profile_details")
    if set(details)!=PROFILE_FIELDS[profile]:raise ValueError("profile details mismatch")
    out={}
    for k in sorted(details):
        out[k]=_texts(details[k],k,3,20) if k=="core_loop" else _text(details[k],k)
    return out

def validate_dossier(rows,prior,proposal,*,market_receipt=None):
    """Audit host-supplied dossier against matching validated prior report.

    Free-text design, success criteria and assumptions are hypotheses/plans,
    never performed work or commercial proof. Return redacted link registry.
    """
    from .evidence_authority import require_bound_inputs
    require_bound_inputs(rows,market_receipt)
    proposal=_object(proposal,"proposal");_schema(proposal,"proposal")
    for field in ("title","market","dataset","mode","profile"):
        _text(proposal.get(field),field)
    if (proposal["mode"] not in {"feasibility","open"} or proposal["profile"] not in PROFILES or
        proposal["dataset"] not in {"real","synthetic"} or not re.fullmatch(r"(?:[A-Z]{2}|GLOBAL)",proposal["market"])):
        raise ValueError("invalid mode/profile/market/dataset")
    raw_audit=audit(rows)
    if raw_audit["rejected"]:raise ValueError("invalid evidence rows")
    rows=unique_rows(rows)
    if not rows or len({r["evidence_id"] for r in rows})!=len(rows):
        raise ValueError("nonempty unique evidence identities required")
    if any((r["market"],r["dataset"])!=(proposal["market"],proposal["dataset"]) for r in rows):
        raise ValueError("mixed evidence market or dataset")
    idx={r["evidence_id"]:r for r in rows}
    allowed,gate,warnings=_gate(prior,proposal,rows,raw_audit)
    d=_object(proposal.get("decision_brief"),"decision_brief")
    brief={**_required_fields(d,("summary","why"),"decision_brief"),
           "non_goals":_texts(d.get("non_goals"),"non_goals",1),
           "unknowns":_texts(d.get("unknowns"),"unknowns",1),
           "evidence_ids":_ids(d.get("evidence_ids"),"decision brief evidence",allowed,1),
           "counter_evidence_ids":_ids(d.get("counter_evidence_ids"),"counter evidence",allowed)}
    if set(brief["evidence_ids"])&set(brief["counter_evidence_ids"]):
        raise ValueError("decision support and counter evidence overlap")
    if not brief["counter_evidence_ids"]:warnings.append("counter_evidence_not_supplied")
    if proposal["dataset"]=="synthetic":warnings.append("synthetic_evidence_not_market_validation")
    features,feature_ids=_check_features(proposal,allowed)
    active={f["id"] for f in features if f["phase"]!="exclude"}
    if not active:raise ValueError("dossier needs at least one feature to validate")
    if gate["decision_proposed"]=="SKIP" and any(f["phase"]=="mvp" for f in features):
        raise ValueError("excluded opportunity cannot have an MVP commitment")
    if gate["status"]=="blocked" and any(f["phase"]=="mvp" for f in features):
        raise ValueError("blocked research may describe validation only, not MVP")
    flows=_check_flows(proposal,active)
    engineering=_check_engineering(proposal,active)
    assumptions,assumption_ids=_check_assumptions(proposal,allowed,idx)
    validation,v_ids=_check_validation(proposal,active,assumption_ids)
    risks=_check_risks(proposal,v_ids)
    competitive=_check_competitive_actions(proposal,allowed,feature_ids)
    delivery=_check_delivery_plan(proposal,active,v_ids,{f["id"]:f["phase"] for f in features})
    if not delivery:warnings.append("delivery_plan_not_supplied")
    intent_by_kind={"strength":"preserve_strength","weakness":"fix_weakness","gap":"unmet_need","table_stakes":"table_stakes","counter":"experiment"}
    for f in features:
        suggested={intent_by_kind[a["kind"]] for a in competitive if f["id"] in a["feature_ids"]}
        if f["basis"]=="hypothesis":f["intent"]="experiment"
        elif f["intent"] is None:
            if len(suggested)==1:f["intent"]=next(iter(suggested))
            elif f["basis"]=="requirement":f["intent"]="table_stakes"
            else:
                f["intent"]="unclassified"
                warnings.append("feature_intent_needs_semantic_review")
        f["competitive_action_ids"]=[a["id"] for a in competitive if f["id"] in a["feature_ids"]]
    details=_check_profile(proposal)
    commercial_fields=("payer","positioning","channels","revenue_hypothesis","cost_drivers","launch_experiment","reuse_and_licensing","decision_inputs")
    commercial=proposal.get("commercial_plan")
    if commercial is None:
        commercial={k:"نامعلوم؛ تکمیل پیش از تصمیم ساخت" for k in commercial_fields}
        warnings.append("commercial_plan_not_supplied")
    else:
        commercial=_required_fields(_object(commercial,"commercial plan"),commercial_fields,"commercial_plan")
    touched=set().union(*(set(f["feature_ids"]) for f in flows+engineering["architecture"]))
    pending=set().union(*(set(v["feature_ids"]) for v in validation))
    hypotheses=[f for f in features if f["basis"]=="hypothesis"]
    if {f["id"] for f in hypotheses if f["phase"]!="exclude"}-pending:
        raise ValueError("unverified AI/analyst hypotheses require a linked validation experiment")
    innovation={"evidence_backed":[f["id"] for f in features if f["basis"]=="evidence_backed"],
                "foundational_requirements":[f["id"] for f in features if f["basis"]=="requirement"],
                "ai_analyst_hypotheses":[{"id":f["id"],"inspiration":f["inspiration"],
                    "phase":f["phase"],"validation_ids":[v["id"] for v in validation if f["id"] in v["feature_ids"]]}
                    for f in hypotheses],
                "note":"Original suggestions are unverified hypotheses; inspiration does not establish a market gap or unique capability. Test before MVP commitment."}
    ass_covered=set().union(*(set(v["assumption_ids"]) for v in validation))
    if active-touched:warnings.append("active_features_not_mapped_to_ux_or_architecture")
    if active-pending:warnings.append("active_features_without_validation_step")
    if {a["id"] for a in assumptions if a["status"]!="observed"}-ass_covered:
        warnings.append("unverified_assumptions_without_validation_step")
    used=set(brief["evidence_ids"])|set(brief["counter_evidence_ids"])
    for f in features:used.update(f["evidence_ids"])
    for a in assumptions:used.update(a["evidence_ids"])
    for a in competitive:used.update(a["evidence_ids"])
    registry=[_source_entry(idx[id]) for id in sorted(used)]
    result = {"schema_version":1,"title":proposal["title"],"market":proposal["market"],
            "dataset":proposal["dataset"],"profile":proposal["profile"],
            "opportunity_id":proposal.get("opportunity_id"),"gate":gate,
            "decision_brief":brief,"research_context":_research_context(prior,proposal,raw_audit),"features":features,"ux_flows":flows,"engineering":engineering,
            "business_assumptions":assumptions,"risks":risks,"validation_plan":validation,
            "competitive_actions":competitive,"delivery_plan":delivery,"innovation_portfolio":innovation,
            "profile_details":details,"commercial_plan":commercial,"source_registry":registry,"warnings":warnings,
            "coverage":{"evidence_available":len(rows),"selected_opportunity_evidence":len(allowed),
                        "referenced_evidence":len(used),"feature_count":len(features),
                        "flow_count":len(flows),"feature_phases":dict(Counter(f["phase"] for f in features)),
                        "assumption_statuses":dict(Counter(a["status"] for a in assumptions)),
                        "validation_steps":len(validation),"competitive_actions":len(competitive),"delivery_milestones":len(delivery)},
            "input_fingerprints":{"prior":fingerprint(prior),"evidence":fingerprint(rows),"proposal":fingerprint(proposal)},
            "limitations":["Structural checks do not prove semantic truth or actual market feasibility.",
                           "Architecture, acceptance criteria, risk assessments and planned experiments are proposals, not performed checks.",
                           "No product build, contact, transaction, investment or launch is authorized.",
                           "Public counts and prices do not establish actual demand or paid revenue."]}
    from .credibility import identity_audit, claim_audit, protect_dossier
    identity = identity_audit(rows, proposal.get("identity_registry"),duplicate_audit=raw_audit)
    ledger = None
    if "credibility_claims" in proposal:
        ledger = claim_audit(rows, proposal["credibility_claims"], identity)
        if any(set(c["support"]["reported_ids"]+c["counter"]["reported_ids"])-allowed for c in ledger["claims"]):
            raise ValueError("credibility claim outside selected opportunity")
    from .report_quality import attach, representation, validate_plan
    result=protect_dossier(result, identity, ledger, proposal)
    result['credibility']['raw_replay']=representation(rows)['raw_replay']
    if 'quality_plan' in proposal:
        result['quality_plan']=validate_plan(proposal['quality_plan'], result)
    if any(x.get("representation")=="public_review_text" for x in rows):
        from .claims import validate_report
        validate_report(result,market_receipt["scope"],{x["evidence_id"]:x for x in rows})
    return attach(result, rows, 'dossier')


def _md(x):
    if x is None:return "نامعلوم"
    # Escape Markdown/HTML and prevent arbitrary link or heading injection.
    # One pass: do not escape the '#' in the entities we just emitted.
    chars={"&":"&amp;","<":"&lt;",">":"&gt;","\n":" ","\r":" ","|":"&#124;","[":"&#91;","]":"&#93;",
           "*":"&#42;","_":"&#95;","`":"&#96;","#":"&#35;","\\":"&#92;"}
    return str(x).translate(str.maketrans(chars))

def _refs(ids):
    return ", ".join(_md(x) for x in ids) if ids else "نامعلوم / ندارد"

def render_dossier(result):
    """Render a validated result. No source review text emitted."""
    r=result;g=r["gate"];d=r["decision_brief"]
    lines=["# پرونده اجرایی و امکان‌سنجی محصول",_md(r["title"]),
           f"بازار: {_md(r['market'])} | پروفایل: {_md(r['profile'])} | تصمیم پژوهش: {_md(g['decision_proposed'])}",
           f"گیت: {_md(g['status'])} / {_md(g['quality_status'])} — صرفاً طرح پژوهشی؛ مجوز ساخت نیست.",
           "## خلاصه تصمیم", "تمام متن‌های تحلیلی و طراحی زیر گزارش ادعایی/فرضیه‌اند؛ فقط رسید معتبر دامنه مشخص دارد. شواهد خام یا هویت مستقل بدون رسید تأیید نمی‌شوند.",_md(d["summary"]),_md(d["why"]),
           "شواهد: "+_refs(d["evidence_ids"]),"شواهد مخالف: "+_refs(d["counter_evidence_ids"]),
           "### خارج از دامنه و نامعلوم‌ها",
           *["- "+_md(x) for x in d["non_goals"]],*["- نامعلوم: "+_md(x) for x in d["unknowns"]]]
    research=r["research_context"]
    lines+=["## خلاصه سنجش بازار و شواهد قبلی",
            f"رکورد یکتا: {research['coverage']['unique_rows']}؛ موفقیت تجاری، سهم و رشد بازار، و امکان استفاده GitHub بدون شواهد جداگانه نامعلوم‌اند.",
            "| منبع | نوع | تعداد نمونه |","|---|---|---:|"]
    for row in research["coverage"]["groups"]:
        lines.append(f"| {_md(row['source'])} | {_md(row['kind'])} | {_md(row['n'])} |")
    score=research.get("scorecard")
    if score:
        lines.append("نمره: "+_md(score.get("score"))+"؛ پوشش: "+_md(score.get("coverage_percent"))+"٪؛ بازه جبری: "+_md(score.get("score_range"))+"؛ نه پیش‌بینی سود.")
    else:lines.append("نمره و پوشش سنجش فرصت: نامعلوم.")
    if research.get("opportunity"):
        opp=research["opportunity"]
        lines+=["مسئله: "+_md(opp.get("problem")),"راه‌حل فرضی: "+_md(opp.get("solution")),
                "رقابت: "+_md(opp.get("competition")),"جایگزین‌های فعلی: "+_md(opp.get("alternatives")),
                "قیدهای حل‌نشده: "+_md(opp.get("unknown_constraints"))]
    matrix=research.get("competitor_matrix")
    if matrix:
        lines+=["### ماتریس قبلی اشتراک امکانات","| قابلیت | حاضر / جزئی / غایب / نامعلوم | پایه احتمالی |","|---|---|---|"]
        for f in matrix["features"]:
            lines.append(f"| {_md(f['name'])} | {_md(f['counts'])} | {_md(f['table_stakes_candidate'])} |")
        lines.append("رقبای بررسی‌شده: "+_md([c.get("name") for c in matrix["competitors"]]))
    else:lines.append("ماتریس رقبا: نامعلوم/تکمیل نشده.")
    competition=research.get("competition")
    if competition:
        lines.append("سختی رقابت: "+_md(competition["score_if_complete"])+"؛ پوشش "+_md(competition["coverage_weight_percent"])+"٪؛ بازه "+_md(competition["possible_range"]))
    else:lines.append("سختی رقابت: نامعلوم/تکمیل نشده.")
    economics=research.get("business_scenarios") or r.get("quality_plan",{}).get("economic_scenarios")
    if economics:
        lines+=["### سناریوهای اقتصادی پیشین — صرفاً مفروضات، نه پیش‌بینی",
                "| سناریو | ارز | ورودی قیمت / نرخ تبدیل | درآمد / جریان نقد / مانده |","|---|---|---|---|"]
        for a in economics["scenarios"]:
            lines.append(f"| {_md(a['name'])} | {_md(economics['currency'])} | {_md(a['price'])} / {_md(a['conversion_bps'])} bps | {_md(a['total_gross'])} / {_md(a['total_operating_cash_flow'])} / {_md(a['ending_cash'])} |")
    else:lines.append("سناریوی اقتصادی محاسبه‌شده: نامعلوم/تکمیل نشده.")
    lines.append("اسناد ناقص: "+_md(research["prior_missing_documents"])+"؛ اسناد نامعتبر: "+_md(research["prior_invalid_documents"]))
    lines+=["## PRD و بک‌لاگ پیشنهادی",
           "| ID | قابلیت و نیاز | پیشنهاد | مرحله / مبنا / قصد | شواهد / وابستگی |",
           "|---|---|---|---|---|"]
    for f in r["features"]:
        lines.append(f"| {_md(f['id'])} | {_md(f['name'])} — {_md(f['problem'])} | {_md(f['proposal'])} | {_md(f['phase'])} / {_md(f['basis'])} / {_md(f['intent'])} | {_refs(f['evidence_ids'])} / {_refs(f['dependencies'])} |")
    for f in r["features"]:
        lines+=["### معیار پذیرش پیشنهادی "+_md(f["id"]),_md(f["rationale"]),"مالک پیشنهادی: "+_md(f["owner"])+"؛ اندازه تقریبی کار (نه برآورد زمان/هزینه): "+_md(f["effort"])]
        for a in f["acceptance"]:
            lines.append("- پیش‌شرط: "+_md(a["given"])+"؛ رویداد: "+_md(a["when"])+"؛ نتیجه انتظاررفته: "+_md(a["then"]))
    innovation=r["innovation_portfolio"]
    lines+=["## پیشنهادهای خلاقانهٔ AI/تحلیلگر؛ فرضیه‌های نیازمند آزمایش",
            "قابلیت‌های مستند: "+_refs(innovation["evidence_backed"]),
            "الزامات پایهٔ پیشنهادی مهندسی/محصول (نه اثبات اشتراک بازار): "+_refs(innovation["foundational_requirements"])]
    for h in innovation["ai_analyst_hypotheses"]:
        lines.append("- "+_md(h["id"])+"؛ الهام: "+_md(h["inspiration"])+"؛ مرحله: "+_md(h["phase"])+"؛ آزمون: "+_refs(h["validation_ids"]))
    lines.append("پیشنهاد خلاقانه شاهد شکاف قطعی یا نوآوری انحصاری نیست؛ پیش از MVP آزمایش شود.")
    lines+=["## اقدام‌های رقابتی مستند", "| رقیب / نوع | مشاهده / اطمینان | اقدام و قابلیت‌ها | بررسی دیگر / شواهد |","|---|---|---|---|"]
    for a in r["competitive_actions"]:
        lines.append(f"| {_md(a['competitor'])} / {_md(a['kind'])} | {_md(a['observation'])} / {_md(a['confidence'])} | {_md(a['action'])} / {_refs(a['feature_ids'])} | {_md(a['verification_needed'])} / {_refs(a['evidence_ids'])} |")
    lines+=["## جریان‌های UX و وضعیت‌ها"]
    for f in r["ux_flows"]:
        lines+=["### جریان "+_md(f["id"]), "نقش: "+_md(f["actor"])+"؛ آغاز: "+_md(f["trigger"])+"؛ قابلیت: "+_refs(f["feature_ids"])]
        lines.extend(f"{i}. {_md(t)}" for i,t in enumerate(f["steps"],1))
        lines.extend("- "+_md(k)+": "+_md(v) for k,v in sorted(f["states"].items()))
        lines.append("دسترس‌پذیری: "+_md(f["accessibility"]))
    lines+=["## تصمیم‌های مهندسی؛ گزینه و هزینه انتخاب"]
    for a in r["engineering"]["architecture"]:
        lines+=["- "+_md(a["id"])+": "+_md(a["decision"])+"؛ جایگزین: "+_md(a["alternative"])+"؛ مصالحه: "+_md(a["tradeoff"])+"؛ قابلیت: "+_refs(a["feature_ids"])]
    for k in ("security","privacy","testing","operations"):
        lines.append("- "+_md(k)+": "+_md(r["engineering"][k]))
    lines+=["## مفروضات کسب‌وکار (پیش‌بینی نیست)",
            "| ID | فرض | وضعیت | مقدار / واحد | دلیل و شاهد |","|---|---|---|---|---|"]
    for a in r["business_assumptions"]:
        lines.append(f"| {_md(a['id'])} | {_md(a['name'])} | {_md(a['status'])} | {_md(a['value'])} / {_md(a['unit'])} | {_md(a['rationale'])}؛ {_refs(a['evidence_ids'])} |")
    lines+=["## مسیر ورود به بازار و ساخت/خرید؛ پیشنهاد، نه نتیجهٔ آزمون"]
    for k,v in r.get("commercial_plan",{}).items():
        lines.append("- "+_md(k)+": "+_md(v))
    lines+=["## ریسک و راه کاهش"]
    for x in r["risks"]:
        lines.append("- "+_md(x["id"])+": "+_md(x["description"])+"؛ اثر/احتمال: "+_md(x["impact"])+"/"+_md(x["likelihood"])+"؛ کاهش: "+_md(x["mitigation"])+"؛ مسئول پیشنهادی: "+_md(x["owner"])+"؛ آزمون: "+_refs(x["validation_ids"]))
    lines+=["## برنامهٔ آزمون و گیت بعدی"]
    for v in r["validation_plan"]:
        lines+=["### "+_md(v["id"]),_md(v["hypothesis"]), "روش پیشنهادی: "+_md(v["method"]),
                "معیار موفقیت: "+_md(v["success"]), "شرط توقف: "+_md(v["stop"]),
                "مسئول پیشنهادی: "+_md(v["owner"])+"؛ گیت: "+_md(v["gate"]),
                "قابلیت/فرض: "+_refs(v["feature_ids"])+" / "+_refs(v["assumption_ids"])]
    lines+=["## نقشه تحویل پیشنهادی"]
    for m in r["delivery_plan"]:
        lines.append("- "+_md(m["id"])+": "+_md(m["name"])+"؛ مرحله: "+_md(m["phase"])+"؛ مسئول: "+_md(m["owner"])+"؛ پیش‌نیاز: "+_refs(m["depends_on"])+"؛ قابلیت/آزمون: "+_refs(m["feature_ids"])+" / "+_refs(m["validation_ids"])+"؛ خروج: "+_md(m["exit_gate"]))
    if not r["delivery_plan"]:lines.append("ترتیب تحویل/مالک مراحل نیاز به تکمیل دارد.")
    lines+=["## الزامات ویژه پروفایل"]
    for k,v in r["profile_details"].items():
        lines.append("- "+_md(k)+": "+(" ← ".join(_md(t) for t in v) if isinstance(v,list) else _md(v)))
    lines+=["## ردگیری شواهد (بدون متن خام)",
            "| شناسه | منبع / نوع | نشانی عمومی یا منبع خصوصی | زمان مشاهده / انتشار |",
            "|---|---|---|---|"]
    for ref in r["source_registry"]:
        lines.append(f"| {_md(ref['id'])} | {_md(ref['source'])} / {_md(ref['kind'])} | {_md(ref['url']) if ref['url'] else 'نشانی خصوصی یا حساس حذف شد'} | {_md(ref['observed_at'])} / {_md(ref['published_at'] or ref['published_at_raw'])} |")
    if r.get("credibility"):
        cr=r["credibility"]
        lines += ["## ممیزی اعتبار 1.4 — وضعیت معنایی مستقل: نیازمند بررسی",
                  "رکوردهای واجد شرایط رسید: "+str(cr["identity"]["eligible_record_count"])+"؛ محصولات canonical واجد شرایط: "+str(cr["identity"]["verified_product_count"]),
                  "| بخش | وضعیت | شواهد واجد شرایط / ارجاع گزارش‌شده |", "|---|---|---|"]
        for x in cr["sections"]:
            lines.append(f"| {_md(x['section'])} | {_md(x['status'])} | {len(x['support']['eligible_ids'])} / {len(x['support']['reported_ids'])} |")
        lines.append("شواهد نامطمئن حذف نشده‌اند؛ شناسه‌ها، دلیل تنزل و وضعیت هر رکورد در JSON ثبت شده است. هیچ آزمون عملکرد یا صحت انسانی ادعا نمی‌شود.")
    if r.get("quality_plan"):
        qp=r["quality_plan"]
        lines += ["## طرح سنجش تکمیلی — فرضیه و معیار آزمون، نه نتیجه اجرا"]
        if qp.get("persona"):
            lines.append("پرسونای فرضی و آزمون مرتبط: "+_md(qp["persona"]))
        for m in qp.get("measurements",[]):
            if m.get("kind") == "observable":
                lines.append("- "+_md(m["target_id"])+" / "+_md(m["target"])+": "+_md(m["expected"])+"؛ جامعه: "+_md(m["population"])+"؛ روش: "+_md(m["method"]))
            else:
                lines.append("- "+_md(m["target_id"])+" / "+_md(m["target"])+": "+_md(m["measure"])+" "+_md(m["operator"])+" "+_md(m["threshold"])+" "+_md(m["unit"])+"؛ نمونه: "+_md(m["sample_size"])+"؛ جامعه: "+_md(m["population"])+"؛ روش: "+_md(m["method"]))
        for k,v in qp.get("domain_controls",{}).items():
            lines.append("- "+_md(k)+": "+_md(v["proposal"])+"؛ آزمون: "+_refs(v["validation_ids"]))
    if r.get("report_quality"):
        q=r["report_quality"]
        lines += ["## کیفیت گزارش 1.5 — کنترل ساختاری، نه نمره تجاری",
                  "وضعیت: "+_md(q["status"])+"؛ داوری معنایی مستقل انجام نشده.",
                  "| بخش | کنترل موفق / کل | وضعیت |", "|---|---|---|"]
        for section, item in q["sections"].items():
            lines.append(f"| {_md(section)} | {item['passed']} / {item['denominator']} | {_md(item['status'])} |")
        lines += ["### اقدامات تکمیلی (شناسه مسیر دقیق در JSON)"]
        for issue in q["actions"]:
            lines.append("- "+_md(issue["owner"])+": "+_md(issue["action"])+" — "+_md(issue["path"]))
    lines+=["## هشدارها و محدودیت‌ها",*["- "+_md(x) for x in r["warnings"]],*["- "+_md(x) for x in r["limitations"]]]
    return "\n".join(lines)+"\n"

# Clear aliases for programmatic host integration.
build_dossier=validate_dossier
audit_dossier=validate_dossier
