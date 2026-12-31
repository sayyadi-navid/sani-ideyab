"""Schema-5 attempt authority. A retry is never an augmentation of a stage.

Immutable approval, one charge per durable reservation/outcome. Returned
retry tokens are retained and cannot be reissued in the same tranche; this
conservative choice never releases additional spending authority. Historical
schema-5 states predating this ledger are audit-only, not resumable.
"""
from collections import Counter
from copy import deepcopy
import math
from .models import fingerprint
from . import research_policy as rp

VERSION = 'retry-authority-1.10.2-v1'
EPS = 1e-7


def require(ok, message):
    if not ok:
        raise ValueError('retry authority: ' + message)


def number(x):
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


def attempt_id(s, task, number):
    return fingerprint({'research_id': s['research_id'], 'task': task['id'], 'attempt': number})


def approval_hash(batch):
    return batch['approval']['plan_sha256']


def batch_digest(batch):
    """The approval-time batch digest excludes mutable token lifecycle fields."""
    core = deepcopy({k: v for k, v in batch.items() if k != 'batch_sha256'})
    core['retry_slots'] = []
    core['retry_remaining'] = batch['limits']['retry_reserve']
    core['transfers'] = []
    return fingerprint(core)


def _rows(s, start=0, stop=None, inflight=True):
    out = list(s['receipts'][start:stop])
    if inflight and stop is None and s.get('inflight'):
        out.append(s['inflight'])
    return out


def _prior(s, task):
    return [r for r in s['receipts'] if r['task']['id'] == task['id']]


def _scheduled(prior, task):
    return (prior.get('task') == task and prior.get('attempt_number') == 1 and
            prior.get('failure_class') == 'transient' and
            prior.get('retry_decision') == 'scheduled' and
            prior.get('status') not in ('interrupted_unknown', 'blocked', 'access_blocked') and
            number(prior.get('retry_eligible_at')) and
            number(prior.get('backoff_seconds')) and 30 <= prior['backoff_seconds'] <= 300 and
            number(prior.get('elapsed_at_dispatch')) and number(prior.get('seconds')) and
            prior['retry_eligible_at'] + EPS >= prior['elapsed_at_dispatch'] + prior['seconds'] + prior['backoff_seconds'])


def _base(s, batch, task, n):
    return {'version': VERSION, 'batch_index': batch['index'],
            'batch_sha256': batch['batch_sha256'], 'approval_sha256': approval_hash(batch),
            'task_id': task['id'], 'task_sha256': fingerprint(task),
            'stage': task['stage'], 'provider': task['provider'],
            'attempt_number': n, 'attempt_id': attempt_id(s, task, n),
            'kind': 'base_first_attempt' if n == 1 else 'retry_reserve'}


def _retry(s, batch, task, previous):
    binding = {**_base(s, batch, task, 2),
               'previous_attempt_id': previous['attempt_id'],
               'previous_receipt_sha256': fingerprint(previous),
               'eligible_at': previous['retry_eligible_at']}
    return {**binding, 'slot_id': fingerprint(binding)}


def eligible(s, task, elapsed, *, ignore_cooldown=False):
    """Read-only permission for the attempt, not a reservation or dispatch."""
    if s.get('inflight') or not s['research110']['batches']:
        return False
    b = s['research110']['batches'][-1]; limits = b['limits']
    if limits['stages'].get(task['stage'], 0) <= 0 or limits['per_provider'].get(task['provider'], 0) <= 0:
        return False
    prior = _prior(s, task)
    ts = rp.task_state(s, task)
    if not prior:
        return (not ts and sum(r['task']['stage'] == task['stage'] and r['attempt_number'] == 1
                               for r in s['receipts'][b['start_receipt']:]) < limits['stages'][task['stage']])
    if len(prior) != 1 or not _scheduled(prior[0], task):
        return False
    if (ts.get('task') != task or ts.get('attempts') != 1 or ts.get('state') != 'cooldown' or
            ts.get('last_failure_class') != 'transient' or ts.get('eligible_at') != prior[0]['retry_eligible_at']):
        return False
    if not ignore_cooldown and elapsed + EPS < prior[0]['retry_eligible_at']:
        return False
    aid = attempt_id(s, task, 2)
    return (b['retry_remaining'] > 0 and not any(slot['attempt_id'] == aid for slot in b['retry_slots']))


