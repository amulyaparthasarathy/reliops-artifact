#!/usr/bin/env python3
"""Offline copy of an explicitly selected, source-verified pinned provider closure.

Never edits the accepted runtime. No dependency installation or credential access.
Use validate_compatibility.py to verify environment pins and package provenance too.
"""
import argparse
from pathlib import Path
import shutil
import sys


def stage(base, destination, root):
    base, destination, root = map(Path, (base, destination, root))
    if destination.exists() or not (base/'runtime/bin/python3').is_file():
        raise ValueError('absent destination and explicit staged provider required')
    package = base/'runtime/lib/python3.12/site-packages/reliops'
    for f in package.rglob('*.py'):
        original = root/'src/reliops'/f.relative_to(package)
        if not original.is_file() or f.read_bytes() != original.read_bytes():
            raise ValueError('inherited staged source mismatch')
    shutil.copytree(base, destination, symlinks=True)
    output = destination/'runtime/lib/python3.12/site-packages/reliops/agent'
    names = ['inference_profiles', 'inference_adapters', 'inference_transport', 'inference_worker', 'transcript',
             'compatibility_contract', 'compatibility_budget', 'compatibility_transport', 'compatibility_worker']
    for name in names:
        shutil.copy2(root/'src/reliops/agent'/f'{name}.py', output/f'{name}.py')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('provider_runtime', type=Path)
    p.add_argument('new_destination', type=Path)
    a = p.parse_args()
    stage(a.provider_runtime, a.new_destination, Path(__file__).resolve().parents[2])
    print('Staged fresh compatibility worker; accepted closure unchanged; no live admission.')
