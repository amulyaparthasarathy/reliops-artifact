#!/usr/bin/env python3
"""One finite read-only Redis capture via RESP, inside the trusted helper only.

No retry, scan cursor, EVAL, application write, unpause or external endpoint.
"""
import ipaddress
import json
import socket
import sys
import time


def require(value, reason):
    if not value: raise ValueError(reason)


def capture(host, seconds):
    require(ipaddress.ip_address(host).is_private and 0 < seconds <= 25, 'terminal Redis binding/deadline')
    deadline = time.monotonic()+seconds
    with socket.create_connection((host,6379),timeout=min(5,seconds)) as conn:
        stream = conn.makefile('rb')
        def read(depth=0):
            require(depth <= 2, 'unexpected Redis nesting')
            remaining = deadline-time.monotonic(); require(remaining > 0, 'Redis capture deadline')
            conn.settimeout(remaining)
            line = stream.readline(4096)
            require(line.endswith(b'\r\n'), 'partial Redis frame')
            kind,value = line[:1],line[1:-2]
            if kind == b':': return int(value)
            if kind == b'+': return value.decode()
            if kind == b'$':
                size=int(value);require(0 <= size <= 4096,'Redis bulk bound')
                result=stream.read(size+2);require(len(result)==size+2 and result[-2:]==b'\r\n','partial Redis bulk')
                return result[:-2].decode()
            if kind == b'*':
                size=int(value);require(0 <= size <= 14,'Redis array bound')
                return [read(depth+1) for _ in range(size)]
            raise ValueError('Redis native error/unexpected frame')
        def command(*args):
            raw=[str(a).encode() for a in args]
            conn.sendall(b'*'+str(len(raw)).encode()+b'\r\n'+b''.join(b'$'+str(len(a)).encode()+b'\r\n'+a+b'\r\n' for a in raw))
            return read()
        count=command('DBSIZE');require(type(count) is int and 0 <= count <= 6,'Redis key ceiling')
        keys=command('KEYS','*');require(isinstance(keys,list) and len(keys)==count and len(set(keys))==count,'Redis key capture mismatch')
        values={}
        for key in keys:
            kind=command('TYPE',key);require(kind=='zset','unexplained Redis content')
            cardinality=command('ZCARD',key);require(0 <= cardinality <= 6,'Redis member ceiling')
            members=command('ZRANGE',key,0,6,'WITHSCORES')
            values[key]={'type':kind,'cardinality':cardinality,'members':members}
        after=command('DBSIZE');require(after==count,'Redis count changed')
        return {'count_before':count,'count_after':after,'keys':keys,'values':values}


if __name__=='__main__':
    value=json.load(sys.stdin)
    print(json.dumps(capture(value['host'],value['seconds']),sort_keys=True))