def reserve(s, task):
    """Called in the same state transaction as rp.begin_attempt + inflight.

    No reserve is allocated while waiting for cooldown. All attempts have a
    binding; only an eligible second attempt can create a retry slot.
    """
    require(eligible(s, task, s['elapsed_seconds']), 'no exact attempt credit')
    require(rp.route_eligible(s, task, s['elapsed_seconds']) and task['provider'] not in
            s['blocked_providers'] + s['unavailable_providers'], 'route not eligible')
    b = s['research110']['batches'][-1]; prior = _prior(s, task)
    if not prior:
        return _base(s, b, task, 1)
    token = _retry(s, b, task, prior[0])
    b['retry_slots'].append({**token, 'status': 'reserved'})
    b['retry_remaining'] -= 1
    s['research18']['retry_reserve_remaining'] = b['retry_remaining']
    return token


def finish(s, record, *, returned=False):
    """Idempotent consumption or known non-dispatch return; unknown is consumed."""
    binding = record['budget_authority']
    if binding['kind'] != 'retry_reserve':
        return
    b = s['research110']['batches'][binding['batch_index']]
    found = [slot for slot in b['retry_slots'] if slot['slot_id'] == binding['slot_id']]
    require(len(found) == 1 and {k:v for k,v in found[0].items() if k != 'status'} == binding,
            'reservation/token mismatch')
    slot = found[0]; status = 'returned' if returned else 'consumed'
    require(slot['status'] in ('reserved', status), 'invalid retry lifecycle transition')
    slot['status'] = status


