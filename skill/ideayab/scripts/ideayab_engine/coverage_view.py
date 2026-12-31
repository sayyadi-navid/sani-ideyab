"""Read-only, checkpoint-bound surface report. Never creates a review grant."""
from collections import Counter
from . import secure_io as io
from .models import fingerprint as fp
from .execution import require
from .review_contract import loads


def summary(report, detail=False):
    section = report.get('native_page_analysis') or {}
    work = section.get('worklist') or {}
    rows = work.get('rows', [])
    active = [x for x in rows if x['status']!='outside_selection']
    receipts = report['receipts']
    result = dict(schema='sani-coverage/1', source_receipt=report.get('receipt_sha256'),
                  checkpoint=report.get('checkpoint_sha256'), acquisition=report.get('execution_kind'),
                  dataset=report['scope']['dataset'], status=report['status'], stop_reason=report.get('stop_reason'),
                  stores={}, total_listings=len(rows), active_listings=len(active),
                  packages=len({x['package'] for x in active}), complete_market=False,
                  dispatch_authorized=False, replay_allowed=False, network_calls=0)
    if not work:
        result.update(status='NO_NATIVE_PROJECTION',next_fa='دفتر صفحه‌های عمومی آماده نیست. ابتدا وضعیت پرونده را بررسی کنید.')
        return result
    for name in ('bazaar','myket'):
        local = [r for r in active if r['store']==name]
        logs = [r for r in receipts if r['task']['provider']==name]
        completed = [r for r in local if r.get('review_scope')=='eligible'
                     and r.get('end_documented') and r.get('review_coverage')=='END_OBSERVED']
        def unconfirmed(r):
            return (r.get('reason') in ('unknown_send_quarantined','outcome_unknown_not_replayed')
                    or ((r.get('pdp_validation') or {}).get('provenance') or {}).get('transport_reason')=='unknown_send_quarantined')
        result['stores'][name]=dict(
            blocked=name in report.get('blocked_providers',[]), attempts=len(logs),
            by_stage=dict(Counter(r['task']['stage'] for r in logs)),
            attempts_without_confirmed_response=sum(unconfirmed(r) for r in logs),
            browser_signals=dict(Counter(r['observed_error'] for r in logs if r.get('observed_error'))),
            http_statuses=dict(Counter(str(r['http_status']) for r in logs if r.get('http_status') is not None
                                       and r['execution_kind']=='native_http')),
            transport_signals=dict(Counter(r['transport_signal'] for r in logs if r.get('transport_signal'))),
            listings=len(local), pages=dict(Counter(r['status'] for r in local)),
            review_states=dict(Counter(r['next_status'] for r in local if r.get('next_status'))),
            full_texts=sum(r.get('full_texts',0) for r in local),
            controls=sum(bool(r.get('next_visible_control')) for r in local),
            verified_ends=len(completed), observed_total_reviews=None)
    # This projection is NOT the role-reviewed queue. Even screening-only rows
    # keep their control and cursor for the later reviewed campaign.
    result['reviews']=work['reviews']
    result['coverage']=work['coverage']
    result['retained_texts']=section['counts']['retained']
    result['requires_verified_roles']=True
    result['next_fa']=('این گزارش جزئی است. برای بررسی نظرهای بیشتر، شناسه‌ها و نقش‌ها را با همان رسید '
                       'در market-review-queue بازبینی و برای صف تأییدشده مجوز بگیرید. نبود کنترل به معنی پایان نیست.')
    if report.get('blocked_providers') or report.get('stop_reason') in ('unknown_send_quarantined','interrupted_unknown'):
        result['next_fa']='محدودیت یا نتیجهٔ نامعلوم ثبت شد. تماس را تکرار نکنید. ابتدا رسید و وضعیت مسیر را بررسی کنید.'
    if detail:
        fields=('listing_id','store','status','attempt','outcome','application','review_scope',
                'review_coverage','end_documented','pages_seen','full_texts','held','next_status','pagination')
        result['listings']=[{**{k:x.get(k) for k in fields}, 'control_seen':bool(x.get('next_visible_control')),
                             'cursor':(x.get('window') or {}).get('cursor')} for x in rows]
        result['inventory_sha256']=fp(result['listings'])
    return result


def read(workspace, *, with_presence=False):
    from .durable_checkpoint import DurableCheckpointStore
    from . import research110 as research, staged_budget, verified_head
    root = io.checked(workspace)
    require((root/'checkpoints/current.json').is_file(), 'no verified case')
    with research.workspace_lock(root):
        store = DurableCheckpointStore(root/'checkpoints')
        state = verified_head.open_state(store)
        require(not state.get('inflight'), 'inspect outstanding attempt first')
        bundle = store.verify_artifacts(require_current=True)
        report = loads(store.artifact_bytes(bundle,'market-report.json').decode('utf-8'))
        require(report['checkpoint_sha256']==staged_budget.state_hash(state) and
                report['receipts']==state['receipts'] and
                report['receipt_sha256']==fp({k:v for k,v in report.items() if k!='receipt_sha256'}),
                'stale workspace projection, inspect the durable checkpoint')
        result = summary(report,detail=True)
        if with_presence:
            from .presence import signal, present
            result['presentation'] = present(signal(report))
        return result
