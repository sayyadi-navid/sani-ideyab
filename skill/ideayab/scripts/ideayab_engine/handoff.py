"""Single-writer host evidence handoff. Never fetch or interpret page instructions."""
import json
import re
import secrets
import time
from datetime import timedelta
from . import review_campaign as rc, public_frame as frame, resource_meter as meter, secure_io
from . import staged_budget as sb, portable
from .execution import require
from .models import fingerprint as fp, canonical_json

VERSION = 'host-evidence-handoff/2'
SIGNALS = (*portable.NEEDED, 'visible_control', 'stable_pair', 'byte_limit', 'row_limit', 'stop', 'single_use', 'wire_limit', 'bounded_requests')
URL = 'https://www.w3.org/WAI/ARIA/apg/patterns/accordion/examples/accordion/'
CONTROL = 'accordion2id'

def valid_id(s):
    return isinstance(s,str) and re.fullmatch('[a-zA-Z0-9_:.@-]{1,128}',s)

def validate(sel, tasks):
    c=sel['review_campaign']
    h=c['handoff']
    require('runtime' not in c and type(h) is dict and
            set(h)=={'schema','queue','host','checked','proof','signals','sessions'} and
            h['schema']==VERSION and valid_id(h['host']) and h['queue']==sel['queue_sha256'] and
            re.fullmatch('[a-f0-9]{64}',h['proof']) and
            set(h['signals'])==set(SIGNALS) and all(v==portable.YES for v in h['signals'].values()),
            'HOLD: capability or reviewed scope not proven')
    tabs=h['sessions']
    require(isinstance(tabs,dict) and set(tabs)=={t['listing_id'] for t in tasks} and
            all(valid_id(k) for k in tabs.values()) and len(set(tabs.values()))==len(tasks)==c['session_limit']
            and all(not t['session'] or tabs[t['listing_id']]==t['session'] for t in tasks),
            'HOLD: a distinct verified slot per scoped listing is required')
    require(0<(rc.instant(c['expires_at'])-rc.instant(h['checked'])).total_seconds()<=3600,
            'probe lifetime exceeds one hour')

def policy(b):
    return (rc.config(b) or {}).get('handoff')

def ready(s,b,t,expected):
    h=policy(b)
    require(expected and t.get('page_action') and t['listing_id'] in h['sessions'] and
            rc.instant(h['checked'])<=rc.utc()<rc.deadline(b) and
            (not t['session'] or t['session']==h['sessions'][t['listing_id']]) and
            t['provider'] not in s['blocked_providers'], 'HOLD: session, access or time changed')

def bind(raw):
    return dict(raw,command_sha256=fp(raw))

def command(s):
    b=s['research110']['batches'][-1]
    h=policy(b)
    r=s['inflight']
    t=r['task']
    sel=b['approval']['plan']['selection']
    lid=t['listing_id']
    before=rc.handoff(s,r)['campaign']
    previous=before['previous_observation']
    prior=previous[1] if previous else before['previous_dom_sha256']
    require(t['page_action']=='open' or (prior and t['session']==h['sessions'][lid]),
            'no continuous evidence')
    return bind(dict(schema=VERSION,host=h['host'],probe=fp(h),proof=h['proof'],plan=before['plan_sha256'],
        checkpoint=sb.state_hash(s),attempt=r['attempt_id'],task=t['id'],permit=fp(r['execution_permit']),
        source=t['provider'],subject=lid,version=t['target_profile_version'],
        role=sel['review_set']['pages'][lid]['role'],session=h['sessions'][lid],url=t['target_url'],
        previous=prior,prior_receipt=t['prior_sha256'],action=t['page_action'],
        control=None if t['page_action']=='open' else t['visible_control'],
        started=r['started_at'],deadline=before['deadline'],budget=dict(calls=1,retry=0,wire_requests=1,
        seconds=r['max_seconds'],wall_seconds=r['max_wall_seconds'],records=r['max_records'],
        bytes=meter.ceiling(r),resources=meter.reservation(r))))

def witness(c):
    return {k:c[k] for k in ('command_sha256','session','url','control','previous','role','version','host')}

def pair(c,x,now):
    """Control boundary shared by public diagnostic and market. No untrusted instructions."""
    require(set(x)=={'witness','dispatch','reads','status'} and fp(x['witness'])==fp(witness(c))
            and x['status']=='ok' and type(x['reads']) is list and len(x['reads'])==2,
            'unbound evidence or missing pair')
    a,b=x['reads']
    require(all(type(v) is dict and set(v)=={'at','digest'} for v in (a,b))
            and a['digest']==b['digest'] and re.fullmatch('[a-f0-9]{64}',a['digest']),
            'unstable evidence')
    require(all(type(t) is type(now) for t in (x['dispatch'],a['at'],b['at'])) and
            c['started']<=x['dispatch']<=a['at']<b['at']<=now<=c['deadline'],
            'late or unordered observation')
    return b['digest']