def validate(s):
    """Reconcile every charged attempt, including inflight and unknown, with
    immutable approval and token. Called before dispatch, on reserve/commit,
    and upon load. No trust in mutable aggregate counters.
    """
    batches = s['research110']['batches']; seen = {}; seen_ids = set()
    require(s['plan'].get('retry_authority_version') == VERSION,
            'legacy checkpoint is archive-only; use market-audit-authority, never resume')
    if not batches:
        require(not s['receipts'] and not s.get('inflight'), 'attempt without tranche')
        return
    require(batches[0]['start_receipt'] == 0, 'unassigned receipt prefix')
    starts = [b['start_receipt'] for b in batches]
    require(all(type(v) is int and 0 <= v <= len(s['receipts']) for v in starts) and
            starts == sorted(starts), 'invalid tranche receipt boundaries')
    require(s['research18']['retry_reserve_remaining'] == batches[-1]['retry_remaining'], 'active retry remaining mirror drift')
    prior_starts = {'start_seconds': 0, 'start_wall_seconds': 0, 'start_model_seconds': 0, 'start_records': 0}
    for i, b in enumerate(batches):
        for start_key, actual_key in (('start_seconds','elapsed_seconds'),('start_wall_seconds','wall_seconds'),('start_model_seconds','model_seconds'),('start_records','raw_rows')):
            actual = len(s['raw_rows']) if actual_key == 'raw_rows' else s[actual_key]
            require(number(b[start_key]) and number(actual) and prior_starts[start_key] <= b[start_key] <= actual + EPS, 'invalid tranche counter boundary')
            prior_starts[start_key] = b[start_key]
        l = b['limits']; slots = b.get('retry_slots')
        require(b.get('retry_authority_version') == VERSION and isinstance(slots, list), 'missing tranche ledger')
        require(b.get('batch_sha256') == batch_digest(b), 'tranche identity drift')
        require(b.get('transfers') == [], 'retry-to-stage transfers forbidden')
        require(type(b['retry_remaining']) is int and 0 <= b['retry_remaining'] and
                b['retry_remaining'] + len(slots) == l['retry_reserve'], 'retry slot conservation')
        end = starts[i+1] if i+1 < len(batches) else None
        rows = _rows(s, starts[i], end, inflight=i+1 == len(batches))
        require(len(rows) <= l['requests'], 'request cap exceeded')
        first = Counter(); provider = Counter(); consumed = set(); reserved = set()
        by_slot = {}; slot_attempts = set()
        for slot in slots:
            require(slot.get('slot_id') not in by_slot and slot.get('attempt_id') not in slot_attempts and
                    slot.get('status') in ('reserved', 'consumed', 'returned'), 'duplicate or invalid retry slot')
            by_slot[slot['slot_id']] = slot; slot_attempts.add(slot['attempt_id'])
        for row_index, row in enumerate(rows):
            t = row['task']; n = row.get('attempt_number'); aid = row.get('attempt_id')
            require(type(n) is int and n in (1, 2) and aid == attempt_id(s, t, n) and aid not in seen_ids,
                    'invalid or duplicate attempt id')
            require(t['id'] == fingerprint({k:v for k,v in t.items() if k != 'id'})[:32], 'task identity drift')
            require(t['stage'] in l['stages'] and t['provider'] in l['per_provider'] and l['stages'][t['stage']] > 0,
                    'stage/provider outside tranche authority')
            provider[t['provider']] += 1
            before = seen.get(t['id']); expected = _base(s, b, t, n)
            if n == 1:
                require(before is None, 'duplicate first attempt')
                first[t['stage']] += 1
            else:
                require(before is not None and _scheduled(before, t), 'retry lacks exact prior transient receipt')
                expected = _retry(s, b, t, before)
                require(number(row.get('elapsed_at_dispatch')) and row['elapsed_at_dispatch'] + EPS >= expected['eligible_at'], 'retry before cooldown')
                token = by_slot.get(expected['slot_id'])
                require(token and {k:v for k,v in token.items() if k != 'status'} == expected, 'retry token not bound to this attempt')
                if row is s.get('inflight'):
                    require(token['status'] == 'reserved', 'inflight token not reserved'); reserved.add(token['slot_id'])
                else:
                    require(token['status'] == 'consumed', 'committed token not consumed'); consumed.add(token['slot_id'])
            require(row.get('budget_authority') == expected, 'attempt approval binding mismatch')
            # Keep the actual conservative counters and observed lower bounds.
            # A native indivisible response or timeout can overrun time/raw
            # volume after dispatch, but never authorizes another dispatch.
            if t.get('page_action'):
                from .review_limits import check_entry
                check_entry(row,b)
            timing = row.get('timing_reservation') or {}
            require(t.get('page_action') or 'visible_limit' not in timing,'wrong resource class')
            rem = timing.get('remaining_at_reservation') or {}
            require(number(rem.get('seconds')) and rem['seconds'] >= s['research18']['policy']['min_timeout'] and
                    number(rem.get('wall_seconds')) and rem['wall_seconds'] >= s['research18']['policy']['min_timeout'] and
                    number(rem.get('records')) and rem['records'] > 0, 'missing/exhausted time or record reservation')
            charge = timing.get('charged_before') or {}
            for key, start_key, charge_key in (('seconds','start_seconds','engine_seconds'),('wall_seconds','start_wall_seconds','active_wall_seconds'),('model_seconds','start_model_seconds','model_seconds')):
                value = charge.get(charge_key)
                require(number(value) and value + EPS >= b[start_key] and number(rem.get(key)) and
                        abs(rem[key]-max(0,l[key]-(value-b[start_key]))) <= EPS, 'time reservation/cap drift')
            require(rem.get('requests') == l['requests']-row_index and
                    rem.get('per_provider',{}).get(t['provider']) == l['per_provider'][t['provider']]-provider[t['provider']]+1 and
                    rem.get('stages',{}).get(t['stage']) == l['stages'][t['stage']]-first[t['stage']]+int(n==1) and
                    0 < rem['records'] <= l['records'], 'reservation count/record cap drift')
            require(number(row.get('elapsed_at_dispatch')) and abs(row['elapsed_at_dispatch']-charge['engine_seconds'])<=EPS,
                    'dispatch time reservation drift')
            seen[t['id']] = row; seen_ids.add(aid)
        require(all(n <= l['stages'][k] for k,n in first.items()), 'base first-attempt stage cap exceeded')
        require(all(n <= l['per_provider'][k] for k,n in provider.items()), 'provider cap exceeded')
        require(consumed == {x['slot_id'] for x in slots if x['status'] == 'consumed'} and
                reserved == {x['slot_id'] for x in slots if x['status'] == 'reserved'}, 'orphan retry reservation or consumption')
        returned = {x['slot_id'] for x in slots if x['status'] == 'returned'}
        released = {e.get('retry_slot_id') for e in s.get('events', []) if e.get('event') == 'known_not_dispatched_reservation_released'}
        require(returned <= released, 'return without known non-dispatch evidence')
        # Returned token fields must still bind the eligible failed attempt and
        # batch, even though no charged second attempt was dispatched.
        for slot in slots:
            if slot['status'] != 'returned': continue
            prior = next((r for r in s['receipts'][:end] if r.get('attempt_id') == slot.get('previous_attempt_id')), None)
            require(prior and _scheduled(prior, prior['task']) and
                    {k:v for k,v in slot.items() if k!='status'} == _retry(s,b,prior['task'],prior), 'returned token identity drift')
    for tid, last in seen.items():
        ts = s['research18']['tasks'].get(tid)
        require(ts and ts.get('task') == last['task'] and ts.get('attempts') == last['attempt_number'], 'task/attempt ledger drift')
        if last.get('status') == 'interrupted_unknown':
            require(ts.get('state') == 'exhausted', 'unknown task became retryable')


