"""Bounded orchestration: isolated source failures, resume, controlled retries."""
import time
from . import adapters
from .transport import fetch_with_retry, request_once

def provider(source):
    if source.startswith("digikala-"):return "digikala"
    if source in {"bazaar","bazaar-reviews"}:return "bazaar"
    return source

def execute(plan, ledger, *, source=None, transport=request_once, sleep=time.sleep):
    from .execution import require_replay,replay
    require_replay(transport)
    ledger.init(plan)
    blocked={provider(j["source"]) for j in ledger.status(plan.run_id)["jobs"] if j["status"]=="blocked"}
    for job in plan.jobs:
        if source and job.source != source:
            continue
        while True:
            state = ledger.job(plan.run_id, job.id)
            if state['status'] != 'pending':
                break
            page = state['next_page']
            if provider(job.source) in blocked:
                ledger.fail(plan.run_id,job.id,page,'blocked','provider_blocked_earlier')
                break
            try:
                url, ctype = adapters.address(job, page)
            except ValueError:
                ledger.fail(plan.run_id, job.id, page, 'invalid', 'invalid_source_key')
                break
            payload=adapters.bazaar_payload(job,page,plan.run_id)
            page_transport=(lambda u,c:transport(u,c,payload=payload)) if payload is not None else transport
            response = fetch_with_retry(url, ctype, delay=plan.retry_delay, max_attempts=plan.max_attempts, transport=replay(page_transport), sleep=sleep, on_attempt=lambda r: ledger.attempt(plan.run_id, job.id, page, r))
            if response.status != 'ok':
                ledger.fail(plan.run_id, job.id, page, response.status, response.reason or 'source_error')
                if response.status=='blocked':blocked.add(provider(job.source))
                break
            try:
                result = adapters.decode(job, page, response.body)
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                ledger.fail(plan.run_id, job.id, page, 'unavailable', 'parser_or_schema_mismatch')
                break
            status = ledger.commit_page(plan.run_id, job.id, page, result, job.pages)
            if status != 'pending':
                break
            sleep(plan.interval)
        sleep(plan.interval)
    return ledger.status(plan.run_id)
