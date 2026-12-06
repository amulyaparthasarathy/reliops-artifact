"""Bind a clean publication checkout or Git export to the tree actually in use."""

import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess


ARCHIVE_COMMIT = '$Format:%H$'
ARCHIVE_TREE = '$Format:%T$'
SELF = Path('scripts/portable/source_identity.py')


def object_id(kind, data):
    return hashlib.sha1(kind + b' ' + str(len(data)).encode() + b'\0' + data, usedforsecurity=False).digest()


def archive_tree(root, path, substitutions):
    entries = []
    for child in path.iterdir():
        relative = child.relative_to(root)
        info = child.lstat()
        if stat.S_ISDIR(info.st_mode):
            if child.name == '__pycache__' or relative in (Path('build'), Path('src/reliops_gateway.egg-info')):
                continue
            value = archive_tree(root, child, substitutions)
            if not value:
                continue
            mode, suffix = b'40000', b'/'
        elif stat.S_ISREG(info.st_mode):
            mode = b'100755' if info.st_mode & stat.S_IXUSR else b'100644'
            suffix, content = b'', child.read_bytes()
            if relative == SELF:
                for expanded, original in substitutions:
                    if content.count(expanded) != 1:
                        raise ValueError('ambiguous archive identity markers')
                    content = content.replace(expanded, original)
            value = object_id(b'blob', content)
        else:
            raise ValueError('unexpected file type in release export')
        name = os.fsencode(child.name)
        entries.append((name + suffix, mode + b' ' + name + b'\0' + value))
    return object_id(b'tree', b''.join(row for _, row in sorted(entries))) if entries else b''


def identify(root):
    root = Path(root).resolve(strict=True)
    if (root / '.git').exists():
        def git(*args):
            return subprocess.check_output(['git', '--no-optional-locks', '-C', root, *args], text=True,
                                           stderr=subprocess.DEVNULL, timeout=30).strip()
        if Path(git('rev-parse', '--show-toplevel')) != root or git('status', '--porcelain', '--untracked-files=all'):
            raise ValueError('expected an unmodified publication checkout')
        return git('rev-parse', '--verify', 'HEAD^{commit}')
    data = (root / SELF).read_bytes()
    replacements, identities = [], []
    for name, code in ((b'COMMIT', b'H'), (b'TREE', b'T')):
        prefix = b'ARCHIVE_' + name + b" = '"
        matches = re.findall(b'^' + re.escape(prefix) + b"([a-f0-9]{40})'$", data, re.MULTILINE)
        if len(matches) != 1:
            raise ValueError('missing Git archive identity; use git archive or a clean clone')
        identities.append(matches[0].decode())
        replacements.append((prefix + matches[0] + b"'", prefix + b'$' + b'Format:%' + code + b"$'"))
    commit, expected_tree = identities
    if archive_tree(root, root, replacements).hex() != expected_tree:
        raise ValueError('release export differs from its recorded Git tree (including executable modes)')
    return commit
