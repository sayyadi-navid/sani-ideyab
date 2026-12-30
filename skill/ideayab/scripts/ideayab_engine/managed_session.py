"""Opt-in synchronous adapter boundary, not a vendor SDK or a text-to-command bridge.
Only an operator-owned resident process may supply the port. No RPC or URL parameters.
"""
from copy import deepcopy
import re,time
from .execution import require
from .models import fingerprint as fp,canonical_json
from . import portable as p,public_frame as frame,review_runtime as rt,review_campaign as rc
from .review_supervisor import Supervisor,Restriction,BLOCK

class ManagedSession(Supervisor):
    """Use the same scheduler, grant, Turn, reader format and journal as the local adapter."""
    def __init__(self,port,identity):
        require(isinstance(identity,str) and re.fullmatch('[a-f0-9]{64}',identity)
                and all(callable(getattr(port,k,None)) for k in p.OPS),'resident host unavailable')
        self.port=port
        self.identity=identity
        self.tabs={}
        self.restricted=None
        self.binding=None
        self.used=set()

    def probe(self,slots,queue):
        require(type(slots) is int and slots>0 and re.fullmatch('[0-9a-f]{64}',queue),'bad probe request')
        h=self.port.probe(slots,queue)
        require(type(h) is dict and set(h)=={'identity','queue','slots','signals','checked','fixture','provider','route'}
                and h['identity']==self.identity and h['queue']==queue and type(h['slots']) is int and h['slots']>=slots
                and h['provider'] in ('bazaar','myket')
                and all(isinstance(h[k],str) and re.fullmatch('[a-f0-9]{64}',h[k]) for k in ('fixture','route'))
                and p.readiness('managed','review',h['signals'])==p.YES
                and 0<=(rc.utc()-rc.instant(h['checked'])).total_seconds()<=3600,'unverified managed capability')
        stamp=fp([p.VERSION,'managed',slots,{k:v for k,v in h.items() if k!='checked'}])
        require(not self.binding or self.binding==stamp,'host route drift')
        self.binding=stamp
        self.provider=h['provider']
        self.until=rc.instant(h['checked']).timestamp()+3600
        return dict(adapter=rt.HOST,slots=slots,probe_sha256=stamp,checked_at=h['checked'],retained={},queue_sha256=queue)

    def prepare(self,t):
        require(self.binding and self.provider==t['provider'] and time.time()<self.until and not self.restricted,
                'host not ready for this provider')
        # resume may allocate a blank isolated tab for OPEN only. It must never navigate.
        handle=self.port.resume({k:t.get(k) for k in ('session','listing_id','provider','page_action')})
        sid=handle.session
        require(isinstance(sid,str) and re.fullmatch('[A-Za-z0-9_-]{1,128}',sid)
                and handle.listing==t['listing_id'],'retained handle mismatch')
        if t['session']:
            require(sid==t['session'] and sid in self.tabs and self.tabs[sid][1] is handle
                    and self.tabs[sid][2]==t['listing_id'],'wrong session')
        else:
            require(t['page_action']=='open' and sid not in self.used and handle.blank is True,'fresh blank tab required')
            self.used.add(sid)
            self.tabs[sid]=(None,handle,t['listing_id'])
        return sid

    def retire(self,sid):
        if sid in self.tabs:
            self.tabs.pop(sid)
            self.port.close(sid)

    def _snapshot(self,sid,t):
        # Read-only call. Consume a small tagged return structure, never host directives from DOM.
        s=self.port.observe(sid,{'provider':t['provider'],'listing_id':t['listing_id']})
        require(type(s) is dict and set(s)=={'session','url','restricted','http','view'},'invalid observation')
        if s['restricted'] is not False or s['http'] in (401,403,407,429,490):
            self.restricted='access_restricted'
            raise Restriction()
        require(s['session']==sid and s['url']==t['target_url'] and s['http']==200,'unverified document')
        v=deepcopy(s['view'])
        require(type(v) is list and len(v)==8 and type(v[4]) is list and type(v[5]) is list and
                type(v[7]) is list and len(v[5])<=20000 and v[6]==0 and
                all(isinstance(x,str) for x in [*v[:4],*v[7]]),'unstable document')
        if any(BLOCK.search(x) for x in [*v[:4],*v[7]]):
            self.restricted='challenge'
            raise Restriction()
        return v

    def check(self,tab,t,sid,prev):
        require(self.tabs[sid][1] is tab and not tab.is_closed() and time.time()<self.until,'stale tab')
        if self.restricted:raise Restriction()
        if t['page_action']=='open':
            require(tab.blank is True and not t['session'],'already used')
            return None
        v=self._snapshot(sid,t)
        require(self.bound(t,sid,v,prev),'control or anchor changed')
        return v

    def observe(self,turn,g,prev,sid):
        t=g['task'];tab=self.tabs[sid][1]
        def timeout():
            remaining=min(turn.limit-time.monotonic(),turn.until.timestamp()-time.time(),self.until-time.time())
            if remaining<=.15:raise TimeoutError
            return min(25000,int(remaining*1000)-100)
        def fail(status,**extra):
            elapsed=(rc.utc()-rc.instant(g['campaign']['started_at'])).total_seconds()
            return dict(task_id=t['id'],checkpoint_sha256=g['checkpoint_sha256'],permit_sha256=g['permit_sha256'],
                        seconds=max(0,min(elapsed,g['max_seconds'],g['max_wall_seconds'])),model_seconds=0,
                        tool_calls=int(bool(turn.sent)),status=status,**extra)
        try:
            before=self.check(tab,t,sid,prev)
            require(turn.probe==self.binding and 'permit' in g,'unbound managed dispatch')
            sent=p.dispatch(self.port,turn,g,sid,timeout)
            if sent=='restricted':raise Restriction()
            require(sent=='dispatched','unknown invocation')
            v=self._snapshot(sid,t)
            require(len(v[5])<=g['max_records'] and len(canonical_json(v).encode())<=g['max_response_bytes'],
                    'oversize managed snapshot')
            require((before is None or v[:3]==before[:3] and v!=before)
                    and v==self._snapshot(sid,t) and not turn.late() and time.time()<self.until,'unverified transition')
            head=[t['target_url'],sid,*v[:5],len(v[5]),frame.digest(v[5]),v[6],v[7],rc.utc().isoformat(),g['permit_sha256']]
            data=dict(observation=[head,frame.digest(head)],snapshot=v[5],dispatch_at=turn.sent)
            result=frame.response(g,data,prev,g['campaign']['started_at'])
            require(len(canonical_json(result).encode())<=g['max_response_bytes'],'receipt too large')
            return result
        except Restriction:
            self.restricted='restricted'
            return fail('blocked',access_restricted=True)
        except Exception:
            if turn.sent:return fail('interrupted_unknown',observed_error='unclassified')
            turn.stop='expired_before_dispatch' if turn.late() else 'control_changed'
            return None