def admit(s,body,root):
    r=s['inflight']
    c=command(s)
    t=r['task']
    denied=body.get('status')=='blocked' or body.get('access_restricted') is True or any(
        body.get(k) in (401,403,429) for k in ('http_status','document_status'))
    if denied or body.get('status')=='interrupted_unknown':
        require(body.get('permit_sha256')==c['permit'] and body.get('checkpoint_sha256')==c['checkpoint'] and
                body.get('task_id')==c['task'],'wrong interrupted attempt')
        outcome=dict(task_id=t['id'],checkpoint_sha256=c['checkpoint'],permit_sha256=c['permit'],
            tool_calls=1,seconds=r['max_seconds'],model_seconds=0,
            status='blocked' if denied else 'interrupted_unknown',observed_error='unclassified')
        if denied:
            outcome['access_restricted']=True
            for key in ('http_status','document_status'):
                if body.get(key) in (401,403,429):
                    outcome['http_status']=body[key]
        return outcome,None
    marker=read(_marker(root,c))
    require(marker['command']==c['command_sha256'] and marker['slot']==body.get('slot') and
            rc.instant(marker['claimed'])<=rc.instant(body['handoff']['dispatch']),'missing or revoked dispatch')
    live=s['plan']['scope']['dataset']!='synthetic'
    metered=live or 'meter' in body
    extra={}
    if metered:
        spent=read(dispatch_path(root,c))
        check_meter(c,marker,spent,body['meter'],body['handoff'])
        extra=dict(spent=spent,meter=body['meter'])
    require(set(body)==({'handoff','snapshot','slot','meter'} if metered else {'handoff','snapshot','slot'}) and len(canonical_json(body).encode())<=c['budget']['bytes'],
            'HOLD: envelope missing or exceeds bound')
    x=body['handoff']
    digest=pair(dict(c,started=rc.instant(c['started']).isoformat(),deadline=rc.instant(c['deadline']).isoformat()),
                x,rc.utc().isoformat())
    for stamp in (x['dispatch'],*(v['at'] for v in x['reads'])):
        require(stamp==rc.instant(stamp).isoformat(),'UTC precision required')
    data=body['snapshot']
    end=x['reads'][1]['at']
    cover=rc.handoff(s,r)['campaign']
    cover['host_ready_at']=c['started']
    if s['plan']['scope']['dataset']=='synthetic':
        require(data.get('synthetic') is True and fp(data['dom'])==digest and
                data['session']==c['session'] and data['observed_url']==c['url'] and
                data['captured_at']==end and data['action_timing']['dispatch_at']==x['dispatch']
                and data['status']=='ok','invalid offline fixture')
        result=data
    else:
        from .review_runtime import previous_ok
        header,checksum=data['observation']
        require(len(header)==13 and header[1]==c['session'] and header[11]==end and
                header[7]<=c['budget']['records'] and digest==frame.digest(header[:11]) and
                data['dispatch_at']==x['dispatch'],'foreign tab, changed content or row ceiling')
        grant=dict(task=t,checkpoint_sha256=c['checkpoint'],permit_sha256=c['permit'],campaign=cover,
                   max_tool_calls=1,max_seconds=r['max_seconds'],max_wall_seconds=r['max_wall_seconds'])
        result=frame.response(grant,data,previous_ok(s['receipts'],t),r['started_at'])
    require(len(canonical_json(result).encode())<=c['budget']['bytes'],'receipt exceeds bound')
    return result,dict(schema=VERSION,proof=fp(body),**extra,claim=marker,probe=c['probe'],evidence=x,
                       provenance='host_attested',command_sha256=c['command_sha256'])

def ms():
    return time.time_ns()//1000000

def publish(path,d):
    secure_io.write(path,canonical_json(d))

def read(path):
    secure_io.checked(path)
    require(not path.is_symlink() and path.is_file() and path.stat().st_size<32768,'unsafe diagnostic')
    return json.loads(secure_io.read_bytes(path,32767))

