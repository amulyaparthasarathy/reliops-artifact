#!/usr/bin/env python3
"""P5 trusted worker: reuse complete-negative P6 reads, attest actual dispatch."""
import contextlib
import json
import sys
import common_phase


def main():
    attempted = False
    original = common_phase.post_once

    def once(client, text):
        nonlocal attempted
        if attempted:
            raise ValueError('phase write already spent')
        attempted = True
        return original(client, text)

    common_phase.post_once = once
    try:
        result = common_phase.main()
        if 'http_success' in result:
            result['write_attempted'] = attempted
        return result
    finally:
        common_phase.post_once = original


if __name__ == '__main__':
    with contextlib.redirect_stdout(sys.stderr):
        result = main()
    print(json.dumps(result, sort_keys=True))
