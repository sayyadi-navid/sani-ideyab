"""Receipt-bound delivery. No inference of consent from optional analysis."""
import hashlib
import json
import secrets
from pathlib import Path

from . import product_report as product, report_pages as pages, secure_io as io
from .execution import require
from .models import fingerprint

FORMAT = 'sani-persian/2'
PDF = 'Discovery-PRD.fa.pdf'
HTML = 'Discovery-PRD.fa.html'


def file_id(data):
    return {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def verify_pdf(data, count):
    import pymupdf
    with pymupdf.open(stream=data, filetype='pdf') as doc:
        require(len(doc) == count and doc[0].get_image_info() and
                doc.metadata['title'] == 'سانی | پروندهٔ تصمیم محصول' and
                all(p.get_text().strip() for p in doc), 'report integrity failed')
        used = {e[0] for p in doc for e in p.get_fonts()}
        fonts = {doc.extract_font(x)[0] for x in used if doc.extract_font(x)[-1]}
        require(fonts, 'no embedded font')
        return dict(pages=len(doc), fonts=sorted(fonts),
                    illustrated_pages=sum(bool(p.get_image_info()) for p in doc))


def preflight(args):
    files = pages.assets(args.font_regular, args.font_bold, None)
    demo = [dict(part='آمادگی', title='سند فارسی سانی', sub='کنترل محلی',
                 blocks=[('note', 79, ('آزمون نمایش متن فارسی و اعداد ۱۲۳',))])]
    try:
        check = verify_pdf(pages.print_document(demo, files), 1)
    except RuntimeError as err:
        if str(err)=='optional PDF requires PyMuPDF':
            raise ValueError(str(err)) from None
        raise
    return dict(template=FORMAT,
                poses_sha256=[file_id(pages.illustration({'pose':k},files))['sha256']
                              for k in ('aha','research','think','concern')], assets_sha256=[file_id(f)['sha256'] for f in files],
                style='private' if args.font_regular else 'Vazirmatn', fonts=check['fonts'])


def evidence_ledger(receipt,diagnostics):
    cov=receipt['coverage']
    nat=receipt.get('native_page_analysis') or {}
    work=nat.get('worklist',{})
    from .review_candidates import pending_rows
    from .review_depth import surfaces
    pending=pending_rows(receipt.get('receipts',[]))
    return dict(**({'unconfirmed_response_texts':pending} if pending else {}),
                public_surfaces=surfaces(receipt),review_routes=diagnostics or {},listings=receipt['registry'],
                worklist=work.get('rows',[]),full=nat.get('complete_observations',[]),
                selected=[x for x in cov['rows'] if x.get('representation')==product.EXPERIENCE],
                evidence_sha256=cov['evidence_sha256'],coverage=work.get('coverage'),
                status=receipt['status'],stop_reason=receipt.get('stop_reason'))


def deliver(root, args, load, expected=None):
    """Use only the current authenticated projection. Never retry collection."""
    from .research110 import workspace_lock
    from .durable_checkpoint import DurableCheckpointStore
    with workspace_lock(root):
        store = DurableCheckpointStore(root/'checkpoints')
        bundle = store.verify_artifacts(require_current=True)
        data = store.artifact_bytes(bundle,'market-report.json')
        from .review_contract import loads
        receipt = loads(data.decode('utf-8'))
        digest = receipt['receipt_sha256']
        require(digest == fingerprint({k:v for k,v in receipt.items() if k!='receipt_sha256'})
                and (expected is None or expected == digest), 'receipt changed before delivery')
        require(receipt['status'] != 'running', 'unfinished checkpoint; reconcile before delivery')
        style = preflight(args)
        contract = receipt.get('delivery_policy')
        if contract:
            require(style == contract['report'], 'restore the approved font pair to deliver')
        editorial = load(args.plan) if getattr(args,'plan',None) else None
        if editorial is not None:
            require(editorial['binding']==product.bind(receipt), 'editorial plan belongs to another receipt')
        analysis = load(args.analysis) if getattr(args,'analysis',None) else None
        model = None
        from . import delivery_analysis as da
        if analysis is not None:
            model = da.build(receipt,analysis)
        from .review_route import report_status
        diagnostics=report_status(root,receipt)
        control_slots=sum(v['control_reserved'] for v in diagnostics.values())
        edition=getattr(args,'edition','decision') if model and model['proposal'].get('study') else 'archive'
        key = fingerprint(['product-study/1',FORMAT,digest,style,editorial,analysis,diagnostics,edition])
        dest = root/('report-'+key[:20])
        if not dest.exists():
            if editorial is not None:
                from types import SimpleNamespace
                opts = SimpleNamespace(output_dir=dest,receipt='receipt',expect_receipt=digest,
                        intake=None,prepare=False,diagnostics=diagnostics,plan='plan',pdf=True,mascot=None,
                        font_regular=args.font_regular,font_bold=args.font_bold)
                product.run(opts,lambda k: {'receipt':receipt,'plan':editorial}[k])
            else:
                from .decision_book import compile_book
                ledger=evidence_ledger(receipt,diagnostics)
                assets = pages.assets(args.font_regular,args.font_bold,None)
                require([file_id(f)['sha256'] for f in assets] == style['assets_sha256'], 'style changed')
                book,index,brief=compile_book(receipt,model,ledger,assets,edition=edition)
                content = {'decision-index.json':product.encoded(index),
                           'brief.fa.txt':brief.encode('utf-8'),PDF:pages.print_document(book,assets),
                           HTML:pages.html(book,assets).encode(),
                           'ledger.json':product.encoded(ledger)}
                if 'native_page_analysis' in receipt:
                    content['analysis-input.json']=product.encoded(da.template(receipt))
                if model:
                    content['planning-review.json']=product.encoded(model)
                check = verify_pdf(content[PDF],len(book))
                check.update(edition=edition,reading=index.get('inspection'))
                manifest = dict(binding=product.bind(receipt),schema_version=FORMAT,
                         outcome='advisory_only' if model else 'evidence_draft',
                         model_sha256=model['model_sha256'] if model else None, implementation_authorized=False,
                         style=style, inspection=check, files={k:file_id(v) for k,v in content.items()})
                stage = root/('.delivery-'+secrets.token_hex(12))
                io.mkdir(stage,exclusive=True)
                try:
                    for name, value in content.items():
                        io.publish(stage/name,value)
                    io.publish(stage/'manifest.json',product.encoded(manifest))
                    io.move_bundle(stage,dest)
                except BaseException:
                    if stage.exists():
                        io.discard(stage)
                    raise
        manifest = loads(io.read_bytes(dest/'manifest.json').decode('utf-8'))
        require(manifest['binding']==product.bind(receipt) and PDF in manifest['files']
                and HTML in manifest['files'], 'wrong report')
        for k,ident in manifest['files'].items():
            require(Path(k).name==k and file_id(io.read_bytes(dest/k))==ident,'report altered')
        pdf_bytes = io.read_bytes(dest/PDF)
        import pymupdf
        with pymupdf.open(stream=pdf_bytes,filetype='pdf') as doc:
            count = len(doc)
        if 'decision-index.json' in manifest['files'] and manifest['outcome']=='advisory_only':
            index=loads(io.read_bytes(dest/'decision-index.json').decode('utf-8'))
            from .product_study import CHAPTERS
            require(index['receipt']==digest and index['model']==manifest['model_sha256']
                    and count==index['page_count'] and
                    [x['title'] for x in index['chapters']]==list(CHAPTERS),
                    'edition does not match its decision graph')
            with pymupdf.open(stream=pdf_bytes,filetype='pdf') as doc:
                toc=[(label,page) for level,label,page in doc.get_toc() if level==1]
                require(toc[:4]==[(x['title'],x['page']) for x in index['chapters']],
                        'edition has lost chapter navigation')
                require(all(0<=a.get('page',-1)<count for p in doc for a in p.get_links()
                            if a['kind']==pymupdf.LINK_GOTO),'invalid PDF destination')
        result = verify_pdf(pdf_bytes,count)
        require(set(style['fonts'])<=set(result['fonts']), 'embedded font drift')
        return dict(delivery=manifest['outcome'],report_dir=str(dest),pdf=str(dest/PDF),
            brief=str(dest/'brief.fa.txt') if 'brief.fa.txt' in manifest['files'] else None,
            decision_index=str(dest/'decision-index.json') if 'decision-index.json' in manifest['files'] else None,
            html=str(dest/HTML),pdf_sha256=manifest['files'][PDF]['sha256'],
            inspected=result,receipt_sha256=digest,stage=receipt['status'],
            stop_reason=receipt.get('stop_reason'),used_requests=receipt['used_requests'],
            review_routes=diagnostics,control_slots_reserved=control_slots,
            charged_actions=receipt['used_requests']+control_slots,
            coverage_gate=receipt['coverage']['gate_status'],reviewed=editorial is not None or model is not None,
            model_sha256=manifest.get('model_sha256'),
            further_collection_authorized_by_report=False)