def ledger(s):
    """Full deterministic projection of the durable ledger; not a new approval."""
    validate(s)
    result=[]; batches=s['research110']['batches']
    for i,b in enumerate(batches):
        end=batches[i+1]['start_receipt'] if i+1<len(batches) else None
        rows=_rows(s,b['start_receipt'],end,inflight=end is None)
        first=Counter(r['task']['stage'] for r in rows if r['attempt_number']==1)
        retry=Counter(r['task']['stage'] for r in rows if r['attempt_number']>1)
        provider=Counter(r['task']['provider'] for r in rows)
        statuses=Counter(x['status'] for x in b['retry_slots'])
        result.append({'batch_index':i,'batch_sha256':b['batch_sha256'],'approval_sha256':approval_hash(b),
                       'limits':deepcopy(b['limits']),'first_attempts':sum(first.values()),'first_attempts_by_stage':dict(first),
                       'retry_attempts':sum(retry.values()),'retry_attempts_by_stage':dict(retry),
                       'per_provider':dict(provider),'charged_entries':len(rows),'unknown_outcomes':sum(r.get('status')=='interrupted_unknown' for r in rows),
                       'outstanding_retry_reservations':statuses['reserved'],'consumed_retry_slots':statuses['consumed'],
                       'returned_retry_slots':statuses['returned'],'unallocated_retry_slots':b['retry_remaining'],
                       'returned_reusable_in_tranche':False,'slots':deepcopy(b['retry_slots'])})
    obj={'schema_version':VERSION,'status':'valid','batches':result,'first_attempts':sum(x['first_attempts'] for x in result),
         'retry_attempts':sum(x['retry_attempts'] for x in result),'charged_entries':sum(x['charged_entries'] for x in result),
         'unknown_outcomes':sum(x['unknown_outcomes'] for x in result),'implementation_authorized':False}
    return {**obj,'ledger_sha256':fingerprint(obj)}


