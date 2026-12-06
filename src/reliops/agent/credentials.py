"""Provider-worker-only, non-executing parser for one designated credential file."""
import os
import re
import stat
from pathlib import Path


def inspect_path(path):
    path = Path(path).absolute()
    # Check every component without resolving through a suspicious symlink.
    for ancestor in (path, *path.parents):
        if stat.S_ISLNK(ancestor.lstat().st_mode):
            raise ValueError("credential path symlink")
    parent, item = path.parent.stat(), path.stat()
    if (parent.st_uid != os.getuid() or stat.S_IMODE(parent.st_mode) != 0o700 or
            item.st_uid != os.getuid() or stat.S_IMODE(item.st_mode) != 0o600 or
            not stat.S_ISREG(item.st_mode) or item.st_nlink != 1 or item.st_size > 4096):
        raise ValueError("credential path permissions/type")
    return path


def read_key(path, *, assignment='OPENROUTER_API_KEY'):
    """Call only in the isolated provider worker; never log input or exceptions."""
    if assignment not in ('OPENROUTER_API_KEY', 'OPENAI_API_KEY'):
        raise ValueError('credential assignment forbidden')
    path = inspect_path(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("credential file changed")
        raw = os.read(fd, 4097)
        if len(raw) > 4096:
            raise ValueError("credential file limit")
        values = []
        for line in raw.decode("ascii").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if not line.startswith(assignment+'='):
                raise ValueError("credential assignment invalid")
            values.append(line[len(assignment)+1:])
        if len(values) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]{16,256}", values[0]):
            raise ValueError("credential value invalid")
        return values[0]
    except (UnicodeError, OSError):
        raise ValueError("credential file unreadable") from None
    finally:
        os.close(fd)
