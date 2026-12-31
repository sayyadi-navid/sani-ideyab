"""Strictly positive shared export allowlist. Keep research and decisions private."""
from . import secure_io as sio
from pathlib import Path
import json
from .models import fingerprint
from .workflow import atomic_text
from .stabilization import verify_decision_directory

PRIVATE_FILES=('decision.json','PRD.md','PRD.html','features.csv','manifest.json')
SHARED_FILES=('summary.json','SUMMARY.md')

def export_shared(directory,output):
    source=Path(directory)
    result=verify_decision_directory(source)
    model=json.loads((source/'decision.json').read_text(encoding='utf-8'))
    if model.get('receipt_sha256')!=result['receipt_sha256']:
        raise ValueError('source changed after verification')
    target=Path(output)
    if target.exists() or target.is_symlink() or source.resolve() in target.resolve().parents:
        raise ValueError('new, separate shared directory required')
    # No user strings, links, raw hashes, identifiers or generated prose cross this boundary.
    parts=model['sections']
    matrix=parts['competition']['job_matrix']
    summary={'schema_version':1,'status':'private_draft_counts_only',
             'proposed_features':len(parts['features']['items']),
             'candidate_listings':len(matrix['competitors']),
             'unknown_cells':sum(c.get('status')=='unknown' for c in matrix['cells']),
             'semantic_review':'not_verified','implementation_authorized':False,
             'market_prevalence':None,'raw_material_included':False}
    sio.mkdir(target,exclusive=True)
    sio.write(target/SHARED_FILES[0],json.dumps(summary,indent=2)+'\n')
    text=('# خلاصهٔ آماری پیش‌نویس\n\n'
          f"تعداد قابلیت‌های پیشنهادی {summary['proposed_features']}، شمار نامزدها {summary['candidate_listings']} "
          f"و تعداد خانه‌های نامعلوم {summary['unknown_cells']} است.\n\n"
          'داوری معنایی مستقل و مجوز ساخت ثبت نشده است. تعمیم به بازار مجاز نیست.\n')
    sio.write(target/SHARED_FILES[1],text)
    return {'status':'aggregate_only','files':list(SHARED_FILES),'summary_sha256':fingerprint(summary)}

