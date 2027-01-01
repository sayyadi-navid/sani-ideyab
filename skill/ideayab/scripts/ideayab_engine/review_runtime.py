"""Supervisor contract for serial review campaigns. No provider calls here.

A durable host_reserved head is deliberately *not* a dispatch token. Only the
fresh runner that made it may cross the send boundary once. A lost runner must
reconcile as unknown, never infer non-delivery from an absent response file.
"""
from collections import Counter
from datetime import timedelta
from math import ceil
from time import monotonic
from .execution import require
from .models import fingerprint as fp
from . import review_campaign as rc

VERSION = 'review-runtime/1'
HOST = 'isolated-browser/1'
RELEASE = 'visible_reservation_released'
BEFORE = ('expired_before_dispatch','control_changed','session_unverified','local_prepare_error')
AFTER = ('ui_error','response_unavailable','interrupted_unknown','source_restricted','observed')


def policy(b):
    return (rc.config(b) or {}).get('runtime')


def validate(c, tasks, provider):
    rule=c['runtime']
    require(type(rule) is dict and set(rule)-{'transit'}=={'policy','host','rebuild','ui_recovery','replan_expired',
            'projection_seconds','handoff_seconds'} and rule['policy']==VERSION, 'invalid runtime')
    ids={t['listing_id'] for t in tasks}
    h=rule['host']
    require(type(h) is dict and set(h)=={'adapter','slots','probe_sha256','checked_at','retained','queue_sha256'}
            and h['adapter']==HOST and type(h['slots']) is int and h['slots']>=c['session_limit']
            and type(h['retained']) is dict and h['retained'].keys()<=ids and
            all(isinstance(x,str) and len(x)==64 and all(i in '0123456789abcdef' for i in x)
                for x in [h['probe_sha256'],h['queue_sha256'],*h['retained'].values()]),
            'host capability or retained-window evidence missing')
    require(rc.instant(h['checked_at'])<rc.instant(c['expires_at']),'stale capability plan')
    for k in ('ui_recovery','replan_expired'):
        require(type(rule[k]) is bool,'explicit recovery switches required')
    for k in ('projection_seconds','handoff_seconds'):
        require(type(rule[k]) is int and 0<=rule[k]<=86400,'invalid timing allowance')
    require(not rule['ui_recovery'] or provider=='bazaar' and c['session_limit']>=2,
            'UI recovery needs a second independent healthy window')
    if 'transit' in rule:
        from . import review_transit
        review_transit.validate(rule,tasks,provider)
    ids2=rule['rebuild']
    require(type(ids2) is list and len(set(ids2))==len(ids2) and set(ids2)<=ids and
            (not ids2 or provider=='bazaar' and 'open' in c['actions']),
            'unapproved branch cohort')
    for t in tasks:
        if t['session']:
            require(h['retained'].get(t['listing_id'])==anchor(t),'retained tab was not inspected')
    require(len(h['retained'])<=c['session_limit'],'not enough retained session slots')
    require(set(h['retained'])=={t['listing_id'] for t in tasks if t['session']},'extraneous retention claim')


def anchor(t):
    return fp([t[k] for k in ('listing_id','target_url','target_profile_version','profile_attempt',
                            'session','prior_cursor','prior_sha256','visible_control')])


def forecast(cost, receipts, tasks, rule):
    # Store-provided totals and first windows never imply a finite upper bound.
    timings=sorted(max(0,r['runtime']['before_settle_seconds']-r['seconds'])+
                   r['runtime']['preparation_seconds'] for r in receipts if r.get('runtime')
                   and r['task']['provider']==tasks[0]['provider'] and r['status']=='ok')
    host=rule['handoff_seconds']
    if timings:
        host=max(host,ceil(timings[ceil(len(timings)*.9)-1]))
    n=sum(cost['estimated_actions'].values())
    cost=dict(cost,estimated_turns=n,measured_turn_samples=len(timings),
              projection_allowance=rule['projection_seconds'],host_allowance_per_turn=host,
              estimated_total_seconds=cost['estimated_active_action_seconds']+n*host+rule['projection_seconds'],
              excludes='unknown depth, external delays, unobserved follow-ups')
    return cost


