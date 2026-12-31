"""Private, local storage contract. No silent fallback when guarantees are missing."""
import os
from pathlib import Path
import secrets
import sys

if os.name == 'nt':
    from . import windows_io as _driver
    BACKEND = 'windows-ntfs'
else:
    from . import posix_io as _driver
    BACKEND = 'posix-dirfd'

checked = _driver.checked
directory = _driver.directory
mkdir = _driver.mkdir
remove = _driver.remove
move_bundle = _driver.move_bundle
discard = _driver.discard
regular = _driver.regular
publish = _driver.publish
read_bytes = _driver.read_bytes
private_dir = _driver.private_dir


def write(path, text, *, rotate=False):
    publish(path, text.encode('utf-8'), rotate=rotate)


def process_exited(pid):
    if type(pid) is not int or not 1 <= pid <= 0x7fffffff:
        raise ValueError('invalid lock owner')
    if os.name == 'nt':
        return _driver.process_exited(pid)
    if os.name != 'posix':
        raise OSError('owner liveness unknown')
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def inventory():
    return dict(backend=BACKEND, platform=sys.platform,
                directory_fsync=os.name == 'posix', workspace='UNKNOWN',
                requires_workspace_probe=True)


def probe(workspace):
    """Probe the exact volume with a disposable child. No authority or store traffic."""
    from .durable_checkpoint import DurableCheckpointStore, DurableLockError
    from . import verified_head
    root = checked(workspace)
    mkdir(root)
    if root == Path(root.anchor):
        raise ValueError('private workspace required')
    sample = root / ('.sani-probe-' + secrets.token_hex(16))
    mkdir(sample, exclusive=True)
    try:
        if not private_dir(sample):
            raise ValueError('private directory required')
        dest = sample / 'pointer'
        write(dest, 'one')
        try:
            write(dest, 'two')
        except FileExistsError:
            pass
        else:
            raise ValueError('immutable publication unavailable')
        if read_bytes(dest) != b'one':
            raise ValueError('immutable publication unavailable')
        write(dest, 'two', rotate=True)
        if read_bytes(dest) != b'two':
            raise ValueError('atomic rotation unavailable')
        # Check the configured trust boundary without enrolling any real state.
        verified_head._location(DurableCheckpointStore(root/'checkpoints'))
        with DurableCheckpointStore(sample/'checkpoints').lock():
            try:
                with DurableCheckpointStore(sample/'checkpoints').lock():
                    raise ValueError('exclusive locking unavailable')
            except DurableLockError:
                pass
        move_bundle(sample/'checkpoints', sample/'bundle')
    finally:
        discard(sample)
    return dict(inventory(), workspace='SUPPORTED', network_calls=0,
                grants_authority=False, verified=['private_creation', 'no_overwrite',
                'rotation', 'readback', 'single_writer', 'bundle_rename', 'cleanup'])


class StorageUnavailable(ValueError):
    """Refuse the operation without publishing a plan or spending a permit."""


def require_ready(root):
    try:
        probe(root)
    except (ValueError, RuntimeError, OSError) as exc:
        raise StorageUnavailable('storage unavailable') from exc
