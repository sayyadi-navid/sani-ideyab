"""Offline deterministic evidence validation and audit. No network or external deps."""
import argparse
import collections
import datetime
import json
import math
from pathlib import Path
from urllib.parse import urlsplit

KINDS = {"review","question","job","price","purchase","feature"}
SENTIMENTS = {"positive","neutral","negative","mixed","unknown"}
REQ = {"schema_version","evidence_id","source","source_id","url","observed_at","published_at","market","kind","text","scope","dataset"}

def validate(r):
    if not isinstance(r, dict): return ["not an object"]
    errors = ["missing: "+k for k in sorted(REQ-r.keys())]
    for k in ("evidence_id","source","url","observed_at","market","kind","text","scope","dataset"):
        if k in r and (not isinstance(r[k], str) or not r[k].strip()): errors.append("invalid "+k)
    if type(r.get("schema_version")) is not int or r.get("schema_version") != 1: errors.append("schema_version")
    if r.get("kind") not in KINDS if isinstance(r.get("kind"),str) else True: errors.append("kind")
    if r.get("dataset") not in ("real","synthetic"): errors.append("dataset")
    for date in ("observed_at","published_at"):
        if r.get(date) is None and date=="published_at": continue
        try: datetime.datetime.fromisoformat(r.get(date,"").replace("Z","+00:00"))
        except (ValueError,TypeError,AttributeError): errors.append("date "+date)
    try:
        u=urlsplit(r.get("url",""))
        if not ((u.scheme in ("http","https") and u.hostname) or (u.scheme=="file" and u.path)): errors.append("url")
    except (ValueError,TypeError,AttributeError): errors.append("url")
    for k in ("source_id","actor_key"):
        if r.get(k) is not None and (not isinstance(r[k],str) or not r[k].strip()): errors.append(k)
    for k in ("stars","payment_level"):
        v=r.get(k)
        if v is not None and (type(v) is not int or not 1<=v<=5): errors.append(k)
    if r.get("sentiment","unknown") not in SENTIMENTS if isinstance(r.get("sentiment","unknown"),str) else True: errors.append("sentiment")
    tags=r.get("tags",[])
    if not isinstance(tags,list) or any(not isinstance(t,str) or not t.strip() for t in tags): errors.append("tags")
    vals=[r.get(k) for k in ("amount_min","amount_max")]
    if any(v is not None for v in vals):
        if not isinstance(r.get("currency"),str) or not r["currency"].strip(): errors.append("currency required")
        if any(v is not None and (type(v) not in (int,float) or not math.isfinite(v) or v<0) for v in vals): errors.append("amount")
        elif all(v is not None for v in vals) and vals[0]>vals[1]: errors.append("amount range")
    return errors

def key(r):
    scope = None if r["kind"] == "job" and r["source_id"] is not None else r["scope"]
    base=(r["dataset"],r["market"],r["source"],scope,r["kind"])
    if r["source_id"] is not None: return base+("id",r["source_id"])
    # Weak exact duplicate grouping; never infer unique people.
    return base+("exact",r["url"],r["published_at"]," ".join(r["text"].split()))

def audit(rows, market=None, dataset=None):
    seen={}; internal={}; dup=[]; rejected=[]; valid=[]
    for i,r in enumerate(rows,1):
        err=validate(r)
        if err: rejected.append({"line":i,"errors":err}); continue
        if market and r["market"]!=market or dataset and r["dataset"]!=dataset: continue
        k=key(r); eid=(r["dataset"],r["market"],r["evidence_id"])
        if eid in internal and internal[eid]!=k:
            rejected.append({"line":i,"errors":["evidence_id collision"]}); continue
        internal[eid]=k
        if k in seen:
            first=seen[k]
            dup.append({"kept":first["evidence_id"],"duplicate":r["evidence_id"],"basis":"stable id" if r["source_id"] else "weak exact match","content_changed":first["text"]!=r["text"]})
            continue
        seen[k]=r; valid.append(r)
    groups={}
    for r in valid:
        g=groups.setdefault((r["market"],r["dataset"],r["source"],r["kind"]), {"n":0,"stars":collections.Counter(),"sentiment":collections.Counter(),"tags":collections.Counter(),"payment_level":collections.Counter(),"known_actor_keys":set(),"unknown_actor_rows":0})
        g["n"]+=1
        g["stars"][str(r.get("stars") or "unknown")]+=1
        g["sentiment"][r.get("sentiment") or "unknown"]+=1
        g["payment_level"][str(r.get("payment_level") or "unknown")]+=1
        g["tags"].update(set(r.get("tags",[])))
        if r.get("actor_key"): g["known_actor_keys"].add(r["actor_key"])
        else: g["unknown_actor_rows"]+=1
    result=[]
    for (m,d,s,k),g in sorted(groups.items()):
        g["distinct_documented_actor_keys"]=len(g.pop("known_actor_keys"))
        result.append(dict(market=m,dataset=d,source=s,kind=k,**g))
    return {"input_rows":len(rows),"filter_market":market,"filter_dataset":dataset,"unique_rows":len(valid),"duplicates":dup,"rejected":rejected,"groups":result,"limitations":["Sample counts are not sales or population estimates.","Cross-source reposts and semantic duplicates require verification.","Unknown actor keys do not establish independence.","First encountered record retained; changed duplicates require review."]}

def read_rows(p):
    rows=[]
    for line in Path(p).read_text(encoding="utf-8-sig").splitlines():
        try: rows.append(json.loads(line))
        except json.JSONDecodeError: rows.append(None)
    return rows

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("audit"); a.add_argument("input"); a.add_argument("--market"); a.add_argument("--dataset",choices=["real","synthetic"]); a.add_argument("--output")
    args=parser.parse_args()
    output=audit(read_rows(args.input),args.market,args.dataset)
    text=json.dumps(output,ensure_ascii=False,indent=2)
    if args.output: Path(args.output).write_text(text+"\n",encoding="utf-8")
    else: print(text)
    return 2 if output["rejected"] else 0
if __name__=="__main__": raise SystemExit(main())
