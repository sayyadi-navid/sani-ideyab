"""Exact byte reproduction for immutable journal-bound report bundles."""
import hashlib
import os
import re
import zlib
from . import secure_io as io
from .durable_checkpoint import CheckpointCorruption

FORMAT = 'compressed-parts/1'
SIZE = 256 * 1024
# Re-synchronize at document/receipt boundaries when a neighboring section grows.
BOUNDARY = re.compile(br'\n(?:  "[^"\n]{1,100}": |    \{\n|\{")')


def parts(data):
    pos=0
    while pos<len(data):
        end=min(pos+SIZE,len(data))
        at=BOUNDARY.search(data,pos+SIZE//4,end)
        if at:
            end=at.start()+1
        yield data[pos:end]
        pos=end


def _read(path, key):
    try:
        with io.directory(path.parent) as fd:
            meta=io.regular(fd,path.name)
            if meta is None or meta.st_size>SIZE*2:
                raise CheckpointCorruption('artifact block unavailable')
            with os.fdopen(os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd),'rb') as f:
                data=f.read(SIZE*2+1)
        decoder=zlib.decompressobj()
        item=decoder.decompress(data,SIZE+1)
        if (not decoder.eof or decoder.unused_data or not 0<len(item)<=SIZE
                or hashlib.sha256(item).hexdigest()!=key):
            raise CheckpointCorruption('artifact block drift')
        return item
    except (OSError,zlib.error) as exc:
        raise CheckpointCorruption('corrupt artifact block') from exc


def put(store, data):
    root=store.path/'artifact-blocks'
    io.mkdir(root)
    keys=[]
    for item in parts(data):
        digest=hashlib.sha256(item).hexdigest()
        path=root/digest
        if path.exists():
            if _read(path,digest)!=item:
                raise CheckpointCorruption('immutable artifact conflict')
        else:
            store._immutable(path,zlib.compress(item,3))
        keys.append(digest)
    return dict(bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),parts=keys)


def read(store,record):
    keys=record['parts']
    n=record['bytes']
    if not isinstance(keys,list) or type(n)!=int or not 0<=n<=2**31 or len(keys)>1+n//(SIZE//4):
        raise CheckpointCorruption('invalid artifact block map')
    data=bytearray()
    for key in keys:
        if not isinstance(key,str) or not re.fullmatch('[0-9a-f]{64}',key):
            raise CheckpointCorruption('invalid artifact digest')
        data.extend(_read(store.path/'artifact-blocks'/key,key))
        if len(data)>n:
            raise CheckpointCorruption('artifact length mismatch')
    if len(data)!=n or hashlib.sha256(data).hexdigest()!=record['sha256']:
        raise CheckpointCorruption('artifact reconstruction mismatch')
    return bytes(data)
