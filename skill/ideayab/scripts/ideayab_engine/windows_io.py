"""Local NTFS storage for a single-owner workspace. No shell, ACL edits or elevation.

Pin ancestors without delete sharing and reject reparse points. New objects get
a protected DACL at creation. Use the same non-shared file handle for writing,
flushing, identity validation and rename. File flush is not POSIX directory fsync.
"""
from contextlib import contextmanager, ExitStack
import ctypes as C
from ctypes import wintypes as W
from functools import lru_cache
import os
from pathlib import Path
import secrets
from types import SimpleNamespace
from .windows_paths import local_path

K = C.WinDLL("kernel32", use_last_error=True)
A = C.WinDLL("advapi32", use_last_error=True)
P, D, B, H, S = C.c_void_p, W.DWORD, W.BOOL, W.HANDLE, W.LPCWSTR
OUT = C.POINTER(P)


def _api(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.argtypes, fn.restype = args, result
    return fn


class Attributes(C.Structure):
    _fields_ = [('size', D), ('descriptor', P), ('inherit', B)]


class Info(C.Structure):
    _fields_ = [('attr', D), ('created', W.FILETIME), ('access', W.FILETIME),
                ('written', W.FILETIME), ('volume', D), ('high', D), ('low', D),
                ('links', D), ('id_hi', D), ('id_lo', D)]


class Rename(C.Structure):
    _fields_ = [('replace', D), ('root', H), ('length', D), ('name', W.WCHAR * 1)]


_open = _api(K, 'CreateFileW', H, S, D, D, P, D, D, H)
_close = _api(K, 'CloseHandle', B, H)
_info = _api(K, 'GetFileInformationByHandle', B, H, C.POINTER(Info))
_set = _api(K, 'SetFileInformationByHandle', B, H, D, P, D)
_flush = _api(K, 'FlushFileBuffers', B, H)
_write = _api(K, 'WriteFile', B, H, P, D, C.POINTER(D), P)
_read = _api(K, 'ReadFile', B, H, P, D, C.POINTER(D), P)
_create = _api(K, 'CreateDirectoryW', B, S, P)
_drive = _api(K, 'GetDriveTypeW', W.UINT, S)
_volume = _api(K, 'GetVolumeInformationW', B, S, P, D, P, P, P, W.LPWSTR, D)
_final = _api(K, 'GetFinalPathNameByHandleW', D, H, W.LPWSTR, D, D)
_long_path = _api(K, 'GetLongPathNameW', D, S, W.LPWSTR, D)
_short_path = _api(K, 'GetShortPathNameW', D, S, W.LPWSTR, D)
_process = _api(K, 'GetCurrentProcess', H)
_process_handle = _api(K, 'OpenProcess', H, D, B, D)
_wait = _api(K, 'WaitForSingleObject', D, H, D)
_free = _api(K, 'LocalFree', P, P)
_token = _api(A, 'OpenProcessToken', B, H, D, OUT)
_user = _api(A, 'GetTokenInformation', B, H, D, P, D, C.POINTER(D))
_string_sid = _api(A, 'ConvertSidToStringSidW', B, P, OUT)
_descriptor = _api(A, 'ConvertStringSecurityDescriptorToSecurityDescriptorW', B, S, D, OUT, P)
_security = _api(A, 'GetSecurityInfo', D, H, D, D, OUT, P, OUT, P, OUT)
_ace = _api(A, 'GetAce', B, P, D, OUT)
INVALID = P(-1).value
READ_ATTR, READ_CONTROL, DELETE = 0x80, 0x20000, 0x10000
READ, WRITE = 0x80000000, 0x40000000
BACKUP, NO_FOLLOW, REPARSE, DIRECTORY = 0x02000000, 0x00200000, 0x400, 0x10
FILE_SHARE_READ_WRITE, CREATE_NEW, OPEN_EXISTING = 3, 1, 3


def _check(ok):
    if not ok:
        raise C.WinError(C.get_last_error())


def _sid(ptr):
    value = P()
    _check(_string_sid(ptr, C.byref(value)))
    try:
        return C.wstring_at(value)
    finally:
        _free(value)


@lru_cache(maxsize=1)
def _identity():
    token, count = H(), D()
    _check(_token(_process(), 8, C.byref(token)))
    try:
        _user(token, 1, None, 0, C.byref(count))
        if not count.value:
            raise OSError('cannot inspect process token')
        buf = C.create_string_buffer(count.value)
        _check(_user(token, 1, buf, count, C.byref(count)))
        return _sid(P.from_buffer(buf).value)
    finally:
        _close(token)


@contextmanager
def _private():
    sid = _identity()
    desc = P()
    spec = f'O:{sid}D:P(A;OICI;FA;;;{sid})(A;OICI;FA;;;SY)'
    _check(_descriptor(spec, 1, C.byref(desc), None))
    try:
        yield C.byref(Attributes(C.sizeof(Attributes), desc, 0))
    finally:
        _free(desc)


def _owner(handle, private=False):
    owner, acl, desc = P(), P(), P()
    error = _security(handle, 1, 5 if private else 1, C.byref(owner), None,
                      C.byref(acl) if private else None, None, C.byref(desc))
    if error:
        raise C.WinError(error)
    try:
        if not owner.value or _sid(owner) != _identity():
            raise ValueError('unsafe local owner')
        if not private:
            return
        if not acl.value:
            raise ValueError('missing private ACL')
        # ACL.AceCount at offset 4. Only standard allow/deny ACEs.
        for i in range(C.c_ushort.from_address(acl.value + 4).value):
            ptr = P()
            _check(_ace(acl, i, C.byref(ptr)))
            kind = C.c_ubyte.from_address(ptr.value).value
            if kind == 1:  # DENY
                continue
            if kind != 0 or _sid(ptr.value + 8) not in {_identity(), 'S-1-5-18'}:
                raise ValueError('private owner-only trust directory required')
    finally:
        _free(desc)


def _disk(path):
    if not path.is_absolute() or _drive(path.anchor) != 3:
        raise ValueError('local NTFS volume required')
    name = C.create_unicode_buffer(64)
    flags = D()
    _check(_volume(path.anchor, None, 0, None, None, C.byref(flags), name, len(name)))
    if name.value.upper() != 'NTFS' or not flags.value & 8:
        raise ValueError('local NTFS volume required')


def _native(p):
    return '\\\\?\\' + str(p)


def _dos_leaf(api, path):
    result = C.create_unicode_buffer(32768)
    count = api(_native(path), result, len(result))
    if not 0 < count < len(result):
        raise ValueError('cannot validate directory spelling')
    return Path(result.value).name


def _directories(path):
    """Expand only proven DOS directory aliases, one component at a time.

    Windows can supply a short ancestor in TEMP. Never follow a junction, expand
    a file alias, accept a different parent or trust string expansion by itself.
    All subsequent opens still pin and compare the final handles.
    """
    parent = Path(path.anchor)
    for i, part in enumerate(path.parts[1:], 1):
        p = parent / part
        try:
            meta = p.lstat()
        except FileNotFoundError:
            return parent.joinpath(*path.parts[i:])
        if meta.st_file_attributes & REPARSE:
            raise ValueError('symlink output denied')
        if '~' in part and meta.st_file_attributes & DIRECTORY:
            name = _dos_leaf(_long_path, p)
            if name.casefold() != part.casefold():
                full = _leaf(parent, name)
                verified = full.lstat()
                if (verified.st_file_attributes & REPARSE or not meta.st_ino or
                        not os.path.samestat(meta, verified) or
                        _dos_leaf(_short_path, full).casefold() != part.casefold()):
                    raise ValueError('unexpected DOS directory identity')
                p = full
        parent = p
    return parent


def checked(name):
    value = os.fspath(name)
    local_path(value)
    path = Path(value).absolute()
    local_path(path)
    root = os.environ.get('IDEAYAB_OUTPUT_ROOT')
    if root is not None:
        top = Path(local_path(root))
        if not top.is_absolute():
            raise ValueError('absolute output root required')
        _disk(top)
        full = _directories(top)
        if path.parts[:len(top.parts)] not in (top.parts, full.parts):
            raise ValueError('outside configured root')
    _disk(path)
    path = _directories(path)
    if root is not None and path.parts[:len(full.parts)] != full.parts:
        raise ValueError('outside configured root')
    return path


def _meta(h, folder):
    item = Info()
    _check(_info(h, C.byref(item)))
    if (item.attr & REPARSE or bool(item.attr & DIRECTORY) != folder
            or (not folder and item.links != 1)):
        raise ValueError('unsafe Windows object')
    return SimpleNamespace(st_size=(item.high << 32) + item.low,
                           key=(item.volume, item.id_hi, item.id_lo))


@contextmanager
def _handle(path, access, *, folder=False, create=False, share=FILE_SHARE_READ_WRITE):
    # Ancestors stay pinned by directory() during all child operations.
    with ExitStack() as stack:
        sa = stack.enter_context(_private()) if create else None
        h = _open(_native(path), access | READ_ATTR, share, sa,
                  CREATE_NEW if create else OPEN_EXISTING, NO_FOLLOW | (BACKUP if folder else 0), None)
        if h == INVALID:
            raise C.WinError(C.get_last_error())
        stack.callback(_close, h)
        item = _meta(h, folder)
        expected = _native(path)
        actual = C.create_unicode_buffer(max(512, 2 * len(expected) + 2))
        size = _final(h, actual, len(actual), 0)
        if not 0 < size < len(actual) or Path(actual.value) != Path(expected):
            raise ValueError('unexpected Windows object identity')
        if access & READ_CONTROL:
            _owner(h)
        yield h, item


def _mkdir(path):
    with _private() as sa:
        _check(_create(_native(path), sa))


@contextmanager
def directory(path, create=False):
    path = checked(path)
    here = Path(path.anchor)
    with ExitStack() as stack:
        stack.enter_context(_handle(here, 0, folder=True))
        for part in path.parts[1:]:
            here /= part
            if create and not here.exists():
                try:
                    _mkdir(here)
                except FileExistsError:
                    pass
            stack.enter_context(_handle(here, 0, folder=True))
        yield here


def _leaf(parent, name):
    local_path(name)
    if not name or Path(name).name != name:
        raise ValueError('invalid child name')
    return parent / name


def mkdir(path, *, exclusive=False):
    path = checked(path)
    if exclusive:
        with directory(path.parent, True) as parent:
            _mkdir(_leaf(parent, path.name))
    else:
        with directory(path, True):
            pass


def private_dir(path):
    with directory(path) as folder:
        with _handle(folder, READ_CONTROL, folder=True) as (h, _):
            _owner(h, private=True)
    return True


def regular(fd, name):
    try:
        with _handle(_leaf(fd, name), READ_CONTROL) as (_, info):
            return info
    except FileNotFoundError:
        return None


def read_bytes(path, limit=None):
    path = checked(path)
    with directory(path.parent) as parent:
        with _handle(_leaf(parent, path.name), READ | READ_CONTROL, share=1) as (h, info):
            if limit is not None and info.st_size > limit:
                raise ValueError('oversized persistence file')
            return _contents(h, info.st_size)


def _contents(h, size):
    buf = C.create_string_buffer(min(1048576, max(size, 1)))
    data = bytearray()
    while len(data) < size:
        got = D()
        _check(_read(h, buf, min(size-len(data), len(buf)), C.byref(got), None))
        if not got.value:
            raise ValueError('short persistence read')
        data.extend(buf.raw[:got.value])
    return bytes(data)


def _rename(h, dest, replace):
    # FileRenameInfo with a full DOS path. Length is bytes, not code points.
    raw = str(dest).encode('utf-16-le')
    buf = C.create_string_buffer(C.sizeof(Rename) + len(raw) + 2)
    item = Rename.from_buffer(buf)
    item.replace, item.length = int(replace), len(raw)
    C.memmove(C.addressof(buf) + Rename.name.offset, raw, len(raw))
    _check(_set(h, 3, buf, len(buf)))


def _dispose(h):
    flag = B(1)
    _check(_set(h, 4, C.byref(flag), C.sizeof(flag)))


def publish(path, payload, *, rotate=False, before=None, after=None):
    path = checked(path)
    with directory(path.parent) as parent:
        dest = _leaf(parent, path.name)
        if regular(parent, dest.name) is not None and not rotate:
            raise FileExistsError('destination exists')
        tmp = parent / ('.pending-' + secrets.token_hex(20))
        with _handle(tmp, WRITE | READ_CONTROL | DELETE, create=True, share=0) as (h, info):
            moved = False
            try:
                view = memoryview(payload)
                while view:
                    block, count = view[:1048576].tobytes(), D()
                    _check(_write(h, block, len(block), C.byref(count), None))
                    if not count.value:
                        raise OSError('short persistence write')
                    view = view[count.value:]
                _check(_flush(h))
                if before:
                    before()
                if info.key != _meta(h, False).key:
                    raise ValueError('staged output changed')
                if rotate:
                    regular(parent, dest.name)
                _rename(h, dest, rotate)
                moved = True
            finally:
                if not moved:
                    _dispose(h)
        if after:
            after()


def move_bundle(staging, final):
    src, dst = checked(staging), checked(final)
    if src.parent != dst.parent or dst.exists():
        raise FileExistsError('bundle destination exists')
    with directory(src.parent):
        with _handle(src, DELETE | READ_CONTROL, folder=True) as (h, _):
            _rename(h, dst, False)


def remove(path, *, folder=False, missing=False, expected=None):
    path = checked(path)
    try:
        with directory(path.parent) as parent:
            access = READ_CONTROL | DELETE | (READ if expected is not None else 0)
            with _handle(_leaf(parent, path.name), access, folder=folder, share=0) as (h, info):
                if expected is not None and (info.st_size != len(expected) or
                                             _contents(h, info.st_size) != expected):
                    raise ValueError('lock ownership changed')
                _dispose(h)
    except FileNotFoundError:
        if not missing:
            raise


def discard(staging):
    # Each child is opened without following links. Never recurse via reparse points.
    def drop(p, folder):
        with _handle(p, READ_CONTROL | DELETE, folder=folder) as (h, _):
            if folder:
                for child in list(p.iterdir()):
                    drop(_leaf(p, child.name), bool(child.lstat().st_file_attributes & DIRECTORY))
            _dispose(h)
    path = checked(staging)
    with directory(path.parent):
        drop(path, True)


def process_exited(pid):
    # os.kill(pid, 0) on Windows would terminate a process.
    handle = _process_handle(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        if C.get_last_error() == 87:  # ERROR_INVALID_PARAMETER, absent PID
            return True
        raise OSError('owner liveness unknown')
    try:
        status = _wait(handle, 0)
        if status not in (0, 258):
            raise OSError('owner liveness unknown')
        return status == 0
    finally:
        _close(handle)
