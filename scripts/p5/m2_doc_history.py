"""Reproduce the retired cohort with its actual immutable source and runtime.

Mounts only saved project source over the original paths. The original plan,
receipts and private evidence are not rewritten. Network access is disabled.
Historical ledger readers open existing files for locking but do not append.
"""
import json
import os
from pathlib import Path
import subprocess
from m12_plan import bound, digest, need, ROOT

VERSION = 'm2-doc-historical-source-v1'


def verify_sources(reference, old_plan):
    record = json.loads(bound(reference).read_bytes())
    need(record['version'] == VERSION and record['commit'] == 'a453d4054a48f9e5c40535312fcba04fe36f4eec',
         'M2-DOC historical source identity')
    mounts = record['mounts']
    need(str(ROOT) in mounts, 'historical checkout mount absent')
    for original, archive in mounts.items():
        need(Path(original).is_absolute() and Path(archive).is_absolute()
             and not Path(archive).is_symlink(), 'historical mount path')
    checked = 0
    for name, item in old_plan['closure'].items():
        matches = [(original, archive) for original, archive in mounts.items()
                   if Path(name).is_relative_to(original)]
        if not matches: continue
        need(len(matches) == 1, 'overlapping historical mounts')
        original, archive = matches[0]
        path = Path(archive) / Path(name).relative_to(original)
        need(path.is_file() and digest(path.read_bytes()) == item['sha256'],
             'historical executable source changed: ' + name)
        checked += 1
    need(checked > 100, 'historical executable coverage missing')
    return record


def replay(source_ref, plan_ref, output):
    old = json.loads(bound(plan_ref).read_bytes())
    record = verify_sources(source_ref, old)
    driver = '''import json,pathlib,sys,importlib.util
sys.path[:0]=[sys.argv[1]+'/src',sys.argv[1]+'/scripts/p5']
p=json.loads(pathlib.Path(sys.argv[2]).read_bytes())
spec=importlib.util.spec_from_file_location('original_admission',sys.argv[1]+'/scripts/m2/admit.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
result=m.aggregate(p['batch_root'],p['candidate'],p['owner'],p)
from task_budget import audit
from production_preactivation import save
save(pathlib.Path(sys.argv[3]),{'admission':result,'accounting':audit(p)})
'''
    command = ['/usr/bin/bwrap', '--die-with-parent', '--unshare-net', '--bind', '/', '/']
    for original, archive in record['mounts'].items():
        command += ['--ro-bind', archive, original]
    command += [old['python'], '-B', '-c', driver, str(ROOT), plan_ref['path'], str(output)]
    env = {'PATH': '/usr/bin:/bin', 'HOME': old['azure_context']['home'],
           'PYTHONNOUSERSITE': '1', 'PYTHONDONTWRITEBYTECODE': '1'}
    subprocess.run(command, env=env, check=True, timeout=900)
    return json.loads(Path(output).read_bytes())
