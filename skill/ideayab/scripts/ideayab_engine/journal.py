"""Append-only journal codec. A blob is fsynced before its generation links it.
Every delta refers to one precise predecessor. Checkpoints bound replay distance.
No normal operation prunes the audit trail or restores authority from a copy.
"""
from hashlib import sha256
from pathlib import Path
import json
import os
import re
import stat
import zlib
from .models import canonical_json, fingerprint

CODEC = "ideayab-journal-v1"
INTERVAL = 64
LIMIT = 512 * 1024 * 1024

def changes(a,b,path=()):
    # State is detached JSON. No path is ever interpreted as a filesystem name.
    if a is b or (type(a) is type(b) and type(a) in (int,str,bool) and a == b) or (type(a) is type(b) is float and a.hex()==b.hex()):
        return
    if isinstance(a,dict) and isinstance(b,dict):
        for k in sorted(a.keys()-b.keys()):
            yield ['remove',path+(k,)]
        for k,v in b.items():
            if k not in a:
                yield ['put',path+(k,),v]
            else:
                yield from changes(a[k],v,path+(k,))
    elif isinstance(a,list) and isinstance(b,list):
        for i,(x,y) in enumerate(zip(a,b)):
            yield from changes(x,y,path+(i,))
        if len(b)!=len(a):
            yield ['tail',path,min(len(a),len(b)),b[len(a):]]
    else:
        yield ['put',path,b]

def apply(base,patch):
    for op,path,*args in patch:
        node=base
        if op=='tail':
            for x in path:
                node=node[x]
            start,items=args
            if type(start)!=int or start<0 or start>len(node) or not isinstance(node,list):
                raise ValueError('invalid sequence edit')
            node[start:]=items
        else:
            for x in path[:-1]:
                node=node[x]
            if op=='remove':
                del node[path[-1]]
            elif op=='put':
                node[path[-1]]=args[0]
            else:
                raise ValueError('unknown journal operation')
    return base

def encode(store,state,old,previous,generation,force=False):
    snapshot = old is None or generation % INTERVAL==0 or force
    obj=state if snapshot else list(changes(old,state))
    raw=canonical_json(obj).encode()
    if len(raw)>LIMIT:raise ValueError('journal block exceeds supported size')
    data=zlib.compress(raw,3)
    key=sha256(data).hexdigest()
    path=store.blobs_path/key
    if path.is_symlink():raise ValueError('unsafe blob')
    if not path.exists():
        store._immutable(path,data)
    elif not path.is_file() or path.read_bytes()!=data:
        raise ValueError('immutable blob conflict')
    return {'codec':CODEC,'snapshot':snapshot,'sha256':key,'length':len(raw),
            'base':previous,'operations':0 if snapshot else len(obj)}

def read(store,desc,base,previous):
    if desc.get('codec')!=CODEC or desc['base']!=previous or not re.fullmatch('[0-9a-f]{64}',desc['sha256']):
        raise ValueError('invalid journal link')
    path=store.blobs_path/desc['sha256']
    if store.blobs_path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError('unsafe journal blob')
    size=desc['length']
    if type(size)!=int or not 0<=size<=LIMIT:raise ValueError('invalid block size')
    with os.fdopen(os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)),'rb') as f:
        data=f.read(LIMIT+1)
    if sha256(data).hexdigest()!=desc['sha256']:raise ValueError('journal blob digest drift')
    stream=zlib.decompressobj()
    raw=stream.decompress(data,size+1)
    if len(raw)!=size or not stream.eof or stream.unused_data:raise ValueError('truncated or surplus journal block')
    obj=json.loads(raw)
    if desc['snapshot'] is True:
        if not isinstance(obj,dict):raise ValueError('invalid full checkpoint')
        return obj
    if base is None or len(obj)!=desc['operations']:raise ValueError('delta without base')
    return apply(base,obj)

