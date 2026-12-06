#!/usr/bin/env python3
"""Verify the exact vendored chart tree and lock, without dependency upgrades."""

# Mandatory assertions must never disappear under -O or PYTHONOPTIMIZE.
if not __debug__:
    raise RuntimeError('Run P2 validators without Python optimization')

import hashlib
import json
import pathlib
import sys
import tarfile
import yaml

chart = pathlib.Path(sys.argv[1])
lock = json.loads(pathlib.Path(sys.argv[2]).read_text())
entries = [hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + str(p.relative_to(chart))
           for p in sorted(chart.rglob('*')) if p.is_file()]
assert hashlib.sha256(('\n'.join(entries)+'\n').encode()).hexdigest() == lock['chart_tree_sha256']
assert hashlib.sha256((chart/'Chart.lock').read_bytes()).hexdigest() == lock['chart_lock_sha256']
requirements = yaml.safe_load((chart/'Chart.lock').read_text())['dependencies']
actual = {}
for p in (chart/'charts').glob('*/Chart.yaml'):
    data = yaml.safe_load(p.read_text()); actual[data['name']] = str(data['version'])
for archive in lock['packaged_dependencies']:
    p = chart/'charts'/archive['file']
    assert hashlib.sha256(p.read_bytes()).hexdigest() == archive['sha256']
    with tarfile.open(p) as t:
        entry = t.getmember(archive['name']+'/Chart.yaml')
        data = yaml.safe_load(t.extractfile(entry))
        actual[data['name']] = str(data['version'])
assert actual == {r['name']: str(r['version']) for r in requirements}
print(f'Verified chart tree, upstream lock, and all {len(actual)} vendored dependencies')
