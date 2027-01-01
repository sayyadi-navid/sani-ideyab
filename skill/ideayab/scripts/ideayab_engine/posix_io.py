"""Local single-owner publication. Fail closed without POSIX directory fds.

A caller can further confine *all* writes to IDEAYAB_OUTPUT_ROOT. Otherwise
an explicit absolute destination is its own grant. Never expand '..', resolve
a link, or open a named output for truncation. Internal pointers alone rotate.
"""
from contextlib import contextmanager
from pathlib import Path
import os
import stat
import secrets


def checked(name):
    path=Path(name)
    if '\\' in os.fspath(name) or '..' in path.parts or not all(
            f in os.supports_dir_fd for f in (os.open, os.mkdir, os.stat, os.unlink, os.link, os.rename, os.rmdir)
    ) or not all(hasattr(os, k) for k in ('O_NOFOLLOW', 'O_DIRECTORY', 'geteuid')):
        raise ValueError('unsafe or unsupported local output')
    path=path.absolute()
    root=os.environ.get('IDEAYAB_OUTPUT_ROOT')
    if root is not None and (not Path(root).is_absolute() or '..' in Path(root).parts or
                             not path.is_relative_to(Path(root))):
        raise ValueError('outside configured root')
    if any(p.is_symlink() for p in (path,*path.parents)):
        raise ValueError('symlink output denied')
    return path


@contextmanager
def directory(path, create=False):
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
    fd=os.open('/',flags)
    try:
        for part in checked(path).parts[1:]:
            if create:
                try:
                    os.mkdir(part,mode=0o700,dir_fd=fd)
                    os.fsync(fd)
                except FileExistsError:
                    pass
            nxt=os.open(part,flags,dir_fd=fd)
            os.close(fd)
            fd=nxt
        yield fd
    finally:
        os.close(fd)


def mkdir(path, *, exclusive=False):
    if exclusive:
        with directory(Path(path).parent,True) as parent:
            os.mkdir(Path(path).name,mode=0o700,dir_fd=parent)
            os.fsync(parent)
    else:
        with directory(path,True):
            pass


def remove(path, *, folder=False, missing=False, expected=None):
    path=checked(path)
    with directory(path.parent) as fd:
        try:
            if expected is not None and read_bytes(path, len(expected)) != expected:
                raise ValueError('lock ownership changed')
            (os.rmdir if folder else os.unlink)(path.name,dir_fd=fd)
            os.fsync(fd)
        except FileNotFoundError:
            if not missing:
                raise


def move_bundle(staging, final):
    src=checked(staging)
    dst=checked(final)
    if src.parent!=dst.parent or dst.exists():
        raise FileExistsError('bundle destination exists')
    with directory(src.parent) as parent:
        os.rename(src.name,dst.name,src_dir_fd=parent,dst_dir_fd=parent)
        os.fsync(parent)


def discard(staging):
    """Remove only our own plain staging files, anchored to open directories.

    Python 3.10 has no dir_fd argument for shutil.rmtree. No absolute path
    fallback is safe here, even for an otherwise empty probe directory.
    """
    def drop(parent, name):
        st = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
            raise ValueError('unsafe staging directory')
        child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            if not os.path.samestat(st, os.fstat(child)):
                raise ValueError('staging directory changed')
            for leaf in os.listdir(child):
                entry = os.stat(leaf, dir_fd=child, follow_symlinks=False)
                if stat.S_ISDIR(entry.st_mode):
                    drop(child, leaf)
                else:
                    regular(child, leaf)
                    os.unlink(leaf, dir_fd=child)
            if not os.path.samestat(st, os.stat(name, dir_fd=parent, follow_symlinks=False)):
                raise ValueError('staging directory changed')
            os.rmdir(name, dir_fd=parent)
            os.fsync(parent)
        finally:
            os.close(child)
    src = checked(staging)
    with directory(src.parent) as parent:
        drop(parent, src.name)


def regular(fd,name):
    try:
        st=os.stat(name,follow_symlinks=False,dir_fd=fd)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_uid!=os.geteuid():
        raise ValueError('unsafe local file')
    return st


def publish(path,payload,*,rotate=False,before=None,after=None):
    path=checked(path)
    with directory(path.parent) as fd:
        name=path.name
        if not rotate:
            # A competing publisher can still own a staging name for this inode
            # between link and unlink. Never open or trust an occupied destination.
            try:
                os.stat(name,dir_fd=fd,follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise FileExistsError('destination exists')
        else:
            regular(fd,name)
        tmp='.pending-'+secrets.token_hex(20)
        raw=os.open(tmp,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600,dir_fd=fd)
        try:
            with os.fdopen(raw,'wb') as out:
                out.write(payload)
                out.flush()
                os.fsync(out.fileno())
                identity=os.fstat(out.fileno())
            if before:
                before()
            with directory(path.parent) as live:
                if not os.path.samestat(os.fstat(live),os.fstat(fd)):
                    raise ValueError('destination directory changed')
            item=regular(fd,tmp)
            if not item or not os.path.samestat(item,identity):
                raise ValueError('staged output changed')
            if rotate:
                regular(fd,name)
                os.replace(tmp,name,src_dir_fd=fd,dst_dir_fd=fd)
            else:
                os.link(tmp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
                os.unlink(tmp,dir_fd=fd)
            os.fsync(fd)
            if after:
                after()
        finally:
            try:
                os.unlink(tmp,dir_fd=fd)
            except FileNotFoundError:
                pass


def private_dir(path):
    with directory(path) as fd:
        st = os.fstat(fd)
        return st.st_uid == os.geteuid() and not st.st_mode & 0o077


def read_bytes(path, limit=None):
    path = checked(path)
    with directory(path.parent) as fd:
        item = regular(fd, path.name)
        if item is None:
            raise FileNotFoundError(path.name)
        with os.fdopen(os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                               dir_fd=fd), 'rb') as f:
            if not os.path.samestat(item, os.fstat(f.fileno())):
                raise ValueError('persistence identity changed')
            data = f.read() if limit is None else f.read(limit + 1)
            if limit is not None and len(data) > limit:
                raise ValueError('oversized persistence file')
            return data
