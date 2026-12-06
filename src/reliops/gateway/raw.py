"""Private bounded raw evidence; never returned through observation lookup."""
import os
import pathlib
import secrets
from .contract import digest, encode


class RawStore:
    def __init__(self, directory):
        self.path = pathlib.Path(directory) / "raw"
        self.path.mkdir(mode=0o700, exist_ok=True)
        self.size = sum(p.stat().st_size for p in self.path.iterdir())

    def reserve(self, amount=256*1024+32768):
        space = os.statvfs(self.path)
        if self.size + amount > 64*1024*1024 or space.f_bavail * space.f_frsize < amount + 1024*1024:
            raise OSError("raw evidence capacity")

    def __call__(self, method, path, status, data):
        record = encode({"method": method, "path": path, "status": status, "sha256": digest(data)}) + b"\n" + data
        if self.size + len(record) > 64 * 1024 * 1024:
            raise OSError("raw evidence capacity")
        name = self.path / (secrets.token_hex(16) + ".raw")
        descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "wb") as f:
            f.write(record)
            f.flush()
            os.fsync(f.fileno())
        self.size += len(record)
