"""Opt-in external monotone head for the existing single-writer journal.

Only an explicitly enrolled *physical workspace* may reuse verified projections.
The external directory is controlled by the supervisor, not research inputs.
Stat inventories detect changes, never establish trust. Every consumed journal
block and reconstructed tip is hashed independently. Never mint a grant here.
"""
import hashlib
import json
import os
import stat
import zlib
from copy import deepcopy
from pathlib import Path

from . import journal, secure_io as io, review_snapshot as snapshots
from .models import fingerprint, canonical_json
from .durable_checkpoint import (CheckpointCorruption, RecoveryRequired, _read_json,
                                  _bytes, _outstanding, _checked_hash)
from . import __version__, BUILD

POLICY = [__version__, BUILD, snapshots.VERSION, 'verified-head/1', 'review-runtime/1', 'repair.1']
MARK = 'indexed-workspace.json'
INDEX = 'working-index.z'
MAX_INDEX = 128 << 20


def check(ok, why):
    if not ok:
        raise RecoveryRequired(why)


def _location(store):
    folder = os.environ.get('IDEAYAB_TRUST_DIR')
    if not folder:
        return None
    d = io.checked(folder)
    w = store.path.parent
    check(Path(folder).is_absolute() and not d.is_relative_to(w) and
          not w.is_relative_to(d), 'separate absolute trust directory required')
    st = d.lstat()
    check(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and
          not st.st_mode & 0o077, 'private owner-only trust directory required')
    return d / (fingerprint(str(store.path)) + '.json')


def pin(store, *, enrolling=False):
    location = _location(store)
    marker = store.path / MARK
    if location and location.is_symlink():
        raise RecoveryRequired('unsafe trust anchor')
    if not location or not location.exists():
        if (marker.exists() or marker.is_symlink()) and not (enrolling and location and not marker.is_symlink()
                and _read_json(marker)=={'authority':location.name}):
            raise RecoveryRequired('external checkpoint anchor unavailable')
        return None
    p = _read_json(location)
    _checked_hash(p, 'sha256')
    check(p['workspace'] == str(store.path), 'different trust domain')
    check(_read_json(marker) == {'authority': str(location.name)}, 'detached verified workspace')
    if not enrolling:
        check(p['policy'] == POLICY, 'verification policy changed; audit required')
    return p


def check_tip(store, report):
    """Applies even to an explicit cold read. Never roll a pin back."""
    p = pin(store)
    if p:
        check(report['receipt'] == p['head'], 'detached head; audit the verified prefix')
    return p


def _view(store, p):
    path = io.checked(store.path / INDEX)
    try:
        with io.directory(path.parent) as fd:
            meta = io.regular(fd, path.name)
            check(meta and meta.st_size <= MAX_INDEX, 'absent or oversized verified index')
            with os.fdopen(os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd), 'rb') as f:
                data = f.read(MAX_INDEX + 1)
        check(hashlib.sha256(data).hexdigest() == p['index'], 'index digest mismatch')
        return json.loads(zlib.decompress(data))
    except (OSError, zlib.error, ValueError) as exc:
        raise RecoveryRequired('index unavailable; explicit verified rebuild required') from exc


def restore(store, p):
    """Verify the last journal anchor + bounded tail against the external tip."""
    state = None
    view = _view(store, p)
    check('semantic' in view, 'old index; rebuild required')
    history = view['history']
    receipt = history[-1]
    check(receipt == p['head'] and len(history) == receipt['generation'], 'head inventory mismatch')
    sig = store._signatures()
    check(fingerprint(sig) == view['inventory'], 'journal inventory changed; full audit required')
    store._read_pointer(store.first_path, history[0], 'first')
    store._read_pointer(store.current_path, receipt, 'current')
    for i in range(view['base'] - 1, len(history)):
        obj = _read_json(store.generation_path(i + 1))
        prev = history[i - 1] if i else {}
        store._validate_envelope(obj, i + 1, prev.get('chain_sha256'))
        check(store._receipt(obj) == history[i], 'detached generation')
        try:
            state = journal.read(store, obj['state'], state, prev.get('state_sha256'))
        except (ValueError, zlib.error, KeyError, TypeError, OSError) as exc:
            raise CheckpointCorruption('cannot reconstruct verified generation') from exc
    check(fingerprint(state) == receipt['state_sha256'], 'reconstructed checkpoint mismatch')
    check(state['state_sha256'] == view['inner'] and sig == store._signatures(),
          'unverified change during reconstruction')
    report = dict(receipt=receipt, state=state, history=history, status='verified',
                  verified_generations=len(history), outstanding_work=_outstanding(state))
    store._cache = dict(report=report, first_state=None, signatures=sig)
    store._verified_view = view
    return state


