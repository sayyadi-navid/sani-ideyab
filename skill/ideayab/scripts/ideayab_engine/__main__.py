"""CLI entrypoint for Ideayab."""
import argparse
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
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def write_output(data, path=None):
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    if path:
        dest = Path(path)
        temp = dest.with_name(dest.name + '.tmp')
        temp.write_text(text + '\n', encoding='utf-8')
        temp.replace(dest)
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
    dest = Path(path)
    temp = dest.with_name(dest.name + '.tmp')
    temp.write_text(''.join((json.dumps(r, ensure_ascii=False) + '\n' for r in rows)), encoding='utf-8')
    temp.replace(dest)

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--version', action='version', version=__version__)
    sub = p.add_subparsers(dest='cmd', required=True)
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
    mp=sub.add_parser('monitor-plan',help='Propose a one-time growth check; no registration yet')
    mp.add_argument('baseline');mp.add_argument('--title',required=True);mp.add_argument('--due-at')
    mp.add_argument('--min-days',type=int,default=7);mp.add_argument('--timezone',default='Asia/Tehran');mp.add_argument('--output',required=True)
    mr=sub.add_parser('monitor-receipt',help='Record native scheduler read-back, not create a scheduler')
    mr.add_argument('baseline');mr.add_argument('plan');mr.add_argument('receipt');mr.add_argument('--output',required=True)
    mx=sub.add_parser('monitor-run',help='Refresh exact cohort after scheduled date and compare')
    mx.add_argument('baseline');mx.add_argument('plan');mx.add_argument('receipt');mx.add_argument('--workspace',required=True)
    mx.add_argument('--public-access-confirmed',action='store_true');mx.add_argument('--retry-unavailable',action='store_true')
    rq=sub.add_parser('report-quality',help='Versioned report QA receipt; no semantic score')
    rq.add_argument('report');rq.add_argument('--evidence');rq.add_argument('--output',required=True)
    rr=sub.add_parser('report-review',help='Validate host review bindings; no independent truth claim')
    rr.add_argument('report');rr.add_argument('evidence');rr.add_argument('review');rr.add_argument('--output',required=True)
    args = p.parse_args(argv)
    try:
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
                if args.markdown:atomic_text(args.markdown,render_dossier(result))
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
            write_output(receipt,args.output)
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
            inputs={Path(x).resolve() for x in (args.evidence,args.prior,args.proposal)}
            if inputs & {Path(args.output).resolve(),Path(args.markdown).resolve()}:
                raise ValueError('cannot overwrite dossier inputs')
            if proposal.get('mode')=='feasibility':
                expected=prior.get('inputs_sha256',{}).get('evidence.jsonl')
                if expected and sha(args.evidence)!=expected:
                    raise ValueError('prior serialized evidence hash mismatch')
            rows=read_rows(args.evidence)
            result=validate_dossier(rows,prior,proposal)
            if proposal.get('mode')=='feasibility' and expected:
                result['gate']['prior_binding']='serialized_input_sha256_and_deterministic_audit'
                result['warnings']=[w for w in result['warnings'] if w!='prior_source_bytes_not_verified']
            from .report_quality import attach
            from .analysis import unique_rows
            attach(result,unique_rows(rows),'dossier')
            write_output(result,args.output);atomic_text(args.markdown,render_dossier(result))
            return 2 if result['gate']['status']=='blocked' else 0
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
            with Ledger(args.db) as db:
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
    except (ValueError, TypeError, KeyError, OSError) as exc:
        p.exit(2, f'ideayab: {exc}\n')
if __name__ == '__main__':
    raise SystemExit(main())
