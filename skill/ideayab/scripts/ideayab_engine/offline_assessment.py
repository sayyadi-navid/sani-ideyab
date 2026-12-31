"""Pure comparisons of provisional leads and snapshot observations.
No issuer, network, scheduling, acceptance or ability to update a live state.
"""
from copy import deepcopy
from .competitors import matched_phrases, category_kind, normalize, app_url, growth
from .execution import require
from .models import fingerprint

def lead_groups(hits,brief,listings=()):
    groups={}
    for h in hits:
        store=h['store']
        for n,c in enumerate(h['cards']):
            pkg=c['package']
            require(c.get('url',app_url(store,pkg))==app_url(store,pkg),'card locator mismatch')
            g=groups.setdefault(pkg,dict(package=pkg,observations=[],stores=[],admission='lead_only',
                       verified=False,market_authority=False,rank_score=0))
            if store not in g['stores']:g['stores'].append(store)
            g['observations'].append(dict(store=store,rank=n+1,query=h['query'],title=c.get('title') or '',
                     category=c.get('category_hint'),evidence_source=c.get('evidence_source')))
    for pkg,g in groups.items():
        obs=g['observations']
        g['query_count']=len(set(o['query'] for o in obs))
        titles=[normalize(o['title']) for o in obs]
        def matches(field):
            return sorted({s for title in titles for s in matched_phrases(brief.get(field,[]),title,flexible=True)})
        terms=matches('relevance_terms'); specific=matches('specific_terms')
        kinds={category_kind(o['category']) for o in obs if o['category']}-{None}
        profiles=[x for x in listings if x and x['package']==pkg and x['store'] in g['stores']
                  and x['url']==app_url(x['store'],pkg) and x.get('description')]
        label=('kind_mismatch_review' if kinds and brief.get('expected_kind') and brief['expected_kind'] not in kinds else
               'audience_mismatch_review' if matches('audience_exclusions') else
               'discovery_only_review' if not terms else
               'generic_only_review' if brief.get('specific_terms') and not specific else
               'profile_review' if profiles else 'scope_review')
        g.update(classification=label,matched_terms=terms,scope_hits=specific,profile_keys=[fingerprint(x) for x in profiles],
                 relevance_score=len(specific)*3+len(terms),rank_score=len(specific)*3+len(terms))
    return sorted(groups.values(),key=lambda g:(-g['rank_score'],g['package']))

def annotate_leads(scan,review):
    require(review['schema_version']==1 and scan['market']==review['market'],'wrong scope')
    result=deepcopy(scan)
    by={g['package']:g for g in result['candidates']};seen=set()
    for label in review['labels']:
        pkg=label['package']
        require(pkg in by and pkg not in seen and label['label'] in ('alternative','adjacent','direct','irrelevant')
          and label['reason'].strip() and any(label['url']==app_url(s,pkg) for s in by[pkg].get('stores',['bazaar','myket'])),
          'unbound or ambiguous assessment')
        by[pkg]['semantic_review']=dict(label,verified=False,authority=False)
        seen.add(pkg)
    return result

def compare_counters(prior,observed,minimum_days=7):
    """A label is descriptive, never converted to a count."""
    from .monitor import snapshots, METRICS,stamp
    old=snapshots(prior)
    idx={(x['store'],x['package']):x for x in snapshots(observed)} if observed.get('snapshots') else {}
    require(set(idx)<={(x['store'],x['package']) for x in old},'outside prior cohort')
    comparisons=[];labels=[];known=comparable=0
    for a in old:
        b=idx.get((a['store'],a['package']))
        if b:require(stamp(b['observed_at'])>stamp(a['observed_at']),'out of order')
        for metric in METRICS:
            start=a.get(metric);end=b.get(metric) if b else None
            known+=int(start is not None)
            if start is None or end is None:
                row=dict(metric=metric,first=start,last=end,delta=None,status='unknown_counter_or_unavailable')
            else:
                row=next(x for x in growth([a,b],minimum_days) if x['metric']==metric)
                comparable+=int(row['delta'] is not None)
            comparisons.append(dict(row,store=a['store'],package=a['package']))
        if b:
            for k in ('download_label','install_label'):
                if a.get(k) and b.get(k):
                    labels.append(dict(store=a['store'],package=a['package'],field=k,status='label_changed' if a[k]!=b[k] else 'label_same'))
    return dict(counter_comparisons=comparisons,display_label_comparisons=labels,
        expected_known_counter_count=known,comparable_counter_count=comparable,listing_count=len(idx),
        run_status='complete_sample' if known and known==comparable and len(idx)==len(old) else 'partial_sample',
        product_growth='unknown',authority=False,network_calls=0)
