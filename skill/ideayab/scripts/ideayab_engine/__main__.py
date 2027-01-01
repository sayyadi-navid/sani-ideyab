"""CLI entrypoint for Ideayab."""
from .review_contract import loads as strict_json
from . import secure_io as sio
import argparse
import sqlite3
import json
import sys
from pathlib import Path
from evidence import audit, read_rows
from .models import Plan, SOURCE_LIMITS
from .store import Ledger
from .runner import execute
from .analysis import summarize, evaluate, agreement, scorecard
from . import __version__
from .product import competition_score, competitor_matrix, product_blueprint
from .economics import scenario_model
from .workflow import init_workspace, collect_workspace, compile_workspace, discover_workspace
from .competitors import run_scan, history_report, queries_for, review_plan, semantic_review
from .benchmark import evaluate_benchmark
from .open_benchmark import evaluate_open_benchmark
from .dossier import validate_dossier, render_dossier
from .intake import intake
from .monitor import make_plan, check_plan, register_receipt, run_monitor
from .workflow import sha, atomic_text
from .open_mode import open_init, open_discover, open_collect, balanced_sample, assess_open, promote, refinement_plan

def load(path):
    p=Path(path)
    obj=strict_json(p.read_text(encoding='utf-8-sig'))
    if isinstance(obj,dict) and obj.get('schema_version')=='market-projection-pending/1':
        raise ValueError('stale workspace projection, inspect the durable checkpoint')
    if p.name in ('market-state.json','market-report.json') and (p.parent/'checkpoints').is_dir() and obj.get('schema_version')=='market-research-1.10-v1':
        from .durable_checkpoint import DurableCheckpointStore
        store=DurableCheckpointStore(p.parent/'checkpoints')
        # A registered workspace may read a verified head without rewriting it.
        # Unindexed workspaces still require a full journal scan.
        from . import verified_head
        with store.lock():
            anchor=verified_head.pin(store)
            current=verified_head.restore(store,anchor) if anchor else store.load()
        if obj.get('state_sha256',obj.get('checkpoint_sha256'))!=current['state_sha256']:
            raise ValueError('stale workspace projection, inspect the durable checkpoint')
    return obj

def write_output(data, path=None):
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    if path:
        sio.write(path,text+'\n')
    else:
        # Keep JSON valid on legacy Windows code pages and redirected consoles.
        encoding = getattr(sys.stdout, "encoding", None)
        if encoding:
            try:
                text.encode(encoding)
            except UnicodeEncodeError:
                text = json.dumps(data, ensure_ascii=True, indent=2, allow_nan=False)
        print(text)

def export_rows(rows, path):
    sio.write(path,''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in rows))

def write_decision(data, directory, inputs):
    from .decision import render_markdown, render_html, render_csv
    from .models import fingerprint
    import hashlib
    root=sio.checked(directory)
    names=('decision.json','PRD.md','PRD.html','features.csv','manifest.json')
    if {root/n for n in names} & {Path(x).resolve() for x in inputs if x}:raise ValueError('cannot overwrite canonical input')
    if root.exists() and (not root.is_dir() or any(root.iterdir())):raise ValueError('canonical output directory must be empty')
    sio.mkdir(root)
    write_output(data,root/'decision.json')
    sio.write(root/'PRD.md',render_markdown(data));sio.write(root/'PRD.html',render_html(data));sio.write(root/'features.csv',render_csv(data))
    write_output({'schema_version':1,'receipt_sha256':data['receipt_sha256'],'files':{n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in names[:-1]}},root/'manifest.json')



def delivery_spec(args):
    spec=load(args.decision_plan) if args.decision_plan else {'schema_version':1}
    if getattr(args,'market_receipt',None):
        r=load(args.market_receipt)
        if 'market_receipt' in spec and spec['market_receipt']!=r:raise ValueError('market receipt conflict')
        spec['market_receipt']=r
    if args.delivery_stage:
        if spec.get('delivery_stage') not in (None,args.delivery_stage):raise ValueError('delivery stage conflict')
        spec['delivery_stage']=args.delivery_stage
    if args.backlog:
        manifest=load(args.backlog)
        if 'delivery_backlog' in spec and spec['delivery_backlog']!=manifest:raise ValueError('delivery backlog conflict')
        spec['delivery_backlog']=manifest
        spec.setdefault('delivery_stage','deep')
    return spec

def safe_error(exc):
    if isinstance(exc, sio.StorageUnavailable):
        return 'storage_unavailable: check host-capabilities --workspace on a private local folder'

    # Only fixed messages may cross the private input boundary.
    if type(exc) is ValueError and str(exc) in {
          'optional PDF requires PyMuPDF','provide both private weights or neither',
          'report style changed','restore the approved font pair to deliver','report altered',
          'delivery targets a different workspace','require unexpired exact delivery approval',
          'no verified and available targets','receipt changed before delivery',
          'review reserve already consumed or outside parent','invalid review reserve',
          'no verified case','inspect outstanding attempt first',
          'choose a trusted browser for offline verification',
          'allow a TLS check and usable review capacity','invalid browser policy',
          'provide a trusted host identity for handoff','no time for secure preflight',
          'unverified browser route','unverified managed host observation',
          'blocked or consumed reserve','managed host proof required','unapproved handoff host',
          'route control already reserved; use the existing receipt or pause',
          'browser unavailable','browser launch unavailable for this host policy',
          'playwright unavailable: run sani-doctor',
          'noncanonical evidence order; use receipt order', 'intake object required',
          'explicit exact initial plan approval required', 'schema_version=5 required',
          'invalid stage selection', 'fresh exact explicit user choice required',
          'independent route health attestation required after unknown outcome',
          'route proof must address this interruption','stale or changed queue',
          'prepare and pin a fresh market-review-queue before public review',
          'no permitted visible tasks for this store and scope','stale role source',
          'use a new output outside the case directory','invalid per-action guardrail',
          'outside configured root','unsafe or unsupported local output','symlink output denied',
          'legacy archive-only: fresh dispatch requires schema 5 and exact approval',
          'historical research is archive-only; use schema 5 for typed replay',
          'staged observations require original typed market receipt',
          'historical receipt is archive-only; typed admission required',
          'unsupported catalog envelope', 'unverified discovery endpoint',
          'stale host permit','stale workspace projection, inspect the durable checkpoint'}:
        return str(exc)
    from .durable_checkpoint import RecoveryRequired, CheckpointCorruption
    if isinstance(exc,RecoveryRequired):
        return 'verified head unavailable; stop and audit the original chain before rebuilding'
    if isinstance(exc,CheckpointCorruption):
        return 'checkpoint verification failed; do not dispatch'
    if isinstance(exc,FileExistsError):
        return 'destination_exists'
    if isinstance(exc,OSError):
        return 'unsafe_or_unavailable_destination'
    return 'invalid_input_or_authority'


