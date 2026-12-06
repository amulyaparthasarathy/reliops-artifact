#!/usr/bin/env python3
"""p5-azure-context-v1: operator environment, never an evaluated-role input.

Only directory metadata is checked here. No account/cache contents are opened.
The private selection file must be part of the immutable execution closure.
"""
import json
import os
import pathlib
import stat
import sys

VERSION = 'p5-azure-context-v1'
ROOT = pathlib.Path(__file__).resolve().parents[2]


def selection(plan, incoming):
    record = plan['azure_context']
    if record.get('version') != VERSION or record.get('resolution') != 'explicit-named-setting-no-fallback':
        raise ValueError('unsupported Azure context contract')
    path = pathlib.Path(record['path'])
    if not path.is_absolute() or str(path.resolve(strict=True)) != str(path):
        raise ValueError('Azure context must be a frozen canonical directory')
    if incoming.get('AZURE_CONFIG_DIR') != str(path) or incoming.get('HOME') != record['home']:
        raise ValueError('missing or conflicting trusted Azure context/HOME')
    info = path.stat()
    actual = dict(uid=info.st_uid, device=info.st_dev, inode=info.st_ino, mode=stat.S_IMODE(info.st_mode))
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('Azure context ownership/permissions differ')
    if any(record.get(k) != v for k, v in actual.items()):
        raise ValueError('Azure context directory identity changed')
    home = pathlib.Path(record['home'])
    if not home.is_absolute() or plan['kubeconfig'] != str(home/'.local/state/reliops/azure/kubeconfig'):
        raise ValueError('trusted HOME/kubeconfig disagreement')
    return record


def build(plan, plan_path, root, incoming=None):
    record = selection(plan, os.environ if incoming is None else incoming)
    home = record['home']
    return {'HOME':home, 'PATH':home+'/.local/state/reliops/azure/bin:/usr/bin:/bin',
            'AZURE_CONFIG_DIR':record['path'], 'KUBECONFIG':plan['kubeconfig'],
            'PYTHONNOUSERSITE':'1', 'P5_PLAN':str(pathlib.Path(plan_path).absolute()),
            'P5_CAMPAIGN_ROOT':str(pathlib.Path(root).absolute()), 'P5_CANDIDATE':str(ROOT),
            'P5_PY':plan['python'], 'P4_CLOCK_ANCHOR':str(pathlib.Path(root).absolute()/'clock-anchor.json')}


def check_running(plan, incoming=None):
    env = os.environ if incoming is None else incoming
    expected = build(plan, env['P5_PLAN'], env['P5_CAMPAIGN_ROOT'], env)
    if any(env.get(k) != v for k, v in expected.items()):
        raise ValueError('trusted child environment disagrees with frozen plan')


def check_exec_config(path, plan):
    """Trusted live kubeconfig only. Reject plugin environment overrides.

    Kubernetes ExecProvider otherwise merges arbitrary exec.env into os.environ.
    Never print or return kubeconfig data. Synthetic tests use synthetic files.
    """
    import yaml
    config = yaml.safe_load(pathlib.Path(path).read_text())
    for user in config.get('users', []):
        plugin=user.get('user', {}).get('exec', {})
        args=plugin.get('args', [])
        for index,arg in enumerate(args):
            if arg=='--azure-config-dir':
                if index+1>=len(args) or args[index+1]!=plan['azure_context']['path']:
                    raise ValueError('conflicting exec-auth Azure context argument')
            elif arg.startswith('--azure-config-dir=') and arg.split('=',1)[1]!=plan['azure_context']['path']:
                raise ValueError('conflicting exec-auth Azure context argument')
        entries=plugin.get('env')
        if entries is None: entries=[]
        if not isinstance(entries,list):
            raise ValueError('malformed Kubernetes exec-auth environment')
        for entry in entries:
            # No additional plugin variables are needed by the azurecli route.
            if not isinstance(entry,dict) or set(entry)!={'name','value'} or entry.get('name') != 'AZURE_CONFIG_DIR' or entry.get('value') != plan['azure_context']['path']:
                raise ValueError('unapproved Kubernetes exec-auth environment override')


if __name__ == '__main__':
    plan = json.loads(pathlib.Path(os.environ['P5_PLAN']).read_text())
    check_running(plan)
    if len(sys.argv) > 1:
        if sys.argv[1:] != ['exec-auth']: raise SystemExit('unknown trusted context check')
        check_exec_config(plan['kubeconfig'], plan)