def previous_ok(history,t):
    return next((r for r in reversed(list(history)) if r['status']=='ok' and
                 (r['attempt_id']==t['profile_attempt'] or r['task'].get('profile_attempt')==t['profile_attempt'])),None)


def recover_task(s, root, prior, stop, runtime, ticket):
    """Bind one approved reconstruction or one positively observed UI failure.
    No retry of a timeout, missing or unknown result, changed subject or denial.
    """
    from .public_walk import next_task
    if not runtime:
        return None
    lid=root['task']['listing_id']
    history=[r for r in s['receipts'] if r['task'].get('profile_attempt')==root['attempt_id']]
    if stop:
        if (lid not in runtime['rebuild'] or stop['reason']!='tab_lost' or
            any(r['task'].get('renewal',{}).get('kind')=='rebuild' for r in history) or
            prior.get('status')!='ok' or fp(prior)!=stop['prior_sha256']):
            return None
        kind='rebuild'
        proof=fp(stop)
    else:
        if (not runtime['ui_recovery'] or prior.get('runtime',{}).get('outcome')!='ui_error' or
            any(r['task'].get('renewal',{}).get('kind')=='ui_recovery' for r in history)):
            return None
        # Health must come from a different, subsequent, actually admitted public observation.
        health=next((r for r in reversed(s['receipts']) if r['task'].get('page_action') and
            r['task']['provider']==root['task']['provider'] and r['task']['listing_id']!=lid and
            r['status']=='ok' and not r.get('public_overflow') and
            rc.instant(prior['finished_at']) < rc.instant(r['started_at'])),None)
        if not health:return None
        stamp=s.get('inflight') and s['inflight']['started_at']
        if stamp and not 0<=(rc.instant(stamp)-rc.instant(health['finished_at'])).total_seconds()<=300:
            return None
        kind='ui_recovery'
        proof=fp([prior,health])
        prior=previous_ok(s['receipts'],prior['task'])
        if prior is root or not prior:return None
    if prior.get('public_overflow'):return None
    return next_task(root,prior,review_ticket=ticket,renewal=dict(kind=kind,proof=proof))


def released(s):
    """Unsent reservations never consume an action credit. Bound replanning per batch."""
    b=s['research110']['batches'][-1]
    events=[e for e in s['events'] if e.get('event')==RELEASE and e['batch']==b['batch_sha256']]
    denied={e['listing_id'] for e in events if e['reason']!='expired_before_dispatch'}
    limit=1 if (policy(b) or {}).get('replan_expired') else 0
    denied.update(k for k,v in Counter(e['listing_id'] for e in events).items() if v>limit)
    return denied


def check_receipt(row,b):
    if not policy(b):return
    t=row['task']
    renewal=t.get('renewal')
    if renewal:
        require((renewal['kind']=='rebuild' and t['listing_id'] in policy(b)['rebuild'] and
                 t['page_action']=='open' and not t['session']) or
                (renewal['kind']=='ui_recovery' and policy(b)['ui_recovery'] and t['page_action']!='open'),
                'unapproved session transition')
    if 'status' not in row:return
    from .review_candidates import validate
    validate(row)
    m=row.get('runtime')
    require(m and m['outcome'] in AFTER and m['permit']==fp(row['execution_permit']) and
            m['plan']==b['approval']['plan_sha256'],'missing dispatch evidence')
    if policy(b).get('transit') and m['dispatch_at']:
        require(m['probe']==policy(b)['host']['probe_sha256'] and
                fp((m.get('transport') or {}).get('host'))==policy(b)['transit']['host_sha256'],
                'transport host drift')
        from .system_browser import check_receipt
        check_receipt(row,m['transport'],policy(b)['transit'].get('public_ui'))
    if m['dispatch_at']:
        require(rc.instant(row['started_at'])<=rc.instant(m['dispatch_at'])<
                min(rc.deadline(b),rc.instant(row['started_at'])+timedelta(seconds=row['max_seconds'])),
                'dispatch outside authorized interval')
    if m['outcome']=='observed':
        require(m['dispatch_at'] and row['tool_calls_reported']==1,'observation without dispatch')
    if row['status']=='ok':
        require(m['dispatch_at']==row['page_payload']['action_timing']['dispatch_at']
                and m['outcome']=='observed','dispatch and capture disagree')
    if m['outcome']=='ui_error':
        require(row['status']=='unavailable' and m['dispatch_at'] and m['ui']['anchor']==anchor(t)
                and m['ui']['error'] and len(m['ui']['window_sha256'])==64,
                'invalid UI failure evidence')
    if row['status'] in ('blocked','interrupted_unknown'):
        require(m['outcome']==('source_restricted' if row['status']=='blocked' else 'interrupted_unknown'),
                'restriction or quarantine drift')


