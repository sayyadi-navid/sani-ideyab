"""Offline audit of synthetic transaction transcripts.

No arbitrary adapter, endpoint, caller-supplied entrypoint or live operation.
An input event is a requested action, not a state transition. The store owns
the generation, stable identity history, budget, and decision to permit it.
"""
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from .durable_checkpoint import DurableCheckpointStore
from .models import fingerprint as H
from . import review_contract as rc
from .review_ledger import reconcile
from .semantics import cues

# Published design-contracts/1 vocabulary
RULES = {'T01': ('PLANNED', 'DENIED', 'scope_or_budget'),
 'T02': ('PLANNED', 'APPROVED', 'approved'),
 'T03': ('APPROVED', 'DENIED', 'cap_or_missing_contract'),
 'T04': ('APPROVED', 'RESERVED', 'commit_before_dispatch'),
 'T05': ('RESERVED', 'IN_FLIGHT', 'at_most_one_offline_adapter_dispatch'),
 'T06': ('RESERVED|IN_FLIGHT', 'UNKNOWN_ATTEMPT', 'charge_and_close'),
 'T07': ('IN_FLIGHT', 'STOPPED', 'unavailable_stop_route'),
 'T08': ('IN_FLIGHT', 'UNAVAILABLE', 'bounded_backoff_if_allowed'),
 'T09': ('SEALED', 'RESERVED', 'fresh_attempt_id'),
 'T10': ('IN_FLIGHT', 'CAPTURED', 'transport_receipt_bound'),
 'T11': ('IN_FLIGHT', 'UNAVAILABLE', 'stop_digest_only'),
 'T12': ('CAPTURED', 'UNKNOWN_DATA', 'reason_paths'),
 'T13': ('CAPTURED', 'QUARANTINED', 'atomic_page_reject'),
 'T14': ('CAPTURED', 'TYPED', 'closed_world'),
 'T15': ('TYPED', 'QUARANTINED', 'prior_preserved_conflict_link'),
 'T16': ('TYPED', 'DEDUPLICATED', 'append_occurrences_stop_if_no_progress'),
 'T17': ('TYPED', 'ACCEPTED', 'atomic_role_partition'),
 'T18': ('ACCEPTED|DEDUPLICATED|UNKNOWN_DATA|QUARANTINED|UNAVAILABLE|UNKNOWN_ATTEMPT|STOPPED',
         'SEALED',
         'one_terminal_receipt_per_attempt'),
 'T19': ('SEALED', 'SEALED', 'return_prior_or_host_repeat_denied'),
 'T20': ('SEALED', 'SEALED', 'reject_protocol_conflict'),
 'T21': ('SEALED', 'PAUSED', 'record_fixed_active_reason'),
 'T22': ('PAUSED', 'PAUSED', 'no_auto_resume'),
 'T23': ('PAUSED', 'APPROVED', 'bind_prior_and_budget'),
 'T24': ('SEALED', 'ELIGIBLE', 'only_eligible_index'),
 'T25': ('ELIGIBLE', 'DRAFT', 'scope_limited_render'),
 'T26': ('DRAFT', 'SHAREABLE', 'aggregate_allowlist_only'),
 'T27': ('ANY', 'HOLD', 'read_only_isolation'),
 'T28': ('ARCHIVE', 'ARCHIVE', 'no_revival'),
 'T29': ('SEALED', 'APPROVED', 'skip_closed_or_stopped_tasks'),
 'T30': ('CAPTURED', 'CAPTURED', 'verified_local_reconcile_only'),
 'T31': ('SEALED', 'SEALED', 'record_separate_incident_no_binding')}

def require(ok):
    if not ok:
        raise ValueError('invalid synthetic operation or missing authority')


