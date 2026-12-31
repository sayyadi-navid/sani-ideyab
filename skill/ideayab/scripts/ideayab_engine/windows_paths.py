"""Lexical checks before any Win32 call, including on an absent destination."""
import re
from pathlib import PureWindowsPath

_RESERVED = re.compile(r'(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])$', re.I)


def local_path(value):
    # No UNC, device namespace, rooted-relative, drive-relative or alternate streams.
    text = str(value).replace('/', '\\')
    path = PureWindowsPath(text)
    if (not text or text.startswith('\\') or
            (path.drive and not re.fullmatch('[a-zA-Z]:', path.drive)) or
            bool(path.drive) != bool(path.root)):
        raise ValueError('local Windows path required')
    for part in path.parts[1 if path.drive else 0:]:
        if (part.endswith((' ', '.')) or
                any(ord(c) < 32 or c in '<>:"|?*' for c in part) or
                _RESERVED.fullmatch(part.split('.')[0].rstrip(' '))):
            raise ValueError('ambiguous Windows path')
    return path
