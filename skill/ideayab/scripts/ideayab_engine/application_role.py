"""Collection triage has no authority to decide competition or target demand."""
VERSION='application-context/1'

def applies(scope):
    return bool(scope.get('jobs') or scope.get('audience') or scope.get('kind'))

def qualify(scope,description,prior):
    from .public_walk import ELIGIBLE
    # Never widen the approved review window based on a later product judgment.
    active=prior.get('application') in ELIGIBLE
    return dict(prior,application='related_use_unverified' if active else 'uncertain',
                application_reason='awaiting_evidence_bound_host_review',use_spans=[],
                direct_claim_permitted=False,semantic_verified=False)
