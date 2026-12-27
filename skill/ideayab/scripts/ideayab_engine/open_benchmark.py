"""Acceptance receipts for heterogeneous open-discovery pilots."""
from collections import Counter

def evaluate_open_benchmark(data):
    if not isinstance(data,dict) or data.get("schema_version")!=1:raise ValueError("schema_version 1 required")
    cases=data.get("cases")
    if not isinstance(cases,list) or not cases:raise ValueError("cases required")
    seen=set();out=[]
    for c in cases:
        cid=c.get("id")
        if not isinstance(cid,str) or not cid or cid in seen:raise ValueError("duplicate or invalid case")
        seen.add(cid)
        if c.get("method") not in {"cli","in_memory","mixed","unavailable"}:raise ValueError("method required")
        def count(name):
            v=c.get(name)
            if v is not None and (type(v) is not int or v<0):raise ValueError("invalid count "+name)
            return v
        areas=count("area_count")
        if areas is None or areas<2:raise ValueError("two areas required")
        search,sok=count("search_attempted"),count("search_successful")
        detail,dok=count("detail_attempted"),count("detail_successful")
        review,rok=count("review_attempted"),count("review_successful")
        rows,sampled=count("review_rows"),count("sampled_rows")
        for a,b in [(search,sok),(detail,dok),(review,rok),(rows,sampled)]:
            if a is not None and b is not None and b>a:raise ValueError("success exceeds attempted")
        if type(c.get("assessed")) is not bool:raise ValueError("assessment status required")
        if c.get("qa_status") not in {"review_required","blocked","not_run","unknown"}:raise ValueError("QA status")
        opps=c.get("opportunities",[])
        if not isinstance(opps,list):raise ValueError("opportunities list")
        for o in opps:
            if o.get("tier") not in {"deeper_validation_candidate","insufficient_evidence","scope_refinement_required","excluded_by_scope"}:
                raise ValueError("invalid opportunity tier")
        if not c["assessed"] and any(o.get("engine_assessed") for o in opps):
            raise ValueError("unexecuted assessment cannot be claimed")
        checks={"search_full":search is not None and search==sok and search>0,
                "detail_full":detail is not None and detail==dok and detail>0,
                "review_full":review is not None and review==rok and review>0,
                "semantic_sample":sampled is not None and sampled>0 and c["assessed"],
                "qa_structural":c["qa_status"]=="review_required",
                "full_cli":c["method"]=="cli"}
        out.append({**c,"checks":checks,"status":"bounded_full" if all(checks.values()) else "partial",
                    "note":"Bounded acceptance, not market coverage or semantic accuracy."})
    summary={}
    for k in ("area_count","search_attempted","search_successful","review_rows","sampled_rows"):
        values=[x.get(k) for x in out]
        summary[k]={"sum_of_reported_case_counts":sum(v for v in values if v is not None),
                    "cases_with_count":sum(v is not None for v in values)}
    return {"schema_version":1,"cases":out,"summary":summary,
            "methods":dict(Counter(x["method"] for x in out)),
            "statuses":dict(Counter(x["status"] for x in out)),
            "note":"Counts across cases can overlap; in-memory and full CLI distinct. No global unique claim."}
