"""Bounded length-prefixed UTF-8 JSON. Pipes only; no listeners."""
import os
import select
import struct
import time
from .contract import decode, encode


def wait(fd, write, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("frame deadline")
    ready = select.select([] if write else [fd], [fd] if write else [], [], remaining)
    if not (ready[0] or ready[1]):
        raise TimeoutError("frame deadline")


def read_exact(fd, count, deadline):
    result = bytearray()
    while len(result) < count:
        wait(fd, False, deadline)
        part = os.read(fd, count - len(result))
        if not part:
            raise EOFError("incomplete frame")
        result.extend(part)
    return bytes(result)


def receive(fd, limit, deadline):
    size = struct.unpack("!I", read_exact(fd, 4, deadline))[0]
    if not 0 < size <= limit:
        raise ValueError("frame limit")
    return decode(read_exact(fd, size, deadline))


def send(fd, value, limit, deadline):
    data = encode(value)
    if not 0 < len(data) <= limit:
        raise ValueError("frame limit")
    data = struct.pack("!I", len(data)) + data
    while data:
        wait(fd, True, deadline)
        size = os.write(fd, data[:4096])
        data = data[size:]
