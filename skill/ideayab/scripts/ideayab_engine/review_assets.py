"""Bind lazy assets to the same deployment already served by the verified page."""
import re
from urllib.parse import urlsplit
from html.parser import HTMLParser
from hashlib import sha256

_ASSET=re.compile(r'(/assets/[a-zA-Z0-9._-]{1,40}/([a-zA-Z0-9_-]{8,128})/_next/static/)'
                  r'(chunks|css)/([a-zA-Z0-9_.@~()/\[\]-]{1,480})\.(js|mjs|css)')


def signature(p,kind):
    # Next emits literal bracketed directory names as percent-encoded
    # segments. Decode only the two brackets in a whole dynamic segment
    # for validation. The browser's original bytes are still requested.
    path=re.sub(r'(?<=/)%5[Bb]([a-zA-Z_][a-zA-Z0-9_-]{0,63})%5[Dd](?=/)',r'[\1]',p.path)
    match=_ASSET.fullmatch(path)
    if not match or p.query!='dpl='+match[2] or p.fragment or p.username or p.password:
        return None
    if any(segment in ('','.','..') for segment in p.path.split('/')[1:]):
        return None
    if (kind,match[3],match[5]) not in {('script','chunks','js'),('script','chunks','mjs'),
                                       ('stylesheet','css','css')}:
        return None
    return sha256(match[1].encode('ascii')).hexdigest()


class Releases(HTMLParser):
    def __init__(self):
        super().__init__()
        self.versions=set()
    def handle_starttag(self, tag, attrs):
        sources=[value for k,value in attrs if k=='src']
        if tag!='script' or len(sources)!=1 or not sources[0]:return
        src=sources[0]
        if len(src)>2048 or not src.isascii() or re.search(r'[\x00-\x20\x7f\\#]',src):return
        if not src.startswith(('/assets/','https://cafebazaar.ir/assets/')):return
        k=signature(urlsplit(src),'script')
        if k:self.versions.add(k)


def stamp(body):
    if not body or len(body)>8_000_000:return None
    doc=Releases()
    try:
        doc.feed(body.decode('utf-8'))
        doc.close()
    except (ValueError,AssertionError,RecursionError):return None
    return next(iter(doc.versions)) if len(doc.versions)==1 else None
