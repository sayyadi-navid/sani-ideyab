"""Offline deterministic evidence validation and audit. No network or external deps."""
from ideayab_engine.secure_io import write as write_local
import argparse
import collections
import datetime
import json
import math
import re
from pathlib import Path
from urllib.parse import urlsplit

KINDS = {"review","question","job","price","purchase","feature"}
SENTIMENTS = {"positive","neutral","negative","mixed","unknown"}
REQ = {"schema_version","evidence_id","source","source_id","url","observed_at","published_at","market","kind","text","scope","dataset"}

def normalize_review_date(raw, calendar=None):
    """Do not guess relative dates or calendar. Explicit Persian solar dates only.

    The bounded 1390–1405 year table uses known Farvardin 1 dates; Gregorian
    ISO dates >= 1900 are accepted. No precision invented for a day-only date.
    """
    out = {'raw': raw, 'date': None, 'precision': 'unknown', 'calendar': calendar}
    if not isinstance(raw, str):
        return out
    text = raw.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')).strip()
    m = re.fullmatch(r'(\d{4})[-/](\d{1,2})[-/](\d{1,2})', text)
    if not m:
        # Preserve timezone only when actually given, and reject ambiguous calendar.
        if calendar in (None, 'gregorian') and re.match(r'^(19|20|21)\d\d-\d\d-\d\dT', text):
            try:
                parsed = datetime.datetime.fromisoformat(text.replace('Z', '+00:00'))
                if parsed.tzinfo is not None:
                    out.update(date=parsed.isoformat(), precision='timestamp', calendar='gregorian')
            except ValueError:
                pass
        return out
    y, mth, d = map(int, m.groups())
    try:
        if calendar in (None, 'gregorian') and 1900 <= y <= 2199:
            result = datetime.date(y, mth, d)
            cal = 'gregorian'
        elif calendar == 'jalali' and 1390 <= y <= 1405:
            # Iranian civil year starts for this bounded interval (Gregorian March).
            starts20 = {1391, 1395, 1399, 1403}
            start = datetime.date(y + 621, 3, 20 if y in starts20 else 21)
            next_start = datetime.date(y + 622, 3, 20 if y + 1 in starts20 else 21)
            length = 31 if mth <= 6 else 30 if mth <= 11 else (next_start-start).days - 336
            if not 1 <= mth <= 12 or not 1 <= d <= length:
                return out
            result = start + datetime.timedelta(days=(mth-1)*31 if mth <= 6 else 186+(mth-7)*30) + datetime.timedelta(days=d-1)
            cal = 'jalali'
        else:
            return out
    except ValueError:
        return out
    out.update(date=result.isoformat(), precision='day', calendar=cal)
    return out



def normalize_ingest_date(row):
    """Normalize a new review/question observation; never mutate the input.

    Existing ISO values and sealed historical records are preserved on read.
    Explicit replay writes a new ledger and requires re-binding dependent reports.
    A slash-form 13xx/14xx date is inferred only for known IR store reviews;
    other ambiguous calendars remain unknown. Raw value and precision stay visible.
    """
    if not isinstance(row, dict) or row.get('kind') not in ('review','question'):
        return row
    result = dict(row)
    raw = row.get('published_at_raw', row.get('published_at'))
    if 'published_at_raw' not in row and raw is None:
        return result
    calendar = row.get('calendar')
    basis='explicit_source_calendar' if calendar is not None else 'unknown'
    if calendar is None and row.get('market') == 'IR' and row.get('source') in ('bazaar','myket') and isinstance(raw,str):
        translated = raw.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩','01234567890123456789')).strip()
        if re.fullmatch(r'1[34]\d{2}/\d{1,2}/\d{1,2}', translated):
            calendar = 'jalali'
            basis='known_ir_store_slash_date'
    norm = normalize_review_date(raw, calendar)
    existing = row.get('published_at')
    # Old collectors allowed ISO datetimes without offsets. Keep valid Gregorian
    # values verbatim, including their original precision; never invent timezone.
    valid_existing = False
    if isinstance(existing, str) and re.match(r'^(19|20|21)\d\d-', existing):
        try:
            datetime.datetime.fromisoformat(existing.replace('Z','+00:00'))
            valid_existing = True
        except ValueError:
            pass
    if valid_existing:
        if norm['date'] and norm['date'][:10] != existing[:10]:
            norm['conflict'] = 'raw_normalization_disagrees_with_existing_date'
            norm['normalized_candidate'] = norm['date']
        # Preserve existing published_at, never silently overwrite an old binding.
        norm['date'] = existing
        norm['precision'] = 'day' if re.fullmatch(r'\d{4}-\d{2}-\d{2}',existing) else 'timestamp'
        norm['calendar'] = norm['calendar'] or 'gregorian'
    if norm['calendar']=='gregorian' and basis=='unknown':basis='gregorian_date_or_existing_iso'
    norm['calendar_basis']=basis
    norm['normalizer']='review-date-1.6.2-v1'
    result.update(published_at=norm['date'], published_at_raw=raw, date_metadata=norm)
    return result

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
        try:
            from ideayab_engine.review_contract import loads
            row=loads(line)
            if isinstance(row,dict) and row.get('schema_version')=='market-projection-pending/1':
                raise ValueError('stale workspace projection, inspect the durable checkpoint')
            rows.append(row)
        except json.JSONDecodeError: rows.append(None)
    return rows

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("audit"); a.add_argument("input"); a.add_argument("--market"); a.add_argument("--dataset",choices=["real","synthetic"]); a.add_argument("--output")
    args=parser.parse_args()
    output=audit(read_rows(args.input),args.market,args.dataset)
    text=json.dumps(output,ensure_ascii=False,indent=2)
    if args.output: write_local(args.output,text+"\n")
    else: print(text)
    return 2 if output["rejected"] else 0
if __name__=="__main__": raise SystemExit(main())
