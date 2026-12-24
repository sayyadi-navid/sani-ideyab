"""Cross-domain acceptance receipt validation and bounded comparison."""
from collections import Counter

DOMAINS={"building","invoice","retail","ai","word","simulation"}
LABELS={"direct","adjacent","alternative","irrelevant","unknown"}
METHODS={"cli","in_memory","public_web","mixed","unavailable"}

def int_count(v,name,nullable=False):
    if v is None and nullable:return None
    if type(v) is not int or v<0:raise ValueError(f"{name}: nonnegative integer required")
    return v

def evaluate_benchmark(document):
    if not isinstance(document,dict) or document.get("schema_version")!=1:
        raise ValueError("benchmark schema_version 1 required")
    cases=document.get("cases")
    if not isinstance(cases,list) or not cases:raise ValueError("cases required")
    seen=set(); results=[]
    for c in cases:
        domain=c.get("domain")
        if domain not in DOMAINS or domain in seen:raise ValueError("unknown or duplicate domain")
        seen.add(domain)
        method=c.get("method")
        if method not in METHODS:raise ValueError("explicit method required")
        attempted=int_count(c.get("search_attempted"),"attempted",True)
        successful=int_count(c.get("search_successful"),"successful",True)
        if successful is not None and (attempted is None or successful>attempted):raise ValueError("invalid search counts")
        candidates=int_count(c.get("candidate_count"),"candidates",True)
        details=int_count(c.get("detail_count"),"details",True)
        detail_attempted=int_count(c.get("detail_attempted"),"detail_attempted",True)
        review_attempted=int_count(c.get("review_attempted"),"review_attempted",True)
        review_successful=int_count(c.get("review_successful"),"review_successful",True)
        if details is not None and detail_attempted is not None and details>detail_attempted:
            raise ValueError("invalid detail counts")
        if review_successful is not None and (review_attempted is None or review_successful>review_attempted):
            raise ValueError("invalid review coverage")
        reviews=int_count(c.get("review_count"),"reviews",True)
        verified=c.get("verified_listings",[])
        if not isinstance(verified,list):raise ValueError("verified_listings list required")
        pkgs=set()
        for v in verified:
            if not isinstance(v,dict) or not isinstance(v.get("package"),str) or not v["package"].strip() or not isinstance(v.get("url"),str) or not v["url"].startswith("https://"):
                raise ValueError("verified listing requires package and HTTPS URL")
            pkgs.add(v["package"])
        manual=c.get("manual_labels",[])
        if not isinstance(manual,list):raise ValueError("manual labels list required")
        ids=set();counts=Counter()
        for x in manual:
            if x.get("label") not in LABELS or not isinstance(x.get("package"),str) or x["package"] in ids:
                raise ValueError("unknown or duplicate manual label")
            ids.add(x["package"]);counts[x["label"]]+=1
        if candidates is not None and len(ids)>candidates:raise ValueError("manual labels exceed sample")
        pos=int_count(c.get("positive_observations"),"positive",True)
        neg=int_count(c.get("negative_observations"),"negative",True)
        if reviews is not None and any(x is not None and x>reviews for x in (pos,neg)):
            raise ValueError("sentiment exceeds review sample")
        criteria={"live_search": successful is not None and successful>0 and method in {"cli","in_memory","mixed"},
                  "three_verified_listings":len(pkgs)>=3,
                  "balanced_review_evidence":pos is not None and neg is not None and pos>0 and neg>0,
                  "hypothesis_with_falsifier":bool(c.get("hypothesis") and c.get("falsifier")),
                  "competition_and_limitations":bool(c.get("competition") and c.get("limitations"))}
        if c.get("decision") not in {"VALIDATE","PIVOT","SKIP","UNKNOWN"}:raise ValueError("benchmark cannot authorize build")
        complete_transport=bool(method=="cli" and attempted is not None and attempted>0 and successful==attempted
                         and detail_attempted is not None and detail_attempted>0 and details==detail_attempted
                         and review_attempted is not None and review_attempted>0 and review_successful==review_attempted)
        results.append({**c,"criteria":criteria,"criteria_count":sum(criteria.values()),"complete_transport":complete_transport,
                        "verified_distinct_packages":len(pkgs),"manual_label_counts":dict(counts),
                        "sample_direct_fraction":counts["direct"]/len(ids) if ids else None,
                        "status":"sample_pass" if all(criteria.values()) and complete_transport else "partial",
                        "note":"Selected human/AI judgments, not ground truth or platform-wide accuracy."})
    return {"schema_version":1,"cases":results,"missing_domains":sorted(DOMAINS-seen),
            "samples_passed":sum(x["status"]=="sample_pass" for x in results),
            "note":"No cross-domain ranking of sales or profits. Definition of checked sample only; method distinctions retained."}