def open_state(store):
    """Shared by next/commit, bridge preparation and native resume."""
    from .research110 import verify, _authority
    with store.lock():
        p = pin(store)
        if not p:
            return verify(store.load())
        state = restore(store, p)
        if not store._verified_view['semantic']:
            # Registration, PDP or scope changes invalidate the catalog proof,
            # not the authenticated journal prefix.
            result = verify(state)
            publish(store, rebuild(state), reset=True)
            return result
        # The sealed bytes and verification policy were checked at enrollment or
        # during the preceding transaction. Reconcile authority on every open.
        s = deepcopy(state)
        del s['state_sha256']
        _authority(s)
        return s


def rebuild(state):
    windows = {}
    roots = {}
    for r in state['receipts']:
        if r['task'].get('stage') in ('profile','exploration') and r.get('public_window'):
            roots[r['attempt_id']] = r
        if r['task'].get('page_action') and r['status']=='ok':
            root = roots[r['task']['profile_attempt']]
            key = root['attempt_id']
            if key not in windows:
                windows[key] = snapshots.advance(root,root,None)
            windows[key] = snapshots.advance(root,r,windows[key])
    return windows


def enroll(store, expected, *, dry_run=False):
    """Owner supplies a trusted chain hash, never a proposed replacement state."""
    from .research110 import verify
    location = _location(store)
    check(location or dry_run, 'set IDEAYAB_TRUST_DIR before enrollment')
    with store.lock():
        previous = pin(store, enrolling=True)
        report = store._scan()
        store._require_verified(report)
        head = report['receipt']
        check(head.get('encoding') == journal.CODEC and head['chain_sha256'] == expected,
              'expected exact independently recorded head')
        if previous:
            check(previous['head'] in report['history'], 'detached or rolled back history')
        state = report['state']
        verify(state)
        check(store._cache['signatures'] == store._signatures(), 'journal changed during audit')
        if dry_run:
            return dict(dry_run=True, verified_generations=len(report['history']),head=head,
                        pending_attempt=bool(state.get('inflight')),automatic_replay_allowed=False)
        if not previous and not (store.path / MARK).exists():
            store._immutable(store.path / MARK, _bytes({'authority':location.name}))
        publish(store, rebuild(state), reset=True)
        return dict(verified_generations=len(report['history']), head=head,
                    pending_attempt=bool(state.get('inflight')), automatic_replay_allowed=False)


def publish(store, windows, *, reset=False):
    """Durable journal first, derivative index second, trusted pointer last."""
    report = store._cache['report']
    receipt = report['receipt']
    history = report['history']
    location = _location(store)
    check(location, 'external checkpoint anchor required')
    store._read_pointer(store.current_path, receipt, 'current')
    store._verified_view = None
    if reset or windows is None:
        base = len(history)
        while base > 0 and not _read_json(store.generation_path(base))['state'].get('snapshot'):
            base -= 1
        check(base > 0, 'missing verified anchor')
    else:
        base = store._base_generation
        if _read_json(store.generation_path(len(history)))['state']['snapshot']:
            base = len(history)
    view = dict(history=history, base=base, windows=windows or {}, semantic=windows is not None,
                inventory=fingerprint(store._cache['signatures']),
                inner=report['state']['state_sha256'])
    data = zlib.compress(canonical_json(view).encode(), 1)
    check(len(data) <= MAX_INDEX, 'verified index exceeds bound')
    digest = hashlib.sha256(data).hexdigest()
    store._replace(store.path / INDEX, data)
    store._verified_view = view
    record = dict(workspace=str(store.path), head=receipt, policy=POLICY, index=digest)
    store._replace(location, _bytes(dict(record, sha256=fingerprint(record))))