def diagnostic(root,op,v):
    """Isolated one-click test. Never yields a research permit or store health."""
    root=secure_io.checked(root)
    issued=root/'issued.json'
    saved=root/'receipt.json'
    if op=='issue':
        require(set(v)=={'session','url','prior'} and valid_id(v['session']) and v['url']==URL
                and v['prior']==[True,False,False] and all(type(n) is bool for n in v['prior']),'wrong initial state')
        secure_io.mkdir(root,exclusive=True)
        t=ms()
        c=bind(dict(schema=VERSION,host='managed-ax',source='www.w3.org',subject='accordion',
             role='diagnostic',version='ARIA-APG',url=URL,session=v['session'],control=CONTROL,
             previous=fp(v),checkpoint=fp(['diagnostic',v]),attempt=secrets.token_hex(32),
             action='expand',started=t,deadline=t+180000,budget=dict(calls=1,reads=2,retry=0,bytes=8192)))
        publish(issued,c)
        return c
    c=read(issued)
    require(bind({k:x for k,x in c.items() if k!='command_sha256'})==c,'damaged grant')
    taken=root/'taken.json'
    if op=='take':
        require(c['schema']==VERSION and not saved.exists() and fp(v)==c['previous']
                and c['started']<=ms()<c['deadline'],'not an active diagnostic')
        fence=dict(command=c['command_sha256'],taken_ms=ms())
        publish(taken,fence)
        require(ms()<c['deadline'],'expired diagnostic')
        return fence
    if saved.exists():
        row=read(saved)
        require(row['command']==c and fp(row['event'])==row['event_digest'] and
                (op=='read' or fp(v)==row['event_digest']),'conflicting replay')
        if row['status']=='observed':
            if c['schema']==VERSION:
                require(row['fence']==read(taken) and row['fence']['command']==c['command_sha256']
                        and row['fence']['taken_ms']<=row['event']['handoff']['dispatch'],'missing fence')
            digest=pair(c,row['event']['handoff'],row['committed_ms'])
            require(fp(row['event']['before'])==c['previous'] and
                    fp(row['event']['states'])==fp([[True,True,False,True,True]]*2)
                    and fp(row['event']['states'][0])==digest,'invalid diagnostic receipt')
        return row
    require(op=='commit' and type(v) is dict,'pending; no replay')
    try:
        fence=read(taken) if taken.exists() else {}
        require(c['schema']==VERSION and fence.get('command')==c['command_sha256']
                and fence['taken_ms']<=v['handoff']['dispatch'],'missing diagnostic fence')
        require(set(v)=={'handoff','states','before'} and len(canonical_json(v).encode())<=8192
                and fp(v['before'])==c['previous'],'changed prior')
        digest=pair(c,v['handoff'],ms())
        require(fp(v['states'])==fp([[True,True,False,True,True]]*2) and all(fp(a)==digest for a in v['states']),
                'unexpected transition')
        status='observed'
    except (ValueError,TypeError,KeyError,IndexError,AttributeError):
        status='quarantined'
        v={'invalid_sha256':fp(v)}
    row=dict(command=c,status=status,event=v,fence=fence,event_digest=fp(v),committed_ms=ms(),replay=False,
             market_authority=False,route_health=False,provenance='agent_relayed_AX')
    publish(saved,row)
    return read(saved)

def _marker(root,c):
    return secure_io.checked(root)/('host-spent-'+fp([VERSION,c['attempt']])+'.json')

def verify_pre(c,v):
    require(type(v) is dict and set(v)=={'witness','at','ready','restricted','single_use'} and
            v['ready'] is True and v['restricted'] is False and v['single_use'] is True and
            fp(v['witness'])==fp(witness(c)), 'HOLD: preflight changed')
    now=rc.utc()
    require(rc.instant(c['started'])<=rc.instant(v['at'])<=now<rc.instant(c['deadline']) and
            (now-rc.instant(v['at'])).total_seconds()<=15,'HOLD: refresh local preflight')

def claim(root,v):
    """Burn a dispatch slot BEFORE transport. Lost return => interrupted_unknown."""
    from .research110 import workspace_lock, vh
    from .durable_checkpoint import DurableCheckpointStore
    root=secure_io.checked(root)
    with workspace_lock(root):
        s=vh.open_state(DurableCheckpointStore(root/'checkpoints'))
        b=s['research110']['batches'][-1]
        require(policy(b) and s['inflight'] and s['inflight']['execution_kind']=='host_reserved',
                'no current host handoff')
        c=command(s)
        verify_pre(c,v)
        marker=dict(command=c['command_sha256'],preflight=v,claimed=rc.utc().isoformat(),
                    slot=secrets.token_hex(32))
        publish(_marker(root,c),marker)
        require(rc.utc()<rc.instant(c['deadline']),'HOLD: claim expired')
        return dict(single_action=c,slot=marker['slot'],claimed=marker['claimed'])

