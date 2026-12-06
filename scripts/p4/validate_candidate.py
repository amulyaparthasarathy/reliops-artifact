#!/usr/bin/env python3
"""Source/wheel/runtime byte and public contract checks, not live admission."""
import argparse
import hashlib
import importlib
import json
import pathlib
import zipfile
from reliops.environment.p4_protocol import DevelopmentConfig, Scenario, Operation
from reliops.gateway.contract import digest


def validate(out):
    root=out/'candidate'
    manifest=json.loads((out/'candidate-manifest.json').read_text())
    for name,item in manifest.items():
        p=root/name
        if digest(p.read_bytes())!=item['sha256'] or oct(p.stat().st_mode&0o777)!=item['mode']:
            raise ValueError('candidate source/mode changed: '+name)
    wheel,=list((out/'wheels').glob('*.whl'))
    matched=0
    with zipfile.ZipFile(wheel) as z:
        for p in (root/'src/reliops').rglob('*.py'):
            rel=str(p.relative_to(root/'src'))
            if z.read(rel)!=p.read_bytes(): raise ValueError('wheel differs: '+rel)
            module=importlib.import_module(rel[:-3].replace('/','.').removesuffix('.__init__'))
            if pathlib.Path(module.__file__).read_bytes()!=p.read_bytes(): raise ValueError('installed bytes differ: '+rel)
            matched+=1
    for role in ('client','gateway'):
        package=out/role/'runtime/lib/python3.12/site-packages/reliops'
        for p in package.rglob('*.py'):
            original=root/'src/reliops'/p.relative_to(package)
            if not original.is_file() or original.read_bytes()!=p.read_bytes(): raise ValueError('runtime differs')
        if (package/'environment').exists() or (package/'evaluation').exists(): raise ValueError('trusted code staged')
    schemas=json.loads((root/'configs/p4/schemas.json').read_text())
    for name,model in [('development',DevelopmentConfig),('private_scenario',Scenario),('operation',Operation)]:
        if schemas[name]!=model.model_json_schema(): raise ValueError('schema drift: '+name)
    DevelopmentConfig.model_validate_json((root/'configs/p4/development-v1.json').read_text())
    # A private operational scenario must never be an archive source.
    forbidden_names={'scenario.json','LIVE_PLAN.md','kubeconfig','config.sh','token','ca.crt','SHA256.json'}
    if any(pathlib.Path(n).name in forbidden_names for n in manifest): raise ValueError('private artifact staged')
    return {'source_files':len(manifest),'installed_python_modules':matched,'tree':(out/'tree.txt').read_text().strip(),
            'wheel_sha256':digest(wheel.read_bytes()),'p4_config_sha256':digest((root/'configs/p4/development-v1.json').read_bytes()),
            'scorer_sha256':{p.name:digest(p.read_bytes()) for p in (root/'src/reliops/evaluation').glob('p4_*.py')},
            'result':'passed','scope':'offline source/wheel/role assets and schema integrity'}


if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('output',type=pathlib.Path); a=p.parse_args()
    print(json.dumps(validate(a.output),sort_keys=True,indent=2))
