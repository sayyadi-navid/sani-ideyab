"""Append-only occurrence reconciliation. The sealed receipt history is the log."""
from hashlib import sha256
from .models import fingerprint as hash_value
from .review_contract import Problem


def fold(previous):
    # Prior receipts have already been verified by the chain reader.
    by_key={}
    text={}
    for rec in previous:
        if rec.get('status')!='ok':
            continue
        for fact in rec.get('review_admission',{}).get('occurrences',()):
            if fact['effect'] in ('new','revision','dependent','publisher'):
                by_key[fact['key']]=fact
                if fact['role']=='user':
                    text.setdefault(fact['dependence'],fact['unit'])
    return by_key,text


def reconcile(data,attempt,previous,revision=None,row_hashes=()):
    seen,text=fold(previous)
    history=[]
    admitted=[]
    for i,item in enumerate(data):
        key=item.stable_key()
        old=seen.get(key)
        content=item.content()
        # Keep separate listing-specific receipts. A review shared across
        # storefronts is not proof of two authors or two independent opinions.
        dependency=hash_value([item.store,item.package,item.version,' '.join(item.text.casefold().split())])
        fact=dict(key=key,unit=item.unit(),content=content,dependence=dependency,
                  role=item.role,pointer=item.pointer,attempt=attempt,
                  occurrence=hash_value([attempt,item.pointer,content]),
                  row_hash=row_hashes[i],revision=0,prior=None)
        if old:
            fact['prior']=old['unit']
            if old['content']==content:
                fact.update(effect='duplicate',revision=old['revision'])
                history.append(fact)
                continue
            if not (revision and revision.get('issuer')=='pinned-lab'
                    and old['attempt']!=attempt and old['role']==item.role
                    and revision.get('previous')==old['row_hash']
                    and revision.get('next')==fact['row_hash']
                    and revision.get('review_id')==item.source_id
                    and type(revision.get('revision'))==int
                    and revision['revision']==old['revision']+1):
                raise Problem('quarantined',[dict(reason='REVISION_CONFLICT',path=item.pointer)])
            fact.update(effect='revision',revision=revision['revision'])
        elif item.role=='publisher':
            fact['effect']='publisher'
        elif dependency in text:
            fact.update(effect='dependent',dependent_on=text[dependency])
        else:
            fact['effect']='new'
        seen[key]=fact
        if item.role=='user':
            text.setdefault(dependency,fact['unit'])
            if fact['effect'] in ('new','revision'):
                admitted.append(item)
        history.append(fact)
    return history,admitted