def audit_snapshot(s):
    """Read-only postmortem. Never upgrades old state or grants dispatch."""
    require(isinstance(s,dict) and s.get('schema_version')=='market-research-1.10-v1' and
            s.get('state_sha256')==fingerprint({k:v for k,v in s.items() if k!='state_sha256'}), 'archive seal mismatch')
    rows=_rows(s); batches=s['research110']['batches']; violations=[]; duplicate=[]; first_bad=None; reports=[]
    for i,b in enumerate(batches):
        start=b['start_receipt']; end=batches[i+1]['start_receipt'] if i+1<len(batches) else len(rows); counts=Counter(); provider=Counter(); retry=0
        for index,row in enumerate(rows[start:end],start):
            t=row['task']; n=row.get('attempt_number',1); provider[t['provider']]+=1
            if n==1:
                counts[t['stage']]+=1
                if counts[t['stage']]>b['limits']['stages'].get(t['stage'],0):
                    violations.append({'index_zero_based':index,'batch_index':i,'stage':t['stage'],'provider':t['provider'],'task_id':t['id'],'attempt_id':row.get('attempt_id'),'base_limit':b['limits']['stages'].get(t['stage'],0),'reason':'overstage_first_attempt'})
                    if first_bad is None:first_bad=index
            else:retry+=1
            if retry>b['limits']['retry_reserve'] or index-start+1>b['limits']['requests'] or provider[t['provider']]>b['limits']['per_provider'].get(t['provider'],0):
                violations.append({'index_zero_based':index,'batch_index':i,'attempt_id':row.get('attempt_id'),'reason':'retry_total_or_provider_cap_exceeded'})
                if first_bad is None:first_bad=index
        duplicate.extend({'batch_index':i,'task_id':k,'allocations':v} for k,v in Counter(t.get('task_id') for t in b.get('transfers',[])).items() if v>1)
        reports.append({'index':i,'base_stage_limits':deepcopy(b['limits']['stages']),'first_attempts_by_stage':dict(counts),'retry_attempts':retry,'retry_reserve':b['limits']['retry_reserve'],'historical_transfers':deepcopy(b.get('transfers',[]))})
    p= len(rows) if first_bad is None else first_bad
    prefix=rows[:p]
    status='legacy_archive_only' if s['plan'].get('retry_authority_version')!=VERSION else 'current_read_only_audit'
    reason=None
    try: validate(s)
    except (ValueError, KeyError, TypeError) as exc:reason=str(exc)
    obj={'schema_version':VERSION,'checkpoint_sha256':s['state_sha256'],'status':status,
         'authority_reconciliation_error':reason,'historical_full_run_accepted':False,'dispatch_permitted':False,'network_calls':0,
         'batches':reports,'attempt_count':len(rows),'completed_outcomes':sum(r.get('status')!='interrupted_unknown' for r in s['receipts']),
         'unknown_outcomes':sum(r.get('status')=='interrupted_unknown' for r in rows)+int(bool(s.get('inflight'))),
         'overstage_first_attempt_count':sum(x['reason']=='overstage_first_attempt' for x in violations),'violations':violations,'duplicate_allocations':duplicate,
         'prefix_before_first_stage_or_total_violation':{'attempt_count':p,'completed_outcomes':sum(r.get('status')!='interrupted_unknown' for r in prefix),'stage_counts':dict(Counter(r['task']['stage'] for r in prefix)),'receipts_sha256':fingerprint(prefix)},
         'raw_evidence_sha256':fingerprint(s['raw_rows']),'archive_preserved':True,'resume_authorized':False}
    return {**obj,'audit_sha256':fingerprint(obj)}


def legacy_receipt_overrun(receipt):
    batch = receipt.get('active_batch') or {}
    if receipt.get('schema_version')!='market-research-1.10-v1' or receipt.get('retry_authority') or batch.get('index')!=0:
        return None
    rows=receipt.get('receipts'); limits=batch.get('limits')
    if not isinstance(rows,list) or not isinstance(limits,dict): return None
    first=Counter(r['task']['stage'] for r in rows if r.get('attempt_number',1)==1)
    over={k:n-limits['stages'].get(k,0) for k,n in first.items() if n>limits['stages'].get(k,0)}
    return {'status':'archive_only_authority_violation','overstage_first_attempts':over,'historical_full_run_accepted':False,'resume_authorized':False} if over else None