def main(argv=None):
    class Parser(argparse.ArgumentParser):
        def error(self,message):
            import uuid
            self.exit(2,json.dumps(dict(outcome='rejected',output_current=False,reason='invalid_arguments',
                                        invocation_id=uuid.uuid4().hex,run_id=None))+'\n')
    p = Parser(description=__doc__)
    from . import BUILD
    p.add_argument('--build-info',action='version',version=json.dumps(dict(product=__version__,build=BUILD)))
    p.add_argument('--version', action='version', version=__version__)
    sub = p.add_subparsers(dest='cmd', required=True)
    review=sub.add_parser('product-review',help='Audit private tables and open a new human review')
    review.add_argument('directory')
    review.add_argument('--expect-manifest',required=True)
    review.add_argument('--output',required=True)
    claim=sub.add_parser('market-handoff-claim',help='Burn one existing handoff dispatch slot')
    claim.add_argument('--workspace',required=True)
    claim.add_argument('--preflight',required=True)
    spend=sub.add_parser('market-handoff-spend',help='Consume one claimed slot before bounded host dispatch')
    spend.add_argument('--workspace',required=True)
    spend.add_argument('--grant',required=True)
    from . import delivery
    delivery.commands(sub)
    wf=sub.add_parser('sani-workflow',help='Private intake only')
    wf.add_argument('input')
    hd=sub.add_parser('handoff-diagnostic',help='W3C one-shot observation only')
    hd.add_argument('operation',choices=['issue','take','commit','read'])
    hd.add_argument('--workspace',required=True)
    hd.add_argument('--input')
    doctor=sub.add_parser('sani-doctor',help='Check public collection and optional browser independently',allow_abbrev=False)
    doctor.add_argument('--workspace',required=True)
    doctor.add_argument('--browser',help='Absolute trusted browser executable, or auto for standard locations')
    doctor.add_argument('--probe-browser',action='store_true',help='Offline test in an isolated browser context')
    doctor.add_argument('--probe-https',action='store_true',
                        help='One explicit HTTPS control at the W3C accordion example, no store traffic')
    setup=sub.add_parser('sani-browser-setup',help='Preview or install an isolated optional driver',allow_abbrev=False)
    setup.add_argument('--runtime',required=True)
    setup.add_argument('--wheelhouse')
    setup.add_argument('--install',action='store_true',help='Only after explicit permission to create the environment and install the listed packages')
    summary=sub.add_parser('market-coverage',help='Read a verified partial report and per-listing continuation inventory offline')
    summary.add_argument('--workspace',required=True)
    summary.add_argument('--output')
    hp=sub.add_parser('host-capabilities',help='Local facts only, no dispatch or approval')
    hp.add_argument('--browser')
    hp.add_argument('--workspace',help='Test private local storage with a temporary child before consent')
    ha=sub.add_parser('market-receipt',help='Read an existing attempt, never re-send')
    ha.add_argument('--workspace',required=True)
    ha.add_argument('--attempt',required=True)
    ha.add_argument('--expect-checkpoint',required=True)
    report = sub.add_parser('product-report',help='Read-only private planning on a fixed feasibility report')
    report.add_argument('receipt')
    report.add_argument('--expect-receipt',required=True)
    report.add_argument('--intake',help='Also check this original schema-5 configuration')
    route=report.add_mutually_exclusive_group(required=True)
    route.add_argument('--plan',help='Bound editorial proposal, not a market verdict')
    route.add_argument('--prepare',action='store_true',help='Export scoped private inputs for analysis')
    report.add_argument('--output-dir',required=True)
    report.add_argument('--history-receipt',help='Optional earlier native receipt of identical scope')
    report.add_argument('--expect-history',help='Independently pinned earlier receipt SHA-256')
    report.add_argument('--legacy-planning',action='store_true',help='Reproduce a historical editorial plan only')
    report.add_argument('--pdf',action='store_true',help='Offline PDF via optional local PyMuPDF')
    report.add_argument('--font-regular')
    report.add_argument('--font-bold')
    report.add_argument('--mascot')
    wizard = sub.add_parser('intake', help='Validate conversational inputs and route research without executing it')
    wizard.add_argument('input'); wizard.add_argument('--output')
    run = sub.add_parser('run')
    run.add_argument('plan')
    run.add_argument('--db', required=True)
    run.add_argument('--public-access-confirmed', action='store_true')
    retry = sub.add_parser('retry')
    retry.add_argument('run_id')
    retry.add_argument('source', choices=sorted(SOURCE_LIMITS))
    retry.add_argument('--db', required=True)
    retry.add_argument('--public-access-confirmed', action='store_true')
    for cmd in ('status', 'export', 'report'):
        a = sub.add_parser(cmd)
        a.add_argument('run_id')
        a.add_argument('--db', required=True)
        a.add_argument('--output', required=cmd == 'export')
    for cmd in ('annotate', 'evaluate', 'agreement', 'score', 'blueprint'):
        a = sub.add_parser(cmd)
        a.add_argument('evidence')
        a.add_argument('input')
        if cmd in ('evaluate','agreement'):
            a.add_argument('prediction')
        a.add_argument('--output')
    ca=sub.add_parser('credibility-audit',help='Offline identity and typed claim receipts; no network')
    ca.add_argument('evidence');ca.add_argument('input');ca.add_argument('--output',required=True)
    ar=sub.add_parser('archive-credibility',help='Metadata-only audit of an archived dossier; not raw replay')
    ar.add_argument('input');ar.add_argument('--output',required=True);ar.add_argument('--markdown')
    matrix = sub.add_parser('matrix')
    matrix.add_argument('input')
    matrix.add_argument('--output');matrix.add_argument('--evidence');matrix.add_argument('--credibility')
    scenario = sub.add_parser('scenario')
    scenario.add_argument('input')
    scenario.add_argument('--output')
    competition = sub.add_parser('competition')
    competition.add_argument('input')
    competition.add_argument('--output');competition.add_argument('--evidence');competition.add_argument('--credibility')
    research_init = sub.add_parser('research-init')
    research_init.add_argument('brief')
    research_init.add_argument('--workspace',required=True)
    research_collect = sub.add_parser('research-collect')
    research_collect.add_argument('plan')
    research_collect.add_argument('--workspace',required=True)
    research_collect.add_argument('--public-access-confirmed',action='store_true')
    research_compile = sub.add_parser('research-compile')
    research_compile.add_argument('--workspace',required=True)
    research_compile.add_argument('--evidence')
    research_discover = sub.add_parser('research-discover')
    research_discover.add_argument('manifest')
    research_discover.add_argument('--workspace',required=True)
    research_discover.add_argument('--public-access-confirmed',action='store_true')
    research_discover.add_argument('--retry-unavailable',action='store_true')
    qs = sub.add_parser('competitor-queries')
    qs.add_argument('brief')
    qs.add_argument('--output')
    cs = sub.add_parser('competitor-scan')
    cs.add_argument('brief')
    cs.add_argument('--workspace',required=True)
    cs.add_argument('--public-access-confirmed',action='store_true')
    cs.add_argument('--retry-unavailable',action='store_true')
    cp = sub.add_parser('competitor-review-plan')
    cp.add_argument('scan')
    cp.add_argument('--run-id',required=True)
    cp.add_argument('--packages',nargs='+',required=True)
    cp.add_argument('--output')
    ch = sub.add_parser('competitor-history')
    ch.add_argument('reports',nargs='+')
    ch.add_argument('--min-days',type=int,default=7)
    ch.add_argument('--output')
    benchmark = sub.add_parser('benchmark')
    benchmark.add_argument('input')
    benchmark.add_argument('--output')
    sem = sub.add_parser('competitor-semantic-review')
    sem.add_argument('scan')
    sem.add_argument('review')
    sem.add_argument('--output')
    oi=sub.add_parser('open-init');oi.add_argument('scope');oi.add_argument('--workspace',required=True)
    od=sub.add_parser('open-discover');od.add_argument('--workspace',required=True);od.add_argument('--public-access-confirmed',action='store_true')
    oc=sub.add_parser('open-collect');oc.add_argument('shortlist');oc.add_argument('--workspace',required=True);oc.add_argument('--public-access-confirmed',action='store_true');oc.add_argument('--merge-round',action='store_true')
    osamp=sub.add_parser('open-sample');osamp.add_argument('evidence');osamp.add_argument('assignments');osamp.add_argument('--max-per-area',type=int,default=18);osamp.add_argument('--max-per-scope',type=int,default=6);osamp.add_argument('--output',required=True);osamp.add_argument('--receipt',required=True)
    oa=sub.add_parser('open-assess');oa.add_argument('scope');oa.add_argument('evidence');oa.add_argument('assignments');oa.add_argument('proposal');oa.add_argument('--output',required=True)
    op=sub.add_parser('open-promote');op.add_argument('report');op.add_argument('opportunity_id');op.add_argument('--run-id',required=True);op.add_argument('--output',required=True);op.add_argument('--allow-provisional',action='store_true')
    orf=sub.add_parser('open-refinement-plan');orf.add_argument('scope');orf.add_argument('assessment');orf.add_argument('--output',required=True)
    ob=sub.add_parser('open-benchmark');ob.add_argument('input');ob.add_argument('--output',required=True)
    ds=sub.add_parser('dossier',help='Compile a multidisciplinary planning dossier, not build authorization')
    ds.add_argument('evidence');ds.add_argument('prior');ds.add_argument('proposal')
    ds.add_argument('--output',required=True);ds.add_argument('--markdown',required=True)
    ds.add_argument('--decision-dir',help='Compile canonical 1.6 decision dossier and render from same gated model')
    ds.add_argument('--decision-plan',help='Optional v1 extension for job matrix, feature plan and review')
    ds.add_argument('--adaptive-state',help='Completed adaptive research checkpoint')
    ds.add_argument('--previous-decision',help='Prior canonical dossier for invalidation')
    mp=sub.add_parser('monitor-plan',help='Propose a one-time growth check; no registration yet')
    mp.add_argument('baseline');mp.add_argument('--title',required=True);mp.add_argument('--due-at')
    mp.add_argument('--min-days',type=int,default=7);mp.add_argument('--timezone',default='Asia/Tehran');mp.add_argument('--output',required=True)
    mr=sub.add_parser('monitor-receipt',help='Record native scheduler read-back, not create a scheduler')
    mr.add_argument('baseline');mr.add_argument('plan');mr.add_argument('receipt');mr.add_argument('--output',required=True)
    mx=sub.add_parser('monitor-run',help='Archive-only monitor interface. New scheduled work is disabled')
    mx.add_argument('baseline');mx.add_argument('plan');mx.add_argument('receipt');mx.add_argument('--workspace',required=True)
    mx.add_argument('--public-access-confirmed',action='store_true');mx.add_argument('--retry-unavailable',action='store_true')
    rq=sub.add_parser('report-quality',help='Versioned report QA receipt; no semantic score')
    rq.add_argument('report');rq.add_argument('--evidence');rq.add_argument('--output',required=True)
    rr=sub.add_parser('report-review',help='Validate host review bindings; no independent truth claim')
    rr.add_argument('report');rr.add_argument('evidence');rr.add_argument('review');rr.add_argument('--output',required=True)
    ai=sub.add_parser('adaptive-init',help='Plan a bounded host-backed research round; no network')
    ai.add_argument('config');ai.add_argument('--evidence');ai.add_argument('--output',required=True)
    ast=sub.add_parser('adaptive-step',help='Apply actual host retrieval receipt and issue next plan')
    ast.add_argument('state');ast.add_argument('response');ast.add_argument('--output',required=True)
    ae=sub.add_parser('adaptive-export',help='Export normalized evidence from sealed checkpoint')
    ae.add_argument('state');ae.add_argument('--output',required=True)
    dc=sub.add_parser('decision-compile',help='Render canonical dossier from a validated 1.5+ dossier')
    dc.add_argument('report');dc.add_argument('evidence');dc.add_argument('--decision-plan');dc.add_argument('--adaptive-state');dc.add_argument('--previous-decision');dc.add_argument('--output-dir',required=True)
    df=sub.add_parser('decision-diff',help='Compare dependency-bound canonical dossiers')
    df.add_argument('previous');df.add_argument('current');df.add_argument('--output',required=True)
    dr=sub.add_parser('decision-repair',help='Bounded repair queue handoff; no automatic semantic approval')
    dr.add_argument('previous');dr.add_argument('current');dr.add_argument('--attempt',type=int,required=True);dr.add_argument('--max-attempts',type=int,default=3);dr.add_argument('--output',required=True)
    cr=sub.add_parser('comprehensive',help='Schema 5 compatibility route. No fresh legacy dispatch')
    cr.add_argument('config');cr.add_argument('--workspace',required=True);cr.add_argument('--public-access-confirmed',action='store_true');cr.add_argument("--approve-plan");cr.add_argument("--choice")
    mr=sub.add_parser('market-research',help='Schema 5 staged research. Archive-only for older contracts')
    mr.add_argument('config');mr.add_argument('--workspace',required=True);mr.add_argument('--public-access-confirmed',action='store_true');mr.add_argument('--choice',help='Exact checkpoint-bound user choice JSON');mr.add_argument('--approve-plan',help='Explicit initial schema 5 resource-plan SHA-256');mr.add_argument('--cancel',action='store_true',help='Cancel before next eligible request')
    mr.add_argument('--reassess-pages',metavar='STATE_SHA256',help='Rebuild application roles locally on a paused, verified checkpoint. No authorization or network.')
    mr.add_argument('--fixtures',help='Schema-5 synthetic offline URL-response map; no network fallback')
    probe=sub.add_parser('market-review-probe',help='Retain local blank tabs offline. Does not prove store health.')
    probe.add_argument('--browser',required=True)
    probe.add_argument('--slots',type=int,required=True)
    probe.add_argument('--system-https',action='store_true',help='Pin the verified system TLS host offline')
    probe.add_argument('--transport-info',action='store_true',help='Include sanitized host identity for the conditional route gate')
    probe.add_argument('--expect-queue',required=True)
    drain=sub.add_parser('market-review-run',help='Resident serial host for a previously activated exact runtime plan')
    drain.add_argument('config')
    drain.add_argument('--browser',required=True)
    drain.add_argument('--workspace',required=True)
    drain.add_argument('--campaign-sha256',required=True)
    drain.add_argument('--public-access-confirmed',action='store_true',required=True)
    group=sub.add_parser('market-defer-group',help='Atomically defer the exact pending prefix without dispatch')
    group.add_argument('config');group.add_argument('--workspace',required=True)
    group.add_argument('--checkpoint',required=True);group.add_argument('--entries',required=True)
    df=sub.add_parser('market-defer-visible',help='Record loss of the next unreserved public tab or control, no dispatch')
    df.add_argument('config');df.add_argument('--workspace',required=True)
    df.add_argument('--checkpoint',required=True);df.add_argument('--listing',required=True)
    df.add_argument('--reason',required=True,choices=['tab_lost','control_changed','target_unavailable'])
    for name,info in [('market-index','Verify the journal and enroll or rebuild a trusted external head'),
                      ('market-materialize','Render a private report at a closed exact journal head')]:
        op=sub.add_parser(name,help=info)
        op.add_argument('--workspace',required=True)
        op.add_argument('--expect-chain',required=True)
        if name=='market-index':
            op.add_argument('--dry-run',action='store_true',help='Validate only, never create an index or grant')
    for verb in ('market-review-progress','market-review-close'):
        cp=sub.add_parser(verb,help='Inspect current coverage or close an idle campaign with no new dispatch')
        cp.add_argument('--workspace',required=True)
        if verb=='market-review-close':
            cp.add_argument('--checkpoint',required=True)
            cp.add_argument('--campaign-sha256',required=True)
    mh=sub.add_parser('market-host-next',help='Reserve one authorized host call under existing research budget')
    mh.add_argument('--expect-state', help='Exact current checkpoint from market-review-progress')
    mh.add_argument('--expect-action', help='Exact next task from market-review-progress')
    mh.add_argument('--campaign-sha256',help='Digest of the approved review campaign')
    mh.add_argument('config');mh.add_argument('--workspace',required=True);mh.add_argument('--public-access-confirmed',action='store_true')
    mc=sub.add_parser('market-host-commit',help='Commit actual host receipt into same checkpoint')
    mc.add_argument('--fixture-log',help='Separate private receipt from a pinned synthetic recorder')
    mc.add_argument('config');mc.add_argument('response');mc.add_argument('--workspace',required=True);mc.add_argument('--public-access-confirmed',action='store_true')
    pg=sub.add_parser('market-page-analysis',help='Read verified native pages locally. Never resumes or fetches.')
    pg.add_argument('--recover-records',type=int,help='Explicit local-only slots for held public rows in a sealed projection, output to a new directory')
    pg.add_argument('receipt');pg.add_argument('--approve-receipt',required=True);pg.add_argument('--output-dir',required=True)
    ma=sub.add_parser('market-analyze',help='Audit host topics after admission; preserve support/counter and hypothesis status')
    ma.add_argument('receipt');ma.add_argument('evidence');ma.add_argument('topics');ma.add_argument('--output',required=True)
    mn=sub.add_parser('market-narrow-preview',help='Compute offline scope impact without changing checkpoint')
    mn.add_argument('state');mn.add_argument('--package',action='append',required=True);mn.add_argument('--output',required=True)
    mi=sub.add_parser('market-intelligence',help='Validate cell adjudications against full profiled cohort and exact evidence');mi.add_argument('receipt');mi.add_argument('evidence');mi.add_argument('adjudications');mi.add_argument('--output',required=True)
    mw=sub.add_parser('market-wizard',help='Render sealed research choice text for the host');mw.add_argument('receipt')
    mp=sub.add_parser('market-plan',help='Offline initial envelope proposal; no authorization or network');mp.add_argument('config');mp.add_argument('--output')
    mp.add_argument('--workspace',help='Probe real local storage before proposing consent')
    me=sub.add_parser('market-estimate',help='Offline estimate from sealed checkpoint (legacy replay supported)');me.add_argument('state');me.add_argument('--output')
    mv=sub.add_parser('market-plan-verify',help='Recompute forecast against exact checkpoint');mv.add_argument('state');mv.add_argument('forecast');mv.add_argument('--output')
    mq=sub.add_parser('market-review-queue',help='Offline inventory of all reviewed public listings. No dispatch.')
    mq.add_argument('state');mq.add_argument('receipt');mq.add_argument('model')
    mq.add_argument('--expect-model',required=True);mq.add_argument('--output',required=True)
    ms=sub.add_parser('market-stage-plan',help='Offline exact per-stage/provider tranche proposal (schema 5)')
    ms.add_argument('state');ms.add_argument('--stage',action='append',dest='stages');ms.add_argument('--provider',action='append',dest='providers')
    for limit in ('requests','seconds','records','wall-seconds','model-seconds','retry-reserve'):ms.add_argument('--'+limit,type=int)
    ms.add_argument('--follow-up',choices=['priority','fifo'],help='Recheck uncertain listings, reserving their first review conditionally. FIFO is an offline control only.')
    ms.add_argument('--review-campaign',help='One-store scope, eligible IDs, actions, session capacity and absolute/elapsed cutoffs')
    ms.add_argument('--review-queue',help='Private evidence-bound inventory for --stage reviews')
    ms.add_argument('--expect-queue',help='Exact reviewed inventory digest')
    ms.add_argument('--action-limits',help='JSON seconds, wall_seconds, records, bytes for a single action')
    ms.add_argument('--route-health',help='Separate JSON attestation for a route after an unknown outcome')
    ms.add_argument('--resources',help='JSON source bytes, cards, rows, active and quarantine limits')
    ms.add_argument('--allocation',help='Exact stages/per_provider JSON allocations');ms.add_argument('--output',required=True)
    msv=sub.add_parser('market-stage-verify',help='Verify exact stage plan against its checkpoint; no contacts')
    msv.add_argument('state');msv.add_argument('plan');msv.add_argument('--output')
    maa=sub.add_parser('market-audit-authority',help='Read-only audit of a sealed schema-5 checkpoint; never authorizes resume')
    maa.add_argument('snapshot');maa.add_argument('--output',required=True)
    mrc=sub.add_parser('market-recover',help='Inspect durable history and explicitly repair a valid interrupted pointer')
    mrc.add_argument('--workspace',required=True);mrc.add_argument('--repair-pointer',action='store_true');mrc.add_argument('--release-stale-lock',action='store_true');mrc.add_argument('--output')
    msa=sub.add_parser('market-audit-snapshot',help='Read-only historical profile validity bridge; never recreates missing raw HTML')
    msa.add_argument('snapshot');msa.add_argument('--output',required=True)
    msc=sub.add_parser('market-scope-audit',help='Offline stratified scope audit; exact attestation can restore pending work without extra authority')
    msc.add_argument('--workspace',required=True);msc.add_argument('--response');msc.add_argument('--output')
    sw=sub.add_parser('sani-wizard',allow_abbrev=False,help='Offline chat media, adaptive HTML or accessible text');sw.add_argument('--receipt');sw.add_argument('--state',choices=['welcome','idle','research','thinking','waiting','evidence','complete','decision','blocked']);sw.add_argument('--output');sw.add_argument('--text-only',action='store_true');sw.add_argument('--no-mascot',action='store_true');sw.add_argument('--locale',choices=['fa','en'],default='fa')
    sw.add_argument('--gallery',action='store_true',help='Standalone local pose sampler, requires a new --output HTML file')
    sw.add_argument('--chat-media',help='New local .gif, .webp or .png for one chat message')
    sw.add_argument('--reduced-motion',action='store_true',help='Static image only, including exports')
    sw.add_argument('--previous-state',choices=['welcome','idle','research','thinking','waiting','evidence','complete','decision','blocked'],help='Skip duplicate poses in this conversation')
    sw.add_argument('--stage-plan',help='Preview a verified tranche against the current research receipt')
    sw.add_argument('--confirm-plan',help='Explicit SHA-256 of the reviewed plan, for a choice file only')
    sw.add_argument('--choice-output',help='New file outside the workspace for the exact approval. Does not dispatch.')
    mg=sub.add_parser('market-gate',help='Read and verify research admission before analysis')
    mg.add_argument('receipt');mg.add_argument('evidence');mg.add_argument('--output',required=True)
    for parser in (dc,ds):parser.add_argument('--market-receipt',help='Versioned research gate receipt; canonical draft binding')
    dv=sub.add_parser('decision-verify',help='Verify canonical root, dependencies and rendered output')
    dv.add_argument('directory');dv.add_argument('--output')
    rp=sub.add_parser('review-packet',help='Export private preregistered reviewer targets; no semantic approval')
    rp.add_argument('report');rp.add_argument('evidence');rp.add_argument('--seed',default='stabilization-v1');rp.add_argument('--limit',type=int,default=30);rp.add_argument('--output',required=True)
    ri=sub.add_parser('review-import',help='Import exact packet-bound review, without independence claims')
    ri.add_argument('report');ri.add_argument('evidence');ri.add_argument('packet');ri.add_argument('review');ri.add_argument('--output',required=True)
    for parser in (dc,ds):
        parser.add_argument('--delivery-stage',choices=['initial','deep','prd'])
        parser.add_argument('--backlog',help='Declared feature backlog JSON; required for deep/PRD delivery')
    nd=sub.add_parser('normalize-review-dates',help='Replay legacy date metadata into a separate derived ledger; never mutate original')
    nd.add_argument('input');nd.add_argument('--output',required=True);nd.add_argument('--receipt',required=True)
    bv=sub.add_parser('backlog-verify',help='Check exact external backlog against sealed canonical JSON')
    bv.add_argument('decision');bv.add_argument('backlog');bv.add_argument('--output',required=True)
    be=sub.add_parser('backlog-export',help='Export canonical feature projection (not proof of original declared scope)')
    be.add_argument('decision');be.add_argument('--output',required=True)
    cg=sub.add_parser('critical-gap-plan',help='Create a separate sealed adaptive web handoff for explicit unresolved jobs')
    cg.add_argument('decision');cg.add_argument('evidence');cg.add_argument('--budget',required=True);cg.add_argument('--job-id',action='append',required=True);cg.add_argument('--platform',default='unspecified');cg.add_argument('--output',required=True)
    shared=sub.add_parser('decision-share',help='Write only aggregate counts to a separate new directory')
    shared.add_argument('directory'); shared.add_argument('--output-dir',required=True)
    args = p.parse_args(argv)
    import uuid
    invocation_id=uuid.uuid4().hex
    def outcome(receipt):
        return {'command':args.cmd,'run_id':receipt.get('research_id'),'invocation_id':invocation_id,
                'outcome':receipt['coverage']['gate_status'],'reason':receipt.get('stop_reason'),
                'checkpoint_sha256':receipt.get('checkpoint_sha256'),'output_current':True,
                'evidence_disposition':receipt.get('evidence_disposition')}
    def projected(receipt,data):
        from hashlib import sha256
        write_output(data,args.output)
        write_output({**outcome(receipt),'artifact_sha256':sha256(Path(args.output).read_bytes()).hexdigest()})
        return 2
    try:
        for field in ('output','output_dir','decision_dir','markdown','choice_output'):
            if getattr(args,field,None):
                sio.checked(getattr(args,field))
        if args.cmd in delivery.COMMANDS:
            result = delivery.execute(args, load)
            write_output(result)
            return 2 if result.get('review_status') in ('route_hold','paused') else 0
        if args.cmd=='product-review':
            from .product_review import build
            write_output(build(args.directory,args.expect_manifest),args.output)
            return 0
        if args.cmd=='market-handoff-claim':
            from .handoff import claim
            write_output(claim(args.workspace,load(args.preflight)))
            return 0
        if args.cmd=='market-handoff-spend':
            from .handoff import spend
            write_output(spend(args.workspace,load(args.grant)))
            return 0
        if args.cmd=='sani-workflow':
            from .workflow_intake import intake as preview_intake
            from .presence import present
            preview=preview_intake(load(args.input))
            preview['presentation']=present('welcome' if preview['missing'] else 'thinking')
            write_output(preview)
            return 0
        if args.cmd=='handoff-diagnostic':
            from .handoff import diagnostic
            write_output(diagnostic(args.workspace,args.operation,load(args.input) if args.input else None))
            return 0
        if args.cmd=='sani-doctor':
            from .readiness import inspect
            if args.probe_browser and not args.browser:
                raise ValueError('choose a trusted browser for offline verification')
            if args.probe_https and not args.browser:
                raise ValueError('choose a trusted browser for offline verification')
            result=inspect(args.workspace,args.browser,args.probe_browser or args.probe_https)
            if args.probe_https:
                from .review_route import tls_check
                from .review_supervisor import local_browser
                if result['interactive']['check']!='PASS':
                    result['tls_control']={'status':'HOLD','reason':'local_capability','requests':0}
                else:
                    with local_browser(args.browser) as host:
                        result['tls_control']=tls_check(host)
                if result['tls_control']['status']!='PASS':
                    write_output(result)
                    return 2
            write_output(result)
            if result['http_plan']!='PLAN_READY':
                return 2
            return 2 if args.probe_browser and result['interactive']['check']!='PASS' else 0
        if args.cmd=='sani-browser-setup':
            from .browser_setup import prepare
            result=prepare(args.runtime,args.install,args.wheelhouse)
            write_output(result)
            return 2 if result['status']=='UNAVAILABLE' else 0
        if args.cmd=='market-coverage':
            from .coverage_view import read
            if args.output and sio.checked(args.output).is_relative_to(sio.checked(args.workspace)):
                raise ValueError('use a new output outside the case directory')
            write_output(read(args.workspace,with_presence=True),args.output)
            return 0
        if args.cmd=='host-capabilities':
            from .portable import inventory
            if args.browser=='auto':
                from .readiness import locate
                _,browser=locate('auto')
                result=inventory(browser)
                if browser is None:
                    result['routes']['playwright']['implementation']='UNAVAILABLE'
            else:
                result=inventory(args.browser)
            if args.workspace:
                try:
                    result['storage']=sio.probe(args.workspace)
                except (OSError,ValueError,RuntimeError) as exc:
                    result['storage'].update(workspace='UNAVAILABLE',error=type(exc).__name__,
                        system_code=getattr(exc,'winerror',None) or getattr(exc,'errno',None),
                        reason='Choose a private, writable local folder without links on NTFS or POSIX.')
                    write_output(result)
                    return 2
            write_output(result);return 0
        if args.cmd=='market-receipt':
            from .portable import lookup
            from .research110 import operator_state
            s=operator_state(sio.checked(args.workspace))
            if s['state_sha256']!=args.expect_checkpoint:raise ValueError('checkpoint changed')
            write_output(lookup(s,args.attempt));return 0
        if args.cmd in {'run','retry','open-discover','open-collect','competitor-scan','competitor-semantic-review','research-discover','research-collect','monitor-run'}:
            from .execution import archive_only
            archive_only()
        if args.cmd=='product-report':
            from .product_report import run as compile_product_report
            write_output(compile_product_report(args,load))
            return 0
        if args.cmd=='decision-share':
            from .sharing import export_shared
            write_output(export_shared(args.directory,args.output_dir))
            return 0
        if args.cmd=='critical-gap-plan':
            from .stabilization import critical_gap_plan
            if Path(args.output).resolve() in {Path(x).resolve() for x in (args.decision,args.evidence,args.budget)}:raise ValueError('cannot overwrite critical plan inputs')
            result=critical_gap_plan(load(args.decision),read_rows(args.evidence),load(args.budget),args.job_id,args.platform)
            write_output(result,args.output);return 0
        if args.cmd=='normalize-review-dates':
            from evidence import normalize_ingest_date,validate
            from .models import fingerprint
            paths=[Path(x).resolve() for x in (args.input,args.output,args.receipt)]
            if len(set(paths))!=3 or any(x.exists() for x in paths[1:]):raise ValueError('date replay needs new distinct output and receipt paths')
            old=read_rows(args.input);new=[normalize_ingest_date(r) for r in old]
            if any(validate(r) for r in new):raise ValueError('invalid normalized evidence; original untouched')
            changes=[{'evidence_id':a['evidence_id'],'before_sha256':fingerprint(a),'after_sha256':fingerprint(b),'published_at_before':a.get('published_at'),'published_at_after':b.get('published_at'),'date_metadata':b.get('date_metadata')} for a,b in zip(old,new) if a!=b]
            export_rows(new,args.output)
            write_output({'schema_version':1,'kind':'derived_date_replay','input_sha256':sha(args.input),'output_sha256':sha(args.output),'input_rows':len(old),'output_rows':len(new),'changed_rows':len(changes),'changes':changes,'previous_receipts_require_rebinding':bool(changes),'raw_preserved':True},args.receipt);return 0
        if args.cmd in ('backlog-export','backlog-verify'):
            from .models import fingerprint
            from .decision import section_hashes,SCHEMA
            from .stabilization import backlog_projection,verify_backlog
            inputs=[args.decision,getattr(args,'backlog',None)]
            if Path(args.output).resolve() in {Path(x).resolve() for x in inputs if x}:raise ValueError('cannot overwrite backlog inputs')
            d=load(args.decision)
            if d.get('schema_version')!=SCHEMA or d.get('receipt_sha256')!=fingerprint({k:v for k,v in d.items() if k!='receipt_sha256'}) or d.get('bindings')!=section_hashes(d['sections']):raise ValueError('invalid canonical receipt')
            features=d['sections']['features']
            result=backlog_projection(features) if args.cmd=='backlog-export' else verify_backlog(features,load(args.backlog))
            write_output(result,args.output);return 0
        if args.cmd in ('market-index','market-materialize'):
            from . import research110 as engine, verified_head
            from .durable_checkpoint import DurableCheckpointStore
            root=sio.checked(args.workspace)
            if args.cmd=='market-index':
                with engine.workspace_lock(root):
                    result=verified_head.enroll(DurableCheckpointStore(root/'checkpoints'),args.expect_chain,dry_run=args.dry_run)
            else:
                result=engine.materialize(root,args.expect_chain)
            write_output(result)
            return 0
        if args.cmd in ('market-review-probe','market-review-run'):
            from .review_supervisor import local_browser
            import sys as _sys
            if args.cmd=='market-review-run':
                from .research110 import operator_state
                from .review_runtime import policy
                state=operator_state(sio.checked(args.workspace))
                b=state['research110']['batches'][-1]
                if not (policy(b) and not state['inflight'] and state['status']=='host_required'
                        and b['approval']['plan_sha256']==args.campaign_sha256):
                    raise ValueError('requires exact, active unreserved runtime plan')
            with local_browser(args.browser) as host:
                if args.cmd=='market-review-probe':
                    if args.system_https:
                        from .system_browser import binding
                        binding(host,'system')
                    from .review_transit import host_info
                    result=host.probe(args.slots,args.expect_queue)
                    if args.transport_info:
                        from .models import fingerprint
                        info=host_info(host.browser,host.identity)
                        result.update(transport_host=info,transport_host_sha256=fingerprint(info))
                else:
                    def trace(event):
                        print(json.dumps(event,ensure_ascii=False),file=_sys.stderr,flush=True)
                    result=host.drain(load(args.config),sio.checked(args.workspace),confirmed=args.public_access_confirmed,
                                      approval=args.campaign_sha256,trace=trace)
            write_output(result)
            return 0
        if args.cmd=='market-defer-group':
            from .research110 import defer_visible_group
            write_output(defer_visible_group(load(args.config),sio.checked(args.workspace),args.checkpoint,load(args.entries)))
            return 0
        if args.cmd=='market-defer-visible':
            from .research110 import defer_visible
            write_output(defer_visible(load(args.config),sio.checked(args.workspace),args.checkpoint,args.listing,args.reason))
            return 0
        if args.cmd in ('market-review-progress','market-review-close'):
            from . import research110 as engine, review_campaign
            root=sio.checked(args.workspace)
            if args.cmd=='market-review-close':
                result=engine.close_campaign(root,args.campaign_sha256,args.checkpoint)
            else:
                result=review_campaign.progress(engine.operator_state(root))
            write_output(result)
            return 0
        if args.cmd in ('market-host-next','market-host-commit'):
            from .market_research import host_step
            root=sio.checked(args.workspace);inputs={Path(args.config).resolve()}
            if args.cmd=='market-host-commit':inputs.add(Path(args.response).resolve())
            log=getattr(args,'fixture_log',None)
            if log:
                if Path(log).resolve() in inputs:raise ValueError('separate recording required')
                inputs.add(Path(log).resolve())
            if inputs & {root/n for n in ('market-state.json','market-report.json','market-evidence.jsonl')}:raise ValueError('cannot overwrite research inputs')
            host_config=load(args.config)
            if host_config.get('schema_version')!=5:raise ValueError('legacy host route is archive-only; use a fresh schema-5 exact approved plan')
            expected=None
            if args.cmd=='market-host-next' and (args.expect_action or args.expect_state):
                if not args.expect_action or not args.expect_state:
                    raise ValueError('expected checkpoint and task must be supplied together')
                expected=(args.expect_state,args.expect_action)
            result=host_step(host_config,root,expected_action=expected,campaign_sha256=getattr(args,'campaign_sha256',None),source_log=load(log) if log else None,response=load(args.response) if args.cmd=='market-host-commit' else None,confirmed=args.public_access_confirmed)
            if args.cmd=='market-host-next' or result.get('idempotent'):write_output(result);return 0
            if result.get('schema_version')=='market-progress/1':
                write_output(result)
                return 2
            from .research_receipt import project
            from .sani_wizard import snapshot as wizard_snapshot
            from .coverage_view import summary as collection_summary
            summary_info={'public_coverage':collection_summary(result)} if result.get('native_page_analysis') else {}
            from .presence import present, signal
            summary_info['presentation']=present(signal(result))
            write_output(outcome(result)|summary_info|{'research_projection':project(result)}|{k:result[k] for k in ('status','stop_reason','used_requests','host_handoff')}|{'wizard':result.get('wizard'),**({'wizard_text':wizard_snapshot(result)['text']} if 'wizard_text' in result else {}),**({'workload_summary':{k:result['workload_plan'][k] for k in ('pdp_remaining_lower_bound','remaining_requests','remaining_engine_seconds','estimated_batches_by_operational_safety','feasible_inside_current_envelope')}} if 'workload_plan' in result else {})});return 2
        if args.cmd=='market-narrow-preview':
            from .market_research import preview_narrow
            if Path(args.output).resolve()==Path(args.state).resolve():raise ValueError('cannot overwrite checkpoint')
            write_output(preview_narrow(load(args.state),args.package),args.output);return 0
        if args.cmd=='market-page-analysis':
            from .page_analysis import export
            write_output(export(load(args.receipt),args.approve_receipt,args.output_dir,recover_records=args.recover_records))
            return 0
        if args.cmd=='market-analyze':
            from .market_research import analyze
            if Path(args.output).resolve() in {Path(x).resolve() for x in (args.receipt,args.evidence,args.topics)}:raise ValueError('cannot overwrite research inputs')
            receipt=load(args.receipt)
            return projected(receipt,analyze(receipt,read_rows(args.evidence),load(args.topics)))
        if args.cmd=='market-audit-snapshot':
            from .pdp_validity import audit_snapshot
            if Path(args.output).resolve()==Path(args.snapshot).resolve():raise ValueError('cannot overwrite historical snapshot')
            write_output(audit_snapshot(load(args.snapshot)),args.output);return 0
        if args.cmd=='market-scope-audit':
            from .research110 import scope_audit
            root=sio.checked(args.workspace)
            protected={root/n for n in ('market-state.json','market-report.json','market-evidence.jsonl')}
            if args.response and Path(args.response).resolve() in protected:raise ValueError('audit response must not be a research output')
            if args.output and (Path(args.output).resolve() in protected or args.response and Path(args.output).resolve()==Path(args.response).resolve()):raise ValueError('cannot overwrite scope audit inputs or state')
            result=scope_audit(root,load(args.response) if args.response else None)
            write_output(result,args.output);return 0
        if args.cmd=='market-audit-authority':
            from .retry_authority import audit_snapshot
            if Path(args.output).resolve()==Path(args.snapshot).resolve():raise ValueError('cannot overwrite historical checkpoint')
            result=audit_snapshot(load(args.snapshot));write_output(result,args.output)
            return 2 if result['authority_reconciliation_error'] or result['violations'] else 0
        if args.cmd=='market-recover':
            from .research110 import recover
            result=recover(args.workspace,release_stale_lock=args.release_stale_lock,repair_pointer=args.repair_pointer)
            write_output(result,args.output);return 0
        if args.cmd=='market-review-queue':
            from . import research110 as engine, review_queue
            dest=sio.checked(args.output)
            if dest.exists() or dest.is_relative_to(Path(args.state).resolve().parent):
                raise ValueError('use a new output outside the case directory')
            result=review_queue.inventory(engine.verify(load(args.state)),load(args.receipt),
                                          load(args.model),args.expect_model)
            write_output(result,args.output);return 0
        if args.cmd in ('market-stage-plan','market-stage-verify'):
            from . import research110 as research, staged_budget
            inputs=[args.state,getattr(args,'plan',None),getattr(args,'allocation',None),getattr(args,'resources',None)]
            inputs.extend(getattr(args,k,None) for k in ('review_queue','action_limits','route_health','review_campaign'))
            if args.output and Path(args.output).resolve() in {Path(x).resolve() for x in inputs if x}:raise ValueError('cannot overwrite stage-plan inputs')
            if getattr(args,'review_queue',None) and (sio.checked(args.output).exists() or Path(args.output).resolve().is_relative_to(Path(args.state).resolve().parent)):
                raise ValueError('use a new private plan outside the case')
            state=research.verify(load(args.state));entries=research.registry(state);tasks=research.pending(state)
            if args.cmd=='market-stage-verify':result=staged_budget.verify_proposal(state,entries,tasks,load(args.plan))
            else:
                selection={k:getattr(args,k) for k in ('follow_up','stages','providers','requests','seconds','records','wall_seconds','model_seconds','retry_reserve') if getattr(args,k,None) is not None}
                if args.resources:selection['resources']=load(args.resources)
                if args.allocation:selection['allocation']=load(args.allocation)
                if args.review_campaign and not args.review_queue:
                    raise ValueError('campaign requires a bound review queue')
                if args.review_queue or args.expect_queue:
                    from .review_campaign import defaults
                    if not args.providers or len(args.providers)!=1:
                        raise ValueError('review plan requires exactly one named store')
                    selection['review_campaign']=load(args.review_campaign) if args.review_campaign else defaults(args.providers[0])
                    from .review_queue import select
                    if not (args.review_queue and args.expect_queue):raise ValueError('queue and digest must be paired')
                    selection.update(select(load(args.review_queue),args.expect_queue))
                if args.action_limits:selection['action_limits']=load(args.action_limits)
                if args.route_health:selection['route_health']=load(args.route_health)
                result=staged_budget.proposal(state,entries,tasks,selection)
            write_output(result,args.output);return 0
        if args.cmd in ('market-plan','market-estimate','market-plan-verify'):
            from . import market_research as market, workload
            inputs=[getattr(args,k,None) for k in ('config','state','forecast')]
            if args.output and Path(args.output).resolve() in {Path(x).resolve() for x in inputs if x}:raise ValueError('cannot overwrite inputs')
            if args.cmd=='market-plan':
                result=market.plan(load(args.config))
                if args.workspace:
                    sio.require_ready(args.workspace)
                write_output(result,args.output)
                return 0
            state=market.verify(load(args.state))
            if state['schema_version']=='market-research-1.10-v1':
                from . import staged_budget
                forecast=staged_budget.estimate(state,market._registry(state),market._pending(state))
            else:forecast=workload.estimate(state,market._registry(state),market._pending(state))
            if args.cmd=='market-plan-verify':
                if load(args.forecast)!=forecast:raise ValueError('resource plan/checkpoint drift')
                write_output({'status':'verified','plan_sha256':forecast['plan_sha256'],'network_calls':0},args.output);return 0
            write_output(forecast,args.output);return 0
        if args.cmd=='sani-wizard':
            from .sani_wizard import render, snapshot
            if args.receipt and args.output and Path(args.receipt).resolve()==Path(args.output).resolve():raise ValueError('cannot overwrite research receipt')
            from .presence import export_media
            if args.gallery:
                if (not args.output or Path(args.output).suffix.lower()!='.html'
                        or any((args.receipt,args.state,args.text_only,args.no_mascot,args.stage_plan,
                            args.confirm_plan,args.choice_output,args.previous_state,args.chat_media))):
                    raise ValueError('gallery is a separate preview, use only --output, --locale and --reduced-motion')
                from .sani_gallery import gallery
                sio.write(Path(args.output),gallery(args.locale,args.reduced_motion))
                write_output(dict(status='gallery_created',path=args.output,network_calls=0,
                                  rendered_in_host=False,grants_authority=False))
                return 0
            if args.chat_media is not None and (not args.chat_media or args.output or args.text_only or args.no_mascot or
                    args.stage_plan or args.confirm_plan or args.choice_output):
                raise ValueError('chat media is a separate, read-only presentation mode')
            mode='text' if args.text_only or args.no_mascot else 'reduce' if args.reduced_motion else 'auto'
            view=snapshot(load(args.receipt) if args.receipt else None,state=args.state,
                          locale=args.locale,mode=mode,previous=args.previous_state)
            if args.chat_media:
                if args.receipt and sio.checked(args.chat_media).is_relative_to(sio.checked(args.receipt).parent):
                    raise ValueError('export media outside the receipt directory')
                export=export_media(view['presentation'], args.chat_media)
                write_output(view | export)
                return 0
            if args.stage_plan or args.confirm_plan or args.choice_output:
                from . import research110 as engine, staged_budget as sb
                if not args.stage_plan or not args.receipt or bool(args.confirm_plan)!=bool(args.choice_output):
                    raise ValueError('receipt and stage plan required, confirm-plan and choice-output must be paired')
                root=Path(args.receipt).resolve().parent
                if args.output and (Path(args.output).resolve().is_relative_to(root) or
                                    Path(args.output).resolve()==Path(args.stage_plan).resolve()):
                    raise ValueError('wizard preview must not overwrite research inputs')
                state=engine.verify(load(root/'market-state.json'))
                receipt=load(args.receipt)
                if receipt['checkpoint_sha256']!=sb.state_hash(state):
                    raise ValueError('stale wizard receipt')
                proposed=load(args.stage_plan)
                sb.verify_proposal(state,engine.registry(state),engine.pending(state),proposed)
                reviewed=proposed.get('selection',{}).get('review_set')
                if reviewed:
                    from .product_report import bind
                    if bind(receipt)!=reviewed['binding']:raise ValueError('different reviewed receipt')
                view['verified_tranche']=proposed
                targets=(proposed.get('public_review_scope',{}).get('targets') or proposed.get('pdp_scope',{}).get('tranche_targets')
                         or proposed.get('follow_up',{}).get('targets',[]))
                extra={}
                if proposed.get('public_review_scope'):
                    x=proposed['public_review_scope']
                    extra={k:x.get(k) for k in ('action_limits','eligible','model_sha256','queue_sha256','breadth_first','campaign','adaptive_forecast','scheduling')}
                    extra['route_health']=proposed['selection'].get('route_health',{})
                    extra['retry']=0
                    if x.get('campaign',{}).get('runtime'):
                        from .sani_wizard import campaign_preview
                        extra['review_preview']=campaign_preview(view,proposed)
                details=json.dumps(dict(**extra,targets=targets,limits=proposed['delta'],timing=proposed.get('active_time'),
                          plan_sha256=proposed['plan_sha256']),ensure_ascii=False,sort_keys=True)
                view['text']+='\n'+('پیش‌نمایش بدون هزینه و اجرا • ' if args.locale=='fa' else 'Preview only, zero dispatch • ')+details
                if args.confirm_plan:
                    dest=sio.checked(args.choice_output)
                    if (dest.exists() or args.confirm_plan!=proposed['plan_sha256'] or dest.is_relative_to(root)
                        or args.output and Path(args.output).resolve()==dest):
                        raise ValueError('exact reviewed digest and separate choice file required')
                    choice=dict(choice='continue',user_confirmed=True,checkpoint_sha256=sb.state_hash(state),
                                plan=proposed,plan_sha256=args.confirm_plan,delta=proposed['delta'])
                    write_output(choice,dest)
                    view['choice_saved']=True
            if args.text_only or not args.output:write_output(view);return 0
            sio.write(Path(args.output),render(view,mascot=not args.no_mascot));write_output({'status':'artifact_created','path':args.output,'state':view['state'],'network_calls':0,'rendered_in_host':False});return 0
        if args.cmd=='market-wizard':
            from .models import fingerprint
            receipt=load(args.receipt)
            if receipt.get('receipt_sha256')!=fingerprint({k:v for k,v in receipt.items() if k!='receipt_sha256'}) or receipt.get('schema_version') not in ('market-research-1.8-v1','market-research-1.9-v1','market-research-1.10-v1') or not receipt.get('wizard_text'):raise ValueError('no valid paused wizard in receipt')
            from .sani_wizard import snapshot as wizard_snapshot
            text=wizard_snapshot(receipt)['text']
            enc=getattr(sys.stdout,'encoding',None) or 'utf-8'
            try:text.encode(enc);print(text)
            except UnicodeEncodeError:write_output({'wizard_text':text})
            return 0
        if args.cmd=='market-intelligence':
            from .market_research import admission
            from .research_intelligence import adjudicate
            if Path(args.output).resolve() in {Path(x).resolve() for x in (args.receipt,args.evidence,args.adjudications)}:raise ValueError('cannot overwrite research inputs')
            receipt=load(args.receipt);rows=read_rows(args.evidence);scope=receipt['scope'];gate=admission(receipt,rows,scope['market'],scope['dataset'],scope['mode'])
            if gate['analysis_admission']!='draft_only':raise ValueError('research not released; user choice or host work pending')
            matrix=receipt['competition_landscape']
            if receipt.get('schema_version')=='market-research-1.10-v1':
                from .evidence_authority import validate_receipt
                matrix=validate_receipt(receipt,receipt['coverage']['rows'])
            return projected(receipt,adjudicate(matrix,receipt['coverage']['rows'],load(args.adjudications),receipt=receipt))
        if args.cmd=='market-gate':
            from .market_research import admission
            receipt=load(args.receipt);scope=receipt['scope']
            if Path(args.output).resolve() in {Path(args.receipt).resolve(),Path(args.evidence).resolve()}:raise ValueError('cannot overwrite research inputs')
            return projected(receipt,admission(receipt,read_rows(args.evidence),scope['market'],scope['dataset'],scope['mode']))
        if args.cmd=='market-research' or args.cmd=='comprehensive' and load(args.config).get('schema_version') in (2,3,4,5):
            from .market_research import run as market_run
            root=sio.checked(args.workspace);paths={Path(args.config).resolve()}
            choice=getattr(args,'choice',None)
            if choice:paths.add(Path(choice).resolve())
            if paths & {root/n for n in ('market-state.json','market-report.json','market-evidence.jsonl')}:raise ValueError('cannot overwrite research inputs')
            if getattr(args,'reassess_pages',None) is not None:
                if any((choice,args.fixtures,args.public_access_confirmed,args.approve_plan,args.cancel)):
                    raise ValueError('local projection cannot grant execution rights')
                from .research110 import reassess
                result=reassess(load(args.config),root,args.reassess_pages)
            elif getattr(args,'fixtures',None):
                from .research110 import run as staged_run, FixtureClock, FixtureTransport
                cfg=load(args.config)
                if cfg.get('schema_version')!=5:raise ValueError('--fixtures requires schema 5')
                simulation=FixtureClock();fixture=FixtureTransport(args.fixtures,simulation)
                result=staged_run(cfg,root,confirmed=args.public_access_confirmed,user_choice=load(choice) if choice else None,cancel_check=lambda:getattr(args,'cancel',False),approved_plan=getattr(args,'approve_plan',None),transport=fixture,clock=simulation,sleep=simulation.sleep,fixture=True)
            else:result=market_run(load(args.config),root,confirmed=args.public_access_confirmed,user_choice=load(choice) if choice else None,cancel_check=lambda:getattr(args,'cancel',False),approved_plan=getattr(args,'approve_plan',None))
            from .research_receipt import project
            if result.get('schema_version')=='market-progress/1':
                write_output(result)
                return 2
            from .sani_wizard import snapshot as wizard_snapshot
            from .coverage_view import summary as collection_summary
            summary_info={'public_coverage':collection_summary(result)} if result.get('native_page_analysis') else {}
            from .presence import present, signal
            summary_info['presentation']=present(signal(result))
            write_output(outcome(result)|summary_info|{'research_projection':project(result)}|{k:result[k] for k in ('status','stop_reason','used_requests','stage_attempts','provider_attempts','blocked_providers','unavailable_providers','host_handoff')}|{'coverage':{k:v for k,v in result['coverage'].items() if k not in ('rows','raw_and_retained','identity')},'wizard':result.get('wizard'),**({'wizard_text':wizard_snapshot(result)['text']} if 'wizard_text' in result else {}),**({'workload_summary':{k:result['workload_plan'][k] for k in ('pdp_remaining_lower_bound','remaining_requests','remaining_engine_seconds','estimated_batches_by_operational_safety','feasible_inside_current_envelope')}} if 'workload_plan' in result else {})});return 2
        if args.cmd=='comprehensive':
            from .comprehensive import run as comprehensive_run
            config_path=Path(args.config).resolve();root=sio.checked(args.workspace)
            if config_path in {root/'comprehensive-state.json',root/'comprehensive-report.json',root/'comprehensive-evidence.jsonl'}:raise ValueError('cannot overwrite research input')
            result=comprehensive_run(load(args.config),root,confirmed=args.public_access_confirmed)
            write_output({k:result[k] for k in ('status','execution_kind','actual_attempts','remaining_gaps','blocked_providers','stop_reason','used_requests','next')});return 2
        if args.cmd=='decision-verify':
            from .stabilization import verify_decision_directory
            if args.output and Path(args.output).resolve().parent==Path(args.directory).resolve():raise ValueError('verification output must be outside canonical directory')
            write_output(verify_decision_directory(args.directory),args.output);return 0
        if args.cmd in ('review-packet','review-import'):
            from .stabilization import reviewer_packet,import_review
            paths=[getattr(args,k,None) for k in ('report','evidence','packet','review')]
            if Path(args.output).resolve() in {Path(x).resolve() for x in paths if x}:raise ValueError('cannot overwrite review inputs')
            report=load(args.report);rows=read_rows(args.evidence)
            result=reviewer_packet(report,rows,seed=args.seed,limit=args.limit) if args.cmd=='review-packet' else import_review(report,rows,load(args.packet),load(args.review))
            write_output(result,args.output);return 2 if result.get('status')=='blocked' else 0
        if args.cmd in ('adaptive-init','adaptive-step','adaptive-export','decision-diff','decision-repair'):
            from . import adaptive as a
            from . import decision as d
            paths=[getattr(args,k,None) for k in ('config','state','response','evidence','previous','current')]
            if Path(args.output).resolve() in {Path(x).resolve() for x in paths if x}:raise ValueError('cannot overwrite input')
            if args.cmd=='adaptive-init':result=a.start(load(args.config),read_rows(args.evidence) if args.evidence else [])
            elif args.cmd=='adaptive-step':result=a.advance(load(args.state),load(args.response))
            elif args.cmd=='adaptive-export':
                from .analysis import unique_rows
                state=load(args.state);a.verify(state);export_rows(unique_rows(state['rows']),args.output);return 0
            elif args.cmd=='decision-diff':result=d.freshness(load(args.previous),load(args.current))
            else:result=d.repair_decision(load(args.previous),load(args.current),args.attempt,args.max_attempts)
            write_output(result,args.output);return 2 if result.get('status')=='blocked' else 0
        if args.cmd=='decision-compile':
            from .decision import build
            spec=delivery_spec(args)
            result=build(load(args.report),read_rows(args.evidence),spec,load(args.adaptive_state) if args.adaptive_state else None,load(args.previous_decision) if args.previous_decision else None)
            write_decision(result,args.output_dir,[args.report,args.evidence,args.decision_plan,args.adaptive_state,args.previous_decision,args.backlog,args.market_receipt])
            write_output({'invocation_id':invocation_id,'run_id':spec.get('market_receipt',{}).get('research_id'),
                          'command':args.cmd,'outcome':result['status'],'reason':'independent_review_required',
                          'output_current':True,'receipt_sha256':result['receipt_sha256'],'implementation_authorized':False})
            return 2 if result['status']=='blocked' else 0
        if args.cmd in ('report-quality','report-review'):
            from .report_quality import audit_report, review_report
            inputs={Path(x).resolve() for x in (args.report,args.evidence,getattr(args,'review',None)) if x}
            if Path(args.output).resolve() in inputs:raise ValueError('cannot overwrite review inputs')
            rows=read_rows(args.evidence) if args.evidence else []
            result=review_report(load(args.report),rows,load(args.review)) if args.cmd=='report-review' else audit_report(load(args.report),rows)
            write_output(result,args.output);return 2 if result['status']=='blocked' else 0
        if args.cmd in ('matrix','competition') and args.output and Path(args.output).resolve() in {Path(x).resolve() for x in (args.input,args.evidence,args.credibility) if x}:
            raise ValueError('cannot overwrite audit inputs')
        if args.cmd in ('credibility-audit','archive-credibility'):
            from .credibility import claim_audit, archive_review
            inputs={Path(args.input).resolve()}
            if args.cmd=='credibility-audit':inputs.add(Path(args.evidence).resolve())
            outputs={Path(args.output).resolve()}
            if args.cmd=='archive-credibility' and args.markdown:
                outputs.add(Path(args.markdown).resolve())
                if len(outputs)!=2:raise ValueError('JSON and Markdown outputs must differ')
            if inputs & outputs:raise ValueError('cannot overwrite audit inputs')
            if args.cmd=='credibility-audit':
                result=claim_audit(read_rows(args.evidence),load(args.input))
            else:
                result=archive_review(load(args.input))
                if args.markdown:sio.write(args.markdown,render_dossier(result))
            write_output(result,args.output);return 0
        if args.cmd == 'intake':
            write_output(intake(load(args.input)),args.output)
            return 0
        if args.cmd == 'monitor-plan':
            write_output(make_plan(load(args.baseline),title=args.title,due_at=args.due_at,min_days=args.min_days,timezone_name=args.timezone),args.output)
            return 0
        if args.cmd == 'monitor-receipt':
            baseline=load(args.baseline);plan=check_plan(baseline,load(args.plan))
            existing=load(args.output) if Path(args.output).exists() else None
            receipt=register_receipt(plan,load(args.receipt),existing)
            # Validating a previously registered identical receipt is read-only.
            if existing!=receipt:
                write_output(receipt,args.output)
            else:
                dest=sio.checked(args.output)
                with sio.directory(dest.parent) as fd:
                    if sio.regular(fd,dest.name) is None or load(dest)!=receipt:
                        raise ValueError('receipt changed during verification')
            return 0 if receipt['status'] in {'registered','manual'} else 2
        if args.cmd == 'monitor-run':
            report=run_monitor(load(args.baseline),load(args.plan),load(args.receipt),args.workspace,
                confirmed=args.public_access_confirmed,retry_unavailable=args.retry_unavailable)
            write_output({k:report[k] for k in ('plan_id','run_status','scheduler_status','target_count','listing_count','coverage','credibility_status','decision','verified_product_growth_count')})
            return 0 if report['run_status']=='complete_sample' else 2
        if args.cmd == 'dossier':
            prior=load(args.prior);proposal=load(args.proposal)
            if Path(args.output).resolve() == Path(args.markdown).resolve():
                raise ValueError('JSON and Markdown output paths must differ')
            inputs={Path(x).resolve() for x in (args.evidence,args.prior,args.proposal,args.decision_plan,args.adaptive_state,args.previous_decision,args.backlog) if x}
            if inputs & {Path(args.output).resolve(),Path(args.markdown).resolve()}:
                raise ValueError('cannot overwrite dossier inputs')
            if proposal.get('mode')=='feasibility':
                expected=prior.get('inputs_sha256',{}).get('evidence.jsonl')
                if expected and sha(args.evidence)!=expected:
                    raise ValueError('prior serialized evidence hash mismatch')
            rows=read_rows(args.evidence)
            result=validate_dossier(rows,prior,proposal,market_receipt=delivery_spec(args).get('market_receipt'))
            if proposal.get('mode')=='feasibility' and expected:
                result['gate']['prior_binding']='serialized_input_sha256_and_deterministic_audit'
                result['warnings']=[w for w in result['warnings'] if w!='prior_source_bytes_not_verified']
            from .report_quality import attach
            from .analysis import unique_rows
            attach(result,unique_rows(rows),'dossier')
            if any((args.decision_plan,args.adaptive_state,args.previous_decision,args.backlog,args.delivery_stage,args.market_receipt)) and not args.decision_dir:
                raise ValueError('canonical extensions require --decision-dir')
            canonical=None
            if args.decision_dir:
                from .decision import build
                canonical=build(result,rows,delivery_spec(args),load(args.adaptive_state) if args.adaptive_state else None,load(args.previous_decision) if args.previous_decision else None)
                write_decision(canonical,args.decision_dir,[args.evidence,args.prior,args.proposal,args.decision_plan,args.adaptive_state,args.previous_decision,args.backlog,args.market_receipt,args.output,args.markdown])
            write_output(result,args.output);sio.write(args.markdown,render_dossier(result))
            return 2 if result['gate']['status']=='blocked' or canonical is not None and canonical['status']=='blocked' else 0
        if args.cmd == 'open-benchmark':
            write_output(evaluate_open_benchmark(load(args.input)),args.output);return 0
        if args.cmd == 'open-refinement-plan':
            write_output(refinement_plan(load(args.scope),load(args.assessment)),args.output);return 0
        if args.cmd == 'open-init':
            write_output(open_init(load(args.scope),args.workspace));return 0
        if args.cmd == 'open-discover':
            r=open_discover(args.workspace,confirmed=args.public_access_confirmed);write_output(r)
            return 0 if all(a['status']=='sample' for a in r['areas']) else 2
        if args.cmd == 'open-collect':
            r=open_collect(args.workspace,load(args.shortlist),confirmed=args.public_access_confirmed,merge_round=args.merge_round);write_output(r)
            return 2 if any(j['status'] in ('blocked','invalid','unavailable','partial') for j in r['coverage']['jobs']) else 0
        if args.cmd == 'open-sample':
            rows,receipt=balanced_sample(read_rows(args.evidence),load(args.assignments),max_per_area=args.max_per_area,max_per_scope=args.max_per_scope)
            export_rows(rows,args.output);write_output(receipt,args.receipt);return 0
        if args.cmd == 'open-assess':
            rows=read_rows(args.evidence);assign=load(args.assignments)
            assign={r['evidence_id']:assign[r['evidence_id']] for r in rows}
            result=assess_open(load(args.scope),rows,assign,load(args.proposal))
            write_output(result,args.output);return 2 if result['report_quality']['status']=='blocked' else 0
        if args.cmd == 'open-promote':
            write_output(promote(load(args.report),args.opportunity_id,args.run_id,allow_provisional=args.allow_provisional),args.output);return 0
        if args.cmd == 'benchmark':
            write_output(evaluate_benchmark(load(args.input)),args.output)
            return 0
        if args.cmd == 'competitor-semantic-review':
            write_output(semantic_review(load(args.scan),load(args.review)),args.output)
            return 0
        if args.cmd == 'competitor-queries':
            brief=load(args.brief)
            write_output(queries_for(brief,brief.get('max_queries',20)),args.output)
            return 0
        if args.cmd == 'competitor-scan':
            r=run_scan(load(args.brief),args.workspace,confirmed=args.public_access_confirmed,retry_unavailable=args.retry_unavailable)
            write_output({k:r[k] for k in ('candidate_count','detail_count','blocked_stores','coverage','stop_reasons','monitor_recommendation')})
            return 0 if all(x['status']=='sample' for x in r['coverage']) else 2
        if args.cmd == 'competitor-review-plan':
            write_output(review_plan(load(args.scan),args.run_id,args.packages),args.output)
            return 0
        if args.cmd == 'competitor-history':
            write_output(history_report([load(p) for p in args.reports],args.min_days),args.output)
            return 0
        if args.cmd == 'research-discover':
            result=discover_workspace(args.workspace,load(args.manifest),public_access_confirmed=args.public_access_confirmed,retry_unavailable=args.retry_unavailable)
            write_output(result)
            return 2 if any(j['status'] in ('blocked','unavailable','invalid','unsupported') for j in result['jobs']) else 0
        if args.cmd == 'research-init':
            write_output(init_workspace(load(args.brief),args.workspace))
            return 0
        if args.cmd == 'research-collect':
            result=collect_workspace(args.workspace,load(args.plan),public_access_confirmed=args.public_access_confirmed)
            write_output(result)
            return 2 if any(j['status'] in ('unavailable','blocked','invalid','partial') for j in result['jobs']) else 0
        if args.cmd == 'research-compile':
            result=compile_workspace(args.workspace,evidence_path=args.evidence)
            write_output({k:result[k] for k in ('status','quality_status','missing_documents','invalid_documents')})
            return 2 if result['status'] != 'structurally_checked' else 0
        if args.cmd in ('run', 'retry'):
            if not args.public_access_confirmed:
                p.error('confirm public access and source terms before collection')
            with Ledger(args.db) as db:
                if args.cmd == 'run':
                    plan = Plan.load(load(args.plan))
                    result = execute(plan, db)
                else:
                    plan = db.plan(args.run_id)
                    n = db.retry_source(args.run_id, args.source)
                    result = execute(plan, db, source=args.source) if n else db.status(args.run_id)
                    result['retry_jobs_reset'] = n
                write_output(result)
                return 2 if any((j['status'] in ('unavailable', 'blocked', 'invalid', 'partial') for j in result['jobs'])) else 0
        if args.cmd in ('status', 'export', 'report'):
            with Ledger(args.db,readonly=True) as db:
                if args.cmd == 'export':
                    export_rows(db.rows(args.run_id), args.output)
                elif args.cmd == 'status':
                    write_output(db.status(args.run_id), args.output)
                else:
                    write_output({'coverage': db.status(args.run_id), 'audit': audit(db.rows(args.run_id))}, args.output)
            return 0
        if args.cmd in ('competition','matrix'):
            from .credibility import identity_audit,claim_audit,qualify_competition
            from .analysis import unique_rows
            data=load(args.input);rows=read_rows(args.evidence) if args.evidence else []
            from .evidence_authority import require_bound_inputs
            require_bound_inputs(rows)
            if audit(rows)['rejected']:raise ValueError('invalid evidence records')
            rows=unique_rows(rows)
            sidecar=load(args.credibility) if args.credibility else {'schema_version':1,'claims':[]}
            identity=identity_audit(rows,sidecar.get('identity_registry'))
            typed=claim_audit(rows,sidecar,identity)
            result=competitor_matrix(data,rows=rows,registry=sidecar.get('identity_registry'),ledger=typed) if args.cmd=='matrix' else qualify_competition(competition_score(data),identity,typed)
            write_output(result,args.output);return 0
        if args.cmd == 'scenario':
            write_output(scenario_model(load(args.input)), args.output)
            return 0
        rows = read_rows(args.evidence)
        result = {'rejected': audit(rows)['rejected']}
        if result['rejected']:
            raise ValueError('invalid evidence rows; audit before analysis')
        data = load(args.input)
        if args.cmd == 'annotate':
            result = summarize(rows, data)
        elif args.cmd == 'evaluate':
            result = evaluate(rows, data, load(args.prediction))
        elif args.cmd == 'agreement':
            result = agreement(rows,data,load(args.prediction))
        elif args.cmd == 'blueprint':
            result = product_blueprint(rows, data)
        else:
            result = scorecard(rows, data)
        write_output(result, args.output)
        return 0
    except (ValueError, TypeError, KeyError, OSError, AttributeError, IndexError, OverflowError, RuntimeError, ArithmeticError, sqlite3.Error) as exc:
        p.exit(2, json.dumps({'outcome':'rejected','command':args.cmd,'invocation_id':invocation_id,'run_id':None,'output_current':False,'reason':safe_error(exc), 'error_type':type(exc).__name__},ensure_ascii=True)+'\n')
if __name__ == '__main__':
    raise SystemExit(main())