def check_record(row,b):
    """Verify retained evidence again on ledger replay without consulting a browser."""
    h=policy(b)
    proof=row.get('handoff')
    if not h:
        require(not proof,'unexpected external attestation')
        return
    if row.get('status')!='ok':
        return
    require(proof and proof['schema']==VERSION and proof['probe']==fp(h) and
            proof['provenance']=='host_attested','lost host evidence')
    data=row['page_payload']
    t=row['task']
    claim=proof['claim']
    x=proof['evidence']
    w=x['witness']
    require(claim['command']==proof['command_sha256']==w['command_sha256'] and
            rc.instant(row['started_at'])<=rc.instant(claim['claimed'])<=rc.instant(x['dispatch'])
            and claim['preflight']['witness']==w and data['session']==h['sessions'][t['listing_id']]==w['session']
            and w['url']==t['target_url'] and w['version']==t['target_profile_version']
            and w['role']==b['approval']['plan']['selection']['review_set']['pages'][t['listing_id']]['role']
            and w['host']==h['host'] and w['control']==data['control']
            and (not t.get('prior_frame_sha256') or w['previous']==t['prior_frame_sha256'])
            and x['dispatch']==data['action_timing']['dispatch_at']
            and x['reads'][1]['at']==data['captured_at'],'handoff lineage changed')
    if data['synthetic']:
        raw=data
        digest=fp(raw['dom'])
    else:
        f=data['frame']
        raw=dict(observation=[f['header'],f['sha256']],snapshot=f['items'],dispatch_at=x['dispatch'])
        digest=frame.digest(f['header'][:11])
    extra={}
    if 'meter' in proof or not data['synthetic']:
        m=proof['meter']
        spent=proof['spent']
        check_meter(spent['single_action'],claim,spent,m,x)
        require(m['wire_bytes']<=row['resource_used']['receive_bytes'] and
                spent['single_action']['attempt']==row['attempt_id'],'meter lineage changed')
        extra['meter']=m
    require([v['digest'] for v in x['reads']]==[digest,digest] and
            x['dispatch']<=x['reads'][0]['at']<x['reads'][1]['at']
            and fp(dict(snapshot=raw,handoff=x,slot=claim['slot'],**extra))==proof['proof'],'changed or unstable host evidence')


def dispatch_path(root,c):
    return secure_io.checked(root)/('host-dispatch-'+fp([VERSION,c['attempt']])+'.json')


def spend(root,grant):
    """One durable dispatch fence. Loss after publication burns the right to send."""
    from .research110 import workspace_lock, vh
    from .durable_checkpoint import DurableCheckpointStore
    root=secure_io.checked(root)
    with workspace_lock(root):
        s=vh.open_state(DurableCheckpointStore(root/'checkpoints'))
        require(s.get('inflight') and s['inflight']['execution_kind']=='host_reserved'
                and policy(s['research110']['batches'][-1]),'no current host handoff')
        c=command(s)
        marker=read(_marker(root,c))
        expected=dict(single_action=c,slot=marker['slot'],claimed=marker['claimed'])
        require(marker['command']==c['command_sha256'] and fp(grant)==fp(expected)
                and c['source'] not in s['blocked_providers'],'changed dispatch slot')
        verify_pre(c,marker['preflight'])
        when=rc.utc().isoformat()
        require(rc.instant(marker['claimed'])<=rc.instant(when),'clock reversed')
        fence=dict(**expected,spent_at=when)
        publish(dispatch_path(root,c),fence)
        verify_pre(c,marker['preflight'])
        return dict(command=c['command_sha256'],fence=fp(fence),spent_at=when)


def check_meter(c,claim,fence,m,x):
    """Meter values are supplied by the trusted host, never extracted from page data."""
    budget=c['budget']
    require(bind({k:v for k,v in c.items() if k!='command_sha256'})==c
            and c['command_sha256']==claim['command'] and fp(witness(c))==fp(x['witness'])
            and fp(fence)==fp(dict(single_action=c,slot=claim['slot'],claimed=claim['claimed'],
                                  spent_at=fence['spent_at'])),'foreign dispatch')
    require(type(m) is dict and set(m)=={'fence','wire_bytes','requests','elapsed_ms','enforced','adapter'}
            and m['fence']==fp(fence) and m['enforced'] is True and valid_id(m['adapter'])
            and all(type(m[k]) is int for k in ('requests','wire_bytes','elapsed_ms'))
            and 0<m['requests']<=budget['wire_requests']==1 and 0<m['wire_bytes']<=budget['bytes']
            and 0<m['elapsed_ms']<=1000*min(budget['seconds'],budget['wall_seconds']),
            'HOLD: host accounting unavailable or exceeded')
    at=rc.instant(x['dispatch'])
    require(rc.instant(c['started'])<=rc.instant(claim['claimed'])<=rc.instant(fence['spent_at'])<=at
            and 0<=(at-rc.instant(claim['preflight']['at'])).total_seconds()<=15
            and at<=rc.instant(x['reads'][-1]['at'])<=rc.instant(c['deadline'])
            and at+timedelta(milliseconds=m['elapsed_ms'])<=rc.instant(c['deadline']),
            'expired dispatch or invalid meter')
