"""Stage isolated role dependency closures. Never stage the checkout, home or admin tools."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from operator_host import RUNTIME_LOCK, provider_lock
from reliops.gateway.contract import digest

ROOT = Path(__file__).resolve().parents[2]
ROLES = ('actor', 'client', 'gateway', 'relay', 'provider')
COMMON = {'protocol', 'accounting', 'direct_profile', 'diagnostics', 'm2_profiles', 'transcript', 'p5_transcript',
          'p7_protocol', 'm2_protocol', 'm2_doc_protocol', 'common_tool_docs', '__init__'}
AGENT = {'actor': {'__init__', 'actor', 'protocol'}, 'relay': COMMON | {'relay'},
         'provider': COMMON | {'direct_provider', 'direct_diagnostics', 'provider', 'credentials'}, 'gateway': set(), 'client': set()}


def identity(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def tree_id(directory):
    entries = []
    for path in sorted(directory.rglob('*')):
        relative = str(path.relative_to(directory))
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            target = os.readlink(path)
            if not path.resolve(strict=True).is_relative_to(directory.resolve()):
                raise ValueError('stage symlink escape')
            entries.append((relative, 'link', target))
        elif stat.S_ISREG(mode):
            entries.append((relative, stat.S_IMODE(mode), identity(path)))
        elif not stat.S_ISDIR(mode):
            raise ValueError('unexpected stage file type')
    return digest(entries)


def stage(directory, provider_python):
    directory.mkdir(mode=0o700)
    env = {'PATH':'/usr/bin:/bin', 'PYTHONPATH':str(ROOT/'src'), 'PYTHONDONTWRITEBYTECODE':'1', 'LANG':'C.UTF-8'}
    lock_name = provider_lock()
    provider_host_lock = subprocess.check_output(
        [provider_python, '-IB', ROOT/'scripts/portable/operator_host.py'], text=True, timeout=20, env=env).strip()
    if provider_host_lock != lock_name:
        raise ValueError('provider interpreter architecture differs from the runtime')
    for python, lock in [(sys.executable, RUNTIME_LOCK), (str(provider_python), lock_name)]:
        versions = {line.split('==')[0]:line.split('==')[1].split()[0] for line in (ROOT/lock).read_text().splitlines()
                    if line and not line.startswith('#') and '==' in line}
        probe = ('import sys,json,importlib.metadata as m; assert sys.version_info[:2] == (3,12); '
                 'wanted=json.load(sys.stdin); assert all(m.version(name)==v for name,v in wanted.items()), "version lock mismatch"')
        subprocess.run([python,'-IB','-c',probe],input=json.dumps(versions),text=True,check=True,timeout=20,env=env)
    for role in ROLES:
        python = str(provider_python) if role == 'provider' else sys.executable
        args = [python, str(ROOT/'scripts/p3/stage_runtime.py'), str(directory/role), '--role', role]
        subprocess.run(args, check=True, timeout=300, env=env, stdout=subprocess.DEVNULL)
        site = directory/role/'runtime/lib/python3.12/site-packages'
        agent = site/'reliops/agent'
        if AGENT[role]:
            for module in agent.glob('*.py'):
                if module.stem not in AGENT[role]:
                    module.unlink()
            for module in AGENT[role]:
                shutil.copyfile(ROOT/'src/reliops/agent'/f'{module}.py', agent/f'{module}.py')
        if role in ('relay', 'provider'):
            shutil.copyfile(ROOT/'src/reliops/gateway/p5_context.py', site/'reliops/gateway/p5_context.py')
        modules = {'relay': ('run_relay', 'run_account'), 'provider': ('run_worker',)}.get(role, ())
        for module in modules:
            shutil.copyfile(ROOT/'scripts/portable'/f'{module}.py', site/f'{module}.py')
    return {role: tree_id(directory/role) for role in ROLES}
