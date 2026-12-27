"""One-shot monitor contract: native host schedules, Python measures.
A plan is not a registered job. Host creates and reads back after approval.
No undocumented scheduler API is invoked by this module.
"""
from . import secure_io as sio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import time
from .competitors import HOSTS, app_url, parse_listing, history_report, atomic
from .models import fingerprint
from .transport import request_once
from .workflow import retry_ready

METRICS = ("rating_count", "review_count")
PROVIDERS = {"codex_scheduled_tasks", "chatgpt_scheduled_tasks", "dot_automation", "host_scheduler"}
MAX_TARGETS = 60

def stamp(value):
    if not isinstance(value, str): raise ValueError("ISO timestamp required")
    try: d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc: raise ValueError("ISO timestamp required") from exc
    if d.tzinfo is None or d.utcoffset() is None: raise ValueError("timestamp needs timezone")
    return d.astimezone(timezone.utc)

def utcnow(): return datetime.now(timezone.utc)

def bounded_text(value, label, limit=500):
    if not isinstance(value, str) or not value.strip() or len(value)>limit:
        raise ValueError(f"{label} required (max {limit})")
    return value.strip()

def snapshots(baseline):
    if not isinstance(baseline,dict) or baseline.get("market")!="IR" or baseline.get("schema_version")!=1:
        raise ValueError("IR snapshot report schema_version=1 required")
    raw=baseline.get("snapshots")
    if not isinstance(raw,list) or not 1<=len(raw)<=MAX_TARGETS:
        raise ValueError(f"baseline requires 1..{MAX_TARGETS} exact listings")
    seen=set();rows=[]
    for r in raw:
        if not isinstance(r,dict) or r.get("market")!="IR" or r.get("store") not in HOSTS:
            raise ValueError("invalid baseline listing")
        store,pkg=r["store"],r.get("package");canonical=app_url(store,pkg)
        if r.get("url")!=canonical or (store,pkg) in seen: raise ValueError("duplicate or noncanonical baseline identity")
        seen.add((store,pkg));at=stamp(r.get("observed_at"))
        for k in METRICS:
            v=r.get(k)
            if v is not None and (type(v) is not int or v<0): raise ValueError("counter must be integer >=0 or null")
        rows.append({"store":store,"market":"IR","package":pkg,"url":canonical,
                     "observed_at":at.isoformat(),"name":str(r.get("name") or pkg)[:200],
                     **{k:r.get(k) for k in METRICS},
                     "install_label":r.get("install_label"),"download_label":r.get("download_label")})
    return sorted(rows,key=lambda r:(r["store"],r["package"]))

def make_plan(baseline, *, title, due_at=None, min_days=7, timezone_name="Asia/Tehran"):
    """Build deterministic immutable one-shot monitor proposal from baseline."""
    rows=snapshots(baseline)
    if type(min_days) is not int or not 7<=min_days<=90: raise ValueError("minimum interval 7..90 days")
    newest=max(stamp(r["observed_at"]) for r in rows);first_due=newest+timedelta(days=min_days)
    due=stamp(due_at) if due_at else first_due
    if due<first_due or due>newest+timedelta(days=365): raise ValueError("due must be after minimum interval and within one year")
    try: tz=ZoneInfo(timezone_name)
    except (ValueError,TypeError,KeyError) as exc: raise ValueError("invalid IANA timezone") from exc
    body={"schema_version":1,"market":"IR","title":bounded_text(title,"title"),
          "baseline_sha256":fingerprint(baseline),"due_at":due.isoformat(),
          "local_due_at":due.astimezone(tz).isoformat(),"timezone":timezone_name,
          "minimum_days":min_days,"cadence":"once","target_count":len(rows),
          "targets":[{"store":r["store"],"package":r["package"],"url":r["url"],
                      "baseline_at":r["observed_at"],"available_metrics":[k for k in METRICS if r[k] is not None]} for r in rows],
          "metrics":list(METRICS),"approval_required":True,
          "host_action":"Register exactly one task on native scheduler after user approval; verify via tool read-back. If unavailable return unavailable, not registered.",
          "run_action":"Use monitor-run with immutable baseline/plan/receipt and stable workspace; report every target, changes, unknowns and errors to original user. No new schedule automatically.",
          "limits":"Public exact listing pages only; 2 seconds between requests; no access bypass; installs/download labels are not exact counts; growth is not sales or active users."}
    return {**body,"plan_id":"monitor-"+fingerprint(body)[:24],"status":"proposed"}

def check_plan(baseline,plan):
    if not isinstance(plan,dict): raise ValueError("monitor plan must be object")
    expected=make_plan(baseline,title=plan.get("title"),due_at=plan.get("due_at"),min_days=plan.get("minimum_days"),timezone_name=plan.get("timezone"))
    if expected!=plan: raise ValueError("monitor plan or baseline changed")
    return expected

def register_receipt(plan, receipt, existing=None):
    """Validate host-confirmed receipt, not independent proof of registration.
    External scheduler response must come from host after creation and read-back.
    """
    if not isinstance(receipt,dict) or receipt.get("schema_version")!=1 or receipt.get("plan_id")!=plan.get("plan_id"):
        raise ValueError("receipt does not bind to plan")
    status=receipt.get("status")
    if status not in {"registered","declined","unavailable","failed","manual"}: raise ValueError("invalid receipt status")
    allowed={"schema_version","plan_id","status","provider","job_id","scheduled_for","verified_at","approval","readback_verified","destination","reason"}
    if set(receipt)-allowed: raise ValueError("unknown receipt fields")
    if receipt.get("approval") not in {"explicit","preauthorized","declined","not_granted"}: raise ValueError("approval status required")
    if status=="registered":
        if receipt["approval"] not in {"explicit","preauthorized"} or receipt.get("readback_verified") is not True:
            raise ValueError("registration requires approval and host read-back")
        if receipt.get("provider") not in PROVIDERS: raise ValueError("unsupported scheduler provider")
        bounded_text(receipt.get("job_id"),"host job ID",200);bounded_text(receipt.get("destination"),"report destination",200)
        if stamp(receipt.get("scheduled_for"))!=stamp(plan["due_at"]): raise ValueError("host schedule differs from approved plan")
        if stamp(receipt.get("verified_at"))>=stamp(plan["due_at"]): raise ValueError("registration must be verified before due time")
    elif status=="manual":
        if receipt["approval"] not in {"explicit","preauthorized"}: raise ValueError("manual fallback needs approval")
        if receipt.get("job_id") or receipt.get("readback_verified"): raise ValueError("manual mode cannot claim a registered job")
        bounded_text(receipt.get("reason"),"manual reason")
    else:
        if receipt.get("job_id") or receipt.get("readback_verified") or receipt.get("scheduled_for"):
            raise ValueError("non-registration cannot claim scheduler confirmation")
        bounded_text(receipt.get("reason"),"reason")
    if existing is not None:
        if existing.get("plan_id")!=plan["plan_id"]: raise ValueError("existing receipt has different plan")
        if existing.get("status")=="registered" and existing!=receipt:
            if not (status=="registered" and all(existing.get(k)==receipt.get(k) for k in ("provider","job_id","scheduled_for","destination","approval"))):
                raise ValueError("already registered; do not create a duplicate")
            return existing
    return dict(receipt)

def run_monitor(baseline,plan,receipt,workspace,*,confirmed=False,retry_unavailable=False,
                transport=request_once,sleep=time.sleep,clock=utcnow):
    """Legacy runner cannot replay cached, unbound marketplace records."""
    from .execution import archive_only
    archive_only()