def cursor(store, task):
    view = getattr(store, '_verified_view', None)
    if view and view['semantic'] and task.get('page_action') and (task['page_action'] != 'open' or task.get('renewal')):
        return view['windows'].get(task['profile_attempt'])
    return None

def validate_delta(store, prior, state, reason):
    """Reuse the catalog proof only for exact append-only visible transitions.

    Changes to eligibility, profile, selection, receipt prefixes, normal authority
    or raw evidence invalidate the projection. They use the cold validators.
    """
    from . import execution, review_admission
    from .research110 import _authority
    view = getattr(store, '_verified_view', None)
    if not view or not view['semantic'] or reason not in ('host_reserved','host_committed'):
        return None
    before, after = prior.get('inflight'), state.get('inflight')
    reservation = after if reason == 'host_reserved' else before
    if not reservation or (before and not reservation['task'].get('page_action')):
        return None
    check(bool(before) != bool(after) and reservation['execution_kind']=='host_reserved',
          'invalid reservation transition')
    task = reservation['task']
    check(view['inner']==prior['state_sha256'] and view['history'][-1]==store._cache['report']['receipt'],
          'verification base mismatch')
    allowed = {'updated_at','state_sha256','inflight','research18','time_observation'}
    if before:
        allowed |= {'elapsed_seconds','model_seconds','wall_seconds','status','stop_reason',
                    'blocked_providers','unavailable_providers','events','receipts'}
    for edit in journal.changes(prior, state):
        op, path = edit[:2]
        check(path and path[0] in allowed, 'unexpected visible transition')
        if path[0] in ('receipts','events','blocked_providers','unavailable_providers'):
            check(op=='tail' and len(path)==1 and edit[2]==len(prior[path[0]]),
                  'changed previous receipt, event or restriction')
    check(all(state[k]>=prior[k] for k in ('elapsed_seconds','model_seconds','wall_seconds')),
          'nonmonotone charge')
    check(state['state_sha256']==fingerprint({k:v for k,v in state.items() if k!='state_sha256'}),
          'unsealed transition')
    _authority(state)
    owner = state if after else prior
    check(reservation['execution_permit']==execution.asdict(execution.permit(owner, reservation)),
          'permit drift')
    rows = state['receipts']
    n = len(prior['receipts'])
    check(len(rows)==n+int(bool(before)) and not any(
          r['attempt_id']==reservation['attempt_id'] for r in prior['receipts']), 'reused attempt')
    windows = view['windows']
    if before:
        row = rows[-1]
        check(row['attempt_id']==before['attempt_id'] and row['task']==task and
              row['execution_permit']==before['execution_permit'], 'mismatched receipt')
        history = {r['attempt_id']:r for r in prior['receipts']}
        idx = cursor(store, task)
        review_admission._audit_visible(row, history, state['plan']['frontier_scope'], idx)
        if row['status']=='ok':
            root = history[task['profile_attempt']]
            prior_index = idx or snapshots.advance(root,root,None)
            windows = {**windows,root['attempt_id']:snapshots.advance(root,row,prior_index)}
    store._base_generation = view['base']
    return windows


def durable_reservation(store, saved, checkpoint):
    """Immediate native dispatch check. Re-read the just-fsynced block."""
    with store.lock():
        head = store._fast_head()
        store._require_verified(head)
        check_tip(store,head)
        check(head['receipt']==checkpoint and head['state']==saved and saved['inflight'],
              'reservation no longer current')
        env = _read_json(store.generation_path(checkpoint['generation']))
        prior = head['history'][-2] if len(head['history'])>1 else {}
        store._validate_envelope(env,checkpoint['generation'],prior.get('chain_sha256'))
        check(store._receipt(env)==checkpoint, 'reservation envelope mismatch')
        if env.get('encoding') != journal.CODEC:
            return store.load()==saved
        # No dependence on an unverified mirror. Replay the new transaction on
        # the exact sealed parent held by this writer for this dispatch only.
        parent = getattr(store,'_dispatch_parent',None)
        store._dispatch_parent = None
        if parent is None:
            return store.load()==saved
        check(fingerprint(parent)==prior['state_sha256'], 'dispatch predecessor mismatch')
        actual = journal.read(store,env['state'],parent,prior['state_sha256'])
        return fingerprint(actual)==checkpoint['state_sha256'] and actual==saved
