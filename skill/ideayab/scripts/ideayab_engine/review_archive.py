"""Read-only local reproduction. This module never issues execution authority."""
from hashlib import sha256
from .models import fingerprint as digest
from .review_admission import Target, normalize
from . import review_contract as rc
from .review_ledger import reconcile
from .execution import require


def reproduce(bound,cap):
    pre=rc.Preflight(bound,cap)
    items=pre.run()
    occurrences,independent=reconcile(items,cap.receipt,[],row_hashes=pre.row_hashes)
    return dict(rows=[normalize(x,pre.exp) for x in independent],
                accepted=occurrences,capture=cap.signature(),executable=False,
                policy=bound.profile,checked=pre.paths)


def read_archive(context,body):
    receipt=context['receipt']
    prior=context['preceding_pdp']
    scope=context['scope']
    target=Target.from_receipt(receipt,prior)
    host=receipt['task']['stage']=='host_review'
    kind=rc.page_kind(target.store,body)
    if host:
        pinned=receipt['host_payload']
        require(digest(pinned)==receipt['response_sha256'] and
                receipt['source_receipt']==pinned['source_receipt'],'archive log drift')
        bound=rc.fact_index(kind,target,receipt,scope,pinned['checkpoint_sha256'])
        cap=rc.Capture(rc.pack(body),pinned['rows'][0]['url'],receipt['finished_at'],
                       receipt['source_receipt'],target.origin)
    else:
        pinned=receipt['review_source']
        require(sha256(pinned.encode()).hexdigest()==receipt['body_sha256'],'archive source drift')
        bound=rc.fact_index(kind,target,receipt,scope,None)
        cap=rc.Capture(body.encode(),receipt['observed_endpoint'],receipt['finished_at'],
                       receipt['attempt_id'],target.origin)
    out=reproduce(bound,cap)
    require(digest(body)==digest(pinned),'archived observation not in the sealed receipt')
    return out


def read_host_log(profile,target,host,log):
    # Frozen source proof is independent of the carrier. A replay is never
    # accepted into the operational research ledger.
    if profile not in ('HOST-S/1','IOS-H/1'):
        raise rc.Problem('unknown',[dict(reason='UNSUPPORTED_VARIANT',path='/')])
    card=host['card']
    pdp=host['profile']
    proof=rc.attest(log,host['rows'],card['url'])
    from .host_catalog import exact
    require(exact(target['store'],card['package'],card['url']) and
            pdp['url']==card['url']==target['listing_url'] and
            pdp['package']==card['package']==target['package'] and
            target['listing_id']==target['store']+':'+card['package'] and
            pdp['version']==target['listing_version'] and
            pdp['name']==card['name'] and target['selector']==profile,'archive PDP conflict')
    if profile=='IOS-H/1':
        require(target['platform']=='ios' and target['store']=='apple.'+target['market'].lower(),
                'storefront mismatch')
    slot=log['attempt']
    grant=dict(target,task_id=slot,checkpoint_hash=digest(pdp),permit_hash=digest([slot,target]),
               page_no=target['page'],attempt_id=slot,observed_endpoint=proof['observed_locator'])
    bound=rc.Bound.bind(profile,grant,pdp['name'],log['reservation_start'],log['end'])
    # An ephemeral local carrier, entirely outside actual dispatch. All
    # identity and role constraints are read on the unmodified source rows.
    carrier=dict(task_id=slot,permit_sha256=grant['permit_hash'],checkpoint_sha256=digest(pdp),
                 status='ok',tool_calls=1,seconds=0,model_seconds=0,rows=host['rows'],
                 source_receipt=proof['source_receipt'])
    return reproduce(bound,rc.Capture(rc.pack(carrier),proof['observed_locator'],proof['recorded_at'],
                                      proof['source_receipt'],digest(pdp)))
