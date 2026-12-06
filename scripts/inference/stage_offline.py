#!/usr/bin/env python3
"""Copy an existing pinned provider closure; add only the new offline modules.
Never edits the source closure or reads credentials. No installation/network.
"""
import argparse
from pathlib import Path
import shutil

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('provider_runtime', type=Path)
p.add_argument('new_destination', type=Path)
a = p.parse_args()
if not (a.provider_runtime/'runtime/bin/python3').is_file() or a.new_destination.exists():
    p.error('existing staged provider runtime and absent destination required')
shutil.copytree(a.provider_runtime, a.new_destination, symlinks=True)
source = Path(__file__).resolve().parents[2]/'src/reliops/agent'
output = a.new_destination/'runtime/lib/python3.12/site-packages/reliops/agent'
for name in ('inference_profiles.py','inference_adapters.py','inference_transport.py','inference_worker.py'):
    shutil.copy2(source/name, output/name)
# NativeTranscript imports the unchanged shared receipt verifier.
shutil.copy2(source/'transcript.py', output/'transcript.py')
print('Staged synthetic-only provider worker. No live admission.')