class Turn:
    """Process-local, single-use capability. The journal is the cross-process lock."""
    def __init__(self,task,digest,prepared,prep_seconds,probe):
        self.task=task;self.digest=digest;self.prepared=prepared
        self.prep_seconds=prep_seconds;self.probe=probe
        self.reserved=monotonic();self.sent=None;self.issued=None
        self.closed=False;self.evidence=None;self.stop=None;self.transport=None

    def issue(self,g,workspace):
        require(not self.issued and not self.closed and g['task']==self.task
                and g['campaign']['plan_sha256']==self.digest,'unprepared handoff')
        self.issued=fp(g)
        self.key=g['permit_sha256']
        self.workspace=workspace
        self.until=rc.instant(g['campaign']['deadline'])
        self.limit=monotonic()+(self.until-rc.utc()).total_seconds()

    def late(self):
        return rc.utc()>=self.until or monotonic()>=self.limit

    def invoke(self,g,call):
        """Lock through the one physical call so reconciliation cannot race a dispatch."""
        from .research110 import workspace_lock
        from . import secure_io
        from pathlib import Path
        import json
        require(not self.sent and not self.closed and self.issued==fp(g),'spent or stale turn')
        root=secure_io.checked(self.workspace)
        with workspace_lock(root):
            def read(path):
                return json.loads(secure_io.read_bytes(path))
            pointer=read(root/'checkpoints/current.json')
            require(fp({k:v for k,v in pointer.items() if k!='pointer_sha256'})==pointer['pointer_sha256'],
                    'journal pointer drift')
            view=read(root/'market-progress.json')
            require(all(pointer[k]==g['latest_checkpoint'][k] for k in ('chain_sha256','generation','state_sha256')) and
                    view['reservation_open'] and view['checkpoint_sha256']==g['checkpoint_sha256']
                    and not self.sent and not self.closed,'stale reservation')
            stamp=rc.utc()
            require(rc.instant(g['campaign']['host_ready_at'])<=stamp and not self.late(),'expired dispatch')
            self.sent=stamp.isoformat()
            return call()

    def outcome(self,record):
        require(not self.closed and self.key==fp(record['execution_permit']) and self.task==record['task'],
                'mismatched settlement')
        self.closed=True
        status=record['status']
        kind={'blocked':'source_restricted','interrupted_unknown':'interrupted_unknown',
              'unavailable':'ui_error' if self.evidence else 'response_unavailable'}.get(status,'observed')
        require(self.sent or status=='blocked','no confirmed dispatch')
        require(bool(self.sent)==bool(record['tool_calls_reported']),'invalid send count')
        return dict(outcome=kind,permit=self.key,plan=self.digest,probe=self.probe,
                    prepared_at=self.prepared,preparation_seconds=self.prep_seconds,
                    before_settle_seconds=monotonic()-self.reserved,
                    dispatch_at=self.sent,ui=self.evidence,transport=self.transport)

