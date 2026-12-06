#!/usr/bin/env python3
"""Reproducible offline checks with an explicit clean environment and no downloads.

Inputs: new private output directory and verified existing candidate-16 dependency/
role cache. Side effects: disposable staging, wheel build/install, synthetic tests,
local TLS fixtures and logs. This is reused-dependency validation, not clean install.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import zipfile


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    p.add_argument('--baseline', type=Path, required=True)
    p.add_argument('--focused', action='store_true')
    a = p.parse_args()
    root = Path(__file__).resolve().parents[2]
    out = a.output.absolute()
    out.mkdir(mode=0o700)
    (out/'empty-home').mkdir(mode=0o700)
    env = {'PATH': '/usr/bin:/bin', 'HOME': str(out/'empty-home'), 'PYTHONDONTWRITEBYTECODE': '1',
           'PYTHONPATH': str(root/'src'), 'PIP_CONFIG_FILE': '/dev/null'}
    for variable, child in [('P3_CLIENT_RUNTIME', 'client'), ('P3_GATEWAY_RUNTIME', 'gateway'),
                            ('P6_ACTOR_RUNTIME', 'actor'), ('P6_PROVIDER_RUNTIME', 'provider')]:
        env[variable] = str(a.baseline/child)
    env.update(P6_TEST_INVENTORY=str(root/'tests/fixtures/synthetic-endpoint-contract.json'),
               P2_RENDER=str(a.baseline/'preparation/rendered.yaml'), INFERENCE_OFFLINE_RUNTIME=str(out/'provider'),
               COMPATIBILITY_RUNTIME=str(out/'provider'))
    py, provider = [str(a.baseline/x/'bin/python') for x in ('venv', 'provider-venv')]
    results = []
    def run(name, cmd, *, cwd=root, environment=env):
        start = time.monotonic()
        with (out/(name+'.txt')).open('wb') as log:
            value = subprocess.run(cmd, env=environment, cwd=cwd, stdout=log, stderr=subprocess.STDOUT)
        results.append({'name': name, 'command': cmd, 'cwd': str(cwd), 'returncode': value.returncode,
                        'seconds': time.monotonic()-start, 'log_sha256': sha(out/(name+'.txt'))})
        (out/'results.json').write_text(json.dumps({'environment': env, 'results': results}, indent=2))
        print(name, value.returncode, flush=True)
        if value.returncode:
            raise SystemExit(value.returncode)
    probe = '''import importlib.metadata as m,json,platform,re,sys,pathlib,hashlib
pins=re.findall(r"^([A-Za-z0-9_-]+)==([^\\s]+)",pathlib.Path(sys.argv[1]).read_text(),re.M)
assert all(m.version(n)==v for n,v in pins)
digests={}
for n,v in pins:
 d=m.distribution(n); files={}
 for f in d.files or []:
  if ".." not in f.parts and "__pycache__" not in f.parts:
   path=pathlib.Path(d.locate_file(f))
   if path.is_file():files[str(f)]=hashlib.sha256(path.read_bytes()).hexdigest()
 digests[n]={"version":v,"files_sha256":hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()}
print(json.dumps({"python":sys.version,"platform":platform.platform(),"executable_sha256":hashlib.sha256(pathlib.Path(sys.executable).resolve().read_bytes()).hexdigest(),"pins":digests},sort_keys=True))
'''
    run('provider-pins', [provider, '-I', '-c', probe, str(root/'requirements-p6-provider.lock')])
    run('p3-pins', [py, '-I', '-c', probe, str(root/'requirements-p3.lock')])
    # Verify inherited staged third-party bytes against the just-pin-checked
    # environment. Only the explicitly named public provider closure is traversed.
    inherited = {}
    site = a.baseline/'provider/runtime/lib/python3.12/site-packages'
    installed_site = a.baseline/'provider-venv/lib/python3.12/site-packages'
    for f in sorted(site.rglob('*')):
        if f.is_file() and 'reliops' not in f.relative_to(site).parts and '__pycache__' not in f.parts:
            original = installed_site/f.relative_to(site)
            assert original.is_file() and sha(f) == sha(original), 'inherited dependency bytes differ'
            inherited[str(f.relative_to(site))] = sha(f)
    (out/'inherited-dependencies.json').write_text(json.dumps(inherited, sort_keys=True))
    files = sorted((root/'src').rglob('*.py'))+sorted((root/'tests').rglob('*.py'))+sorted((root/'scripts/inference').glob('*.py'))
    files += [root/'pyproject.toml', root/'requirements-p6-provider.lock', root/'requirements-p3.lock', root/'configs/inference/profiles.json']
    frozen = {str(f.relative_to(root)): sha(f) for f in files}
    (out/'tested-inputs.json').write_text(json.dumps(frozen, indent=2, sort_keys=True))
    run('stage', ['/usr/bin/python3', str(root/'scripts/inference/stage_compatibility.py'), str(a.baseline/'provider'), str(out/'provider')])
    role_hashes = {}
    for role in ('client', 'gateway', 'actor', 'provider'):
        role_hashes[role] = {str(f.relative_to(a.baseline/role)): sha(f) for f in (a.baseline/role).rglob('*')
                             if f.is_file() and '__pycache__' not in f.parts}
    (out/'accepted-runtime-inputs.json').write_text(json.dumps(role_hashes, sort_keys=True))
    suites = [('compatibility', provider)]
    if not a.focused:
        suites += [('inference', provider), ('p6', py), ('p6/provider', provider), ('p3', py), ('p4', py)]
    for suite, interpreter in suites:
        run('tests-'+suite.replace('/', '-'), [interpreter, '-m', 'unittest', 'discover', '-s', 'tests/'+suite, '-v'])
    run('plan', [provider, '-m', 'reliops.agent.compatibility', 'plan', '--source', str(root), '--runtime', str(out/'provider')])
    run('simulation', [provider, '-m', 'reliops.agent.compatibility', 'simulate', '--source', str(root), '--runtime', str(out/'provider'), '--output', str(out/'simulation')])
    build = out/'build-source'
    build.mkdir()
    shutil.copytree(root/'src', build/'src', ignore=shutil.ignore_patterns('__pycache__', '*.egg-info'))
    shutil.copy2(root/'pyproject.toml', build/'pyproject.toml')
    run('wheel-build', [py, '-m', 'pip', 'wheel', '--no-index', '--no-deps', '--no-build-isolation', str(build), '-w', str(out/'wheels')])
    wheel = next((out/'wheels').glob('*.whl'))
    run('wheel-install', [provider, '-m', 'pip', 'install', '--no-index', '--no-deps', '--target', str(out/'installed'), str(wheel)])
    compared = {}
    with zipfile.ZipFile(wheel) as z:
        for f in (root/'src/reliops').rglob('*.py'):
            name = str(f.relative_to(root/'src'))
            assert f.read_bytes() == z.read(name) == (out/'installed'/name).read_bytes()
            compared[name] = sha(f)
    (out/'package-provenance.json').write_text(json.dumps({'wheel_sha256': sha(wheel), 'modules': compared}, indent=2))
    isolated = {k: v for k, v in env.items() if k != 'PYTHONPATH'}
    code = 'import sys,importlib,pathlib;sys.path.insert(0,sys.argv[1]);mods=[importlib.import_module("reliops.agent."+n) for n in ("compatibility","compatibility_contract","compatibility_budget","compatibility_transport","compatibility_worker")];assert all(pathlib.Path(m.__file__).is_relative_to(sys.argv[1]) for m in mods);raise SystemExit(mods[0].main(sys.argv[2:]))'
    run('outside-plan', [provider, '-I', '-c', code, str(out/'installed'), 'plan', '--source', str(root), '--runtime', str(out/'provider')], cwd=out, environment=isolated)
    assert all(sha(a.baseline/role/k) == v for role, files in role_hashes.items() for k, v in files.items()), 'accepted runtime changed'
    assert all(sha(root/k) == v for k, v in frozen.items()), 'tested inputs changed during run'
    print('Offline validation complete; reused dependencies; no live compatibility claim.', flush=True)


if __name__ == '__main__':
    main()