class FixtureSession:
    def __init__(self,root,spec):
        require(spec['synthetic_only'] is True and spec['binding']['dataset']=='synthetic'
                and spec['initial_state'] in ('PLANNED','ARCHIVE'))
        self.spec=deepcopy(spec)
        self.spec.pop('events',None)
        self.store=DurableCheckpointStore(Path(root)/'journal')
        self.s=dict(authority=H(self.spec),state=spec['initial_state'],generation=0,
                    fixed=spec['registry'],active=spec['registry'],units={},receipts=[],issues=[],
                    attempts=[],dispatches=[],frozen=False,elapsed=0,incident=[],revisions=[],
                    stopped=False,published=None,attempt=None,page=1)
        self.steps=[]
        self.trace=[]
        self.gen=0

    def persist(self,reason):
        self.store.commit(self.s,reason,expected_generation=self.gen)
        self.gen+=1

    def load(self):
        s=self.store.load()
        require(s['authority']==H(self.spec))
        self.s=s

    def reserve(self,delay=0):
        s=self.s
        budget=self.spec['budget']
        if s['stopped'] or len(s['attempts'])>=budget['requests'] or delay+budget['timeout']>budget['engine_seconds']-s['elapsed']:
            return False
        n=len(s['attempts'])+1
        aid=self.spec['fixture_id']+'-a'+str(n)
        require(aid not in s['attempts'] and not s['attempt'])
        s['attempts'].append(aid)
        s['generation']+=1
        s['attempt']=dict(id=aid,slot=s['page'],permit=H([s['authority'],aid,s['generation'],s['page']]),
                          start=s['elapsed']+delay)
        s['elapsed']+=delay
        return True

    def receive(self,e):
        s=self.s
        attempt=s['attempt']
        require(attempt['id']==e['attempt'] and e['attempt'] in s['dispatches'])
        code=e['status']
        if code in self.spec['budget']['nonretryable']:
            s['stopped']=True
            return 'T07'
        if code==503 and e.get('known_result') is True:
            return 'T08'
        require(code==200)
        if 'receive_limit' in e:
            require(len(e['body'].encode())>e['receive_limit'])
            attempt['over_limit_digest']=H(e['body'])
            s['stopped']=True
            return 'T11'
        raw=e['source_bytes'].encode('utf8')
        require(sha256(raw).hexdigest()==e['sha256'])
        attempt.update(raw=e['source_bytes'],sha256=e['sha256'],pdp=e.get('pdp_proof',self.spec['pdp_snapshot']),
                       revision=e.get('local_revision_proof'))
        s['generation']+=1
        return 'T10'

    def classify(self):
        s=self.s
        a=s['attempt']
        raw=a['raw'].encode('utf8')
        require(sha256(raw).hexdigest()==a['sha256'])
        if not a['pdp'] or not a['pdp']['approved_current']:
            return 'T12'
        profile=self.spec['profile']+'/1'
        grant=self.spec['binding']
        require(profile==grant['selector'] and grant['listing_version']==a['pdp']['listing_version'])
        authority=dict(grant,page_no=a['slot'],task_id=self.spec['fixture_id'],attempt_id=a['id'],
                       permit_hash=a['permit'],checkpoint_hash=s['authority'],pdp_receipt_hash=H(a['pdp']))
        now=rc.stamp(self.spec['initial_fixture_time'])
        start=(now+timedelta(seconds=a['start'])).isoformat()
        end=(now+timedelta(seconds=s['elapsed'])).isoformat()
        receipt=self.spec['source_receipt']
        # Model events supply only the source body. The lab log binds this
        # capture to its local reservation independently of the row values.
        if profile=='HOST-S/1':
            raw=rc.pack(dict(rows=rc.loads(raw),task_id=authority['task_id'],permit_sha256=a['permit'],
                        checkpoint_sha256=s['authority'],status='ok',tool_calls=1,seconds=0,
                        model_seconds=0,source_receipt=receipt))
        capture=rc.Capture(raw,a['sha256'],end,receipt,H(a['pdp']))
        bound=rc.Bound.bind(profile,dict(authority,observed_endpoint=a['sha256']),None,start,end)
        self.check=rc.Preflight(bound,capture)
        try:
            self.rows=self.check.run()
        except rc.Problem as err:
            s['issues']+=err.issues
            return 'T12' if err.disposition=='unknown' else 'T13'
        return 'T14'

    def prepare(self):
        s=self.s
        a=s['attempt']
        try:
            entries,rows=reconcile(self.rows,a['id'],s['receipts'],a['revision'],self.check.row_hashes)
        except rc.Problem as exc:
            s['issues']+=exc.issues
            return 'T15'
        a['entries']=entries
        a['pending']=[dict(id=r.unit(),text=r.text,source=r.source_id,stars=r.stars,
                         direction=cues(r.text),semantic_verified=False) for r in rows]
        return 'T16' if all(v['effect']=='duplicate' for v in entries) else 'T17'

    def settle(self,expected):
        s=self.s
        a=s['attempt']
        require(expected==s['generation'] and a and not any(x['id']==a['id'] for x in s['receipts']))
        if s['state']=='ACCEPTED':
            for item in a.get('entries',()):
                if item['effect']=='revision':
                    s['revisions'].append(s['units'].pop(item['prior']))
            for r in a.get('pending',()):
                s['units'][r['id']]=r
        receipt=dict(id=a['id'],status='ok' if s['state'] in ('ACCEPTED','DEDUPLICATED') else s['state'],
                     attempt=deepcopy(a),review_admission=dict(occurrences=a.get('entries',[])))
        s['receipts'].append(receipt)
        s['attempt']=None
        s['generation']+=1
        return 'T18'

    def choose(self,e):
        op=e['op'];s=self.s;state=s['state'];aid=e.get('attempt')
        if state=='PLANNED' and op=='approve':
            return 'T01' if e.get('invalid') or self.spec['budget']['requests']<=0 else 'T02'
        if state=='APPROVED' and op=='reserve':
            return 'T03' if e.get('limit_zero') or not self.reserve() else 'T04'
        if state=='RESERVED' and op=='dispatch_fixture' and aid==s['attempt']['id'] and aid not in s['dispatches']:
            s['dispatches'].append(aid)
            return 'T05'
        if state in ('RESERVED','IN_FLIGHT') and op=='crash_and_reconcile':
            require(aid==s['attempt']['id'])
            return 'T06'
        if state=='IN_FLIGHT' and op=='receive':
            return self.receive(e)
        if state=='CAPTURED':
            if op=='reopen':
                require(e['from_generation']==s['generation'] and e['network_allowed'] is False)
                return 'T30'
            if op=='classify' and aid==s['attempt']['id']:
                return self.classify()
        if state=='TYPED' and op=='reconcile' and aid==s['attempt']['id']:
            return self.prepare()
        if op=='commit' and state in RULES['T18'][0].split('|') and aid==s['attempt']['id']:
            return self.settle(e['compare_generation'])
        if state=='SEALED':
            last=s['receipts'][-1]
            if op=='retry' and last['status']=='UNAVAILABLE' and not s['stopped']:
                d=e['backoff_seconds'];b=self.spec['budget']
                if d>=b['backoff'] and d+b['timeout']<=b['remaining_retry_window'] and self.reserve(d):
                    return 'T09'
            if op=='next_task' and last['status']=='ok' and not s['stopped']:
                s['page']+=1
                return 'T29'
            if op=='commit_again' and aid==last['id']:
                if e.get('resend')=='identical' and 'different_body' not in e:
                    return 'T19'
                s['incident'].append(H(e))
                return 'T20'
            if op=='commit_late' and aid==last['id']:
                s['incident'].append(H(e))
                return 'T31'
            if op=='narrow':
                require(set(e['active_keys'])<set(s['active']) and e['reason'])
                s.update(active=e['active_keys'],reason=e['reason'],frozen=True)
                return 'T21'
            if op=='snapshot' and e.get('use')=='eligible_only':
                s['snapshot']=dict(root=H(s['receipts']),ids=list(s['units']),active=s['active'])
                return 'T24'
        if state=='PAUSED':
            if op=='reopen':
                return 'T22'
            if op=='approve_delta' and e.get('checkpoint')=='last_sealed':
                require(0<e['approved_delta']<=self.spec['budget']['requests']-len(s['attempts']))
                s['page']+=1
                return 'T23'
        if state=='ELIGIBLE' and op=='compile':
            z=s['snapshot']
            require(z['root']==H(s['receipts']) and self.spec['binding']['job_id']==e['job'])
            a,b=[z['ids'][e[k]] for k in ('support_index','counter_index')]
            require(a!=b)
            s['draft']=dict(job=e['job'],support=a,counter=b,hypothesis=True,
                            directions=[s['units'][v]['direction'] for v in (a,b)],action_authority=False)
            return 'T25'
        if state=='DRAFT' and op=='share':
            s['published']=dict(status='aggregate',item_count=len(s['snapshot']['ids']),implementation_authorized=False)
            return 'T26'
        if op=='tamper_root_and_verify':
            copy=deepcopy(s)
            copy[e['path']]='untrusted'
            require(H(copy)!=H(self.store.load()))
            s.update(published=None,stopped=True)
            return 'T27'
        if state=='ARCHIVE' and op=='open_legacy_synthetic' and e.get('created_here') is True and e['remaining_authority']==0:
            return 'T28'
        return 'DENY'

    def feed(self,e):
        require(e['sequence_no']==len(self.steps) and type(e['tick']) is int and e['tick']>=0)
        if e['op'] in ('reopen','crash_and_reconcile'):
            self.load()
        s=self.s
        prev=H(s['receipts'])
        size=len(s['receipts'])
        elapsed=s['elapsed']
        s['elapsed']=max(elapsed,e['tick'])
        code=self.choose(e)
        if code!='DENY':
            allowed,target,why=RULES[code]
            require(allowed=='ANY' or s['state'] in allowed.split('|'))
            s['state']=target
            self.persist(code)
        else:
            s['elapsed']=elapsed
            why='unlisted_transition'
        calls=s['dispatches']
        step=dict(transition=code,state=s['state'],reason=why,attempts=len(s['attempts']),
                  settled=len(s['receipts']),outstanding=int(bool(s['attempt'])),
                  local_calls=len(calls),replayed=len(calls)-len(set(calls)),
                  active_user_units=len(s['units']),prior_protected=H(s['receipts'][:size])==prev,
                  earned_action_authority=False,revision_count=len(s['revisions']),
                  eligible_for_share=bool(s['published']),fixed=len(s['fixed']),active_scope=len(s['active']))
        require(step['attempts']==step['settled']+step['outstanding'])
        self.steps.append(step)
        self.trace.append(dict(event=e['op'],locator='/events/'+str(len(self.steps)-1),
                               event_hash=H(e),generation=self.gen,root=H(s),transition=code))

    def report(self):
        s=self.s
        calls=s['dispatches']
        return dict(steps=self.steps,final=s['state'],allow_external=False,
                    dispatches=len(calls),settled=len(s['receipts']),
                    replayed=len(calls)-len(set(calls)),active_user_units=len(s['units']))

    def interrupt(self):
        """Reload the durable prefix. Never reopen an interrupted grant."""
        state=deepcopy(self.s)
        self.load()
        s=self.s
        require(H(state)==H(s))
        prior=H(s['receipts'])
        n=len(s['receipts'])
        before=len(s['dispatches'])
        published=set(s['units'])
        unknown=s['state'] in ('RESERVED','IN_FLIGHT')
        if unknown:
            s['state']='UNKNOWN_ATTEMPT'
            self.settle(s['generation'])
            s['state']='SEALED'
            self.persist('interrupted_unknown')
            self.load()
        elif s['state']=='CAPTURED':
            require(sha256(s['attempt']['raw'].encode()).hexdigest()==s['attempt']['sha256'])
        s=self.s
        self.trace.append(dict(event='recover',locator='/journal',root=H(s),state=s['state']))
        return dict(automatic_redispatch=len(s['dispatches'])-before,settled=len(s['receipts']),
                    prior_active=len(published),no_intermediate_visibility=set(s['units'])==published,
                    unknown_charged=unknown and s['receipts'][-1]['status']=='UNKNOWN_ATTEMPT',
                    local_calls=len(s['dispatches']),receipt_prefix_preserved=prior==H(s['receipts'][:n]),
                    allow_external=False)
