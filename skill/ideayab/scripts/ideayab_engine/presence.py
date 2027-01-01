"""Local chat media. No host calls, user data in assets or inferred authorizations."""
from hashlib import sha256
from importlib.resources import files
import json
from pathlib import Path
from urllib.parse import quote

from . import secure_io

STATIC = '355da7bb442fd03c1909f2440a2e170ffc4726d6e0479824bbc3733779f9c718'
MOTION = '5dcb4a3977d80bcb75a37a9cc2c01300a2c49ffb7d7f339b111b0390dd9931b9'
POSE = dict(welcome='wave', idle='idle', thinking='think', research='research',
            evidence='aha', complete='celebrate', waiting='rest',
            decision='concern', blocked='concern')


def verified(pose, fmt):
    """Pin both catalogs and every file. Resolve only closed, local names."""
    if pose not in POSE.values() or fmt not in ('gif', 'webp', 'png'):
        return None
    try:
        root = files('ideayab_engine').joinpath('sani_assets')
        static = fmt == 'png'
        index = root.joinpath('manifest.json' if static else 'motion.json').read_bytes()
        if sha256(index).hexdigest() != (STATIC if static else MOTION):
            return None
        row = json.loads(index)['files'][pose]
        item = row if static else row[fmt]
        name = f'{pose}.{fmt}'
        if item['file'] != name:
            return None
        data = root.joinpath(name).read_bytes()
        if len(data) == item['bytes'] and sha256(data).hexdigest() == item['sha256']:
            return item, data
    except (OSError, KeyError, ValueError, ModuleNotFoundError):
        return None


def signal(report):
    """Apply the authoritative gate before considering any presentation preference."""
    status = report['status']
    coverage = report['coverage']
    if (report.get('blocked_providers') or report.get('unavailable_providers')
            or report.get('stop_reason') in ('unknown_send_quarantined', 'interrupted_unknown')):
        return 'blocked'
    if status == 'awaiting_user' and report.get('delivery_policy'):
        return 'blocked' if coverage.get('gate_status') == 'BLOCKED' else 'idle'
    if status == 'draft_paused':
        return 'idle'
    if status in ('awaiting_user', 'narrowed_paused', 'stopped'):
        return 'blocked' if coverage.get('gate_status') == 'BLOCKED' else 'decision'
    if status == 'host_required':
        return 'waiting'
    if status == 'running':
        return 'research'
    if (status in ('complete', 'completed') and coverage.get('gate_status') == 'PASS'
            and coverage.get('gaps') == [] and coverage.get('rows')
            and not coverage.get('structural_gaps') and report.get('implementation_authorized') is False):
        return 'complete'
    return 'blocked'


def present(state, locale='fa', *, mode='auto', previous=None):
    """Host-neutral projection. Never inserted into a plan, receipt or grant."""
    pose = POSE[state]
    info = dict(schema='sani-presence/1', state=state, pose=pose, mode=mode,
                kind='text', rendered_in_host=False, grants_authority=False,
                network_calls=0, alternatives=[])
    if previous is not None and POSE[previous] == pose:
        return dict(info, reason='unchanged_pose')
    if mode == 'text':
        return dict(info, reason='text_preferred')
    static = verified(pose, 'png')
    if not static:
        return dict(info, reason='art_unavailable')
    info['alt'] = static[0]['alt_en' if locale == 'en' else 'alt_fa']
    for ext in (('png',) if mode == 'reduce' else ('gif', 'webp', 'png')):
        asset = static if ext == 'png' else verified(pose, ext)
        if asset:
            item = asset[0]
            info['alternatives'].append(dict(format=ext, sha256=item['sha256'],
                bytes=item['bytes'], skill_path='scripts/ideayab_engine/sani_assets/'+item['file'],
                frames=item.get('frames', 1), duration_ms=item.get('ms', 0), plays=item.get('plays', 1)))
    info['kind'] = 'inline_image'
    info['preferred'] = info['alternatives'][0]['format']
    return info


def export_media(info, destination):
    """Export a new file with the exact requested encoding. Never silently rename."""
    ext = Path(destination).suffix[1:].lower()
    if ext not in ('webp', 'gif', 'png'):
        raise ValueError('use a fresh .gif, .webp or .png file')
    available = {x['format']: x for x in info['alternatives']}
    if info['kind'] == 'text' or ext not in available:
        return dict(status='no_export', presentation=info)
    media = verified(info['pose'], ext)
    if not media or media[0]['sha256'] != available[ext]['sha256']:
        raise ValueError('media changed')
    path = secure_io.checked(destination)
    secure_io.publish(path, media[1])
    local = quote(path.as_posix(), safe='/:')
    return dict(status='media_created', format=ext, path=str(path),
                sha256=media[0]['sha256'], presentation=info,
                local_markdown=f"![{info['alt']}]({local})")
