#!/usr/bin/env python3
"""Trusted campaign elapsed anchor; never used for certificates or token expiry."""
import argparse
import json
import math
import os
import pathlib
import time


def sample():
    return {'boot_id': pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
            'wall': time.time(), 'monotonic': time.monotonic(),
            'boottime': time.clock_gettime(time.CLOCK_BOOTTIME)}


def elapsed(anchor, current):
    if anchor['boot_id'] != current['boot_id']:
        raise ValueError('campaign clock epoch changed; admissions closed')
    spans = [current[k]-anchor[k] for k in ('monotonic', 'boottime')]
    if min(spans) < 0:
        raise ValueError('elapsed clock regression; admissions closed')
    # BOOTTIME includes Linux suspend. A larger UTC delta is conservative for
    # host/VM suspension not reflected by its guest elapsed clocks. Never extend
    # a deadline to compensate for a backward UTC step.
    return max(*spans, current['wall']-anchor['wall'])


def now(path=None):
    path = path or os.environ.get('P4_CLOCK_ANCHOR')
    if not path:
        return time.time()  # Standalone offline helpers; campaign always anchors.
    anchor = json.loads(pathlib.Path(path).read_text())
    return anchor['wall'] + elapsed(anchor, sample())


def main():
    p = argparse.ArgumentParser(); p.add_argument('mode', choices=('start', 'now')); p.add_argument('path', type=pathlib.Path)
    a = p.parse_args()
    if a.mode == 'start':
        with a.path.open('x') as stream:
            json.dump(sample(), stream); stream.flush(); os.fsync(stream.fileno())
    print(math.floor(now(a.path)) if a.mode == 'start' else math.ceil(now(a.path)))


if __name__ == '__main__':
    main()
