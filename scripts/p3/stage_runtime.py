#!/usr/bin/env python3
"""Trusted offline staging from the installed pinned venv, not the repository.
Copy only Python stdlib, declared dependencies, role-specific package and ELF deps.
"""
import argparse
import importlib.metadata
import pathlib
import re
import shutil
import subprocess
import sys
import sysconfig

parser = argparse.ArgumentParser()
parser.add_argument("destination", type=pathlib.Path)
parser.add_argument("--role", choices=["client", "gateway", "actor", "provider", "relay"], required=True)
parser.add_argument("--shared-a",action="store_true",help="include only versioned shared-A relay/provider modules")
args = parser.parse_args()
root = args.destination.resolve()
root.mkdir(mode=0o700)  # refuses reuse
runtime = root / "runtime"
(runtime / "bin").mkdir(parents=True)
shutil.copy2(pathlib.Path(sys.executable).resolve(), runtime / "bin/python3")
stdlib = pathlib.Path(sysconfig.get_path("stdlib"))
shutil.copytree(stdlib, runtime / "lib/python3.12", ignore=shutil.ignore_patterns(
    "__pycache__", "site-packages", "dist-packages", "test", "tests", "idlelib", "tkinter", "ensurepip", "venv"))
site = runtime / "lib/python3.12/site-packages"
site.mkdir()
# Debian Python uses dist-packages when relocated; alias only our staged closure.
(site.parent / "dist-packages").symlink_to("site-packages")
(runtime / "pyvenv.cfg").write_text("home = /runtime/bin\ninclude-system-site-packages = false\nversion = 3.12.3\n")
# Resolve installed declared dependency closure; pip/build tooling is not staged.
from packaging.requirements import Requirement
names, visited = set(), set()
roots = ["pydantic"] + (["kubernetes"] if args.role == "gateway" else []) + (["litellm", "mcp"] if args.role == "provider" else [])
pending = [(name, frozenset()) for name in roots]
while pending:
    name, extras = pending.pop()
    identity = (name.lower(), extras)
    if identity in visited:
        continue
    visited.add(identity)
    dist = importlib.metadata.distribution(name)
    for requirement in dist.requires or []:
        req = Requirement(requirement)
        if req.marker is None or any(req.marker.evaluate({"extra": extra}) for extra in {"", *extras}):
            pending.append((req.name, frozenset(req.extras)))
    if name.lower() in names:
        continue
    names.add(name.lower())
    for file in dist.files or []:
        if ".." in file.parts or "__pycache__" in file.parts:
            continue
        source = pathlib.Path(dist.locate_file(file))
        if source.is_file():
            target = site / file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
import reliops.gateway
package = pathlib.Path(reliops.gateway.__file__).parent
output = site / "reliops/gateway"
output.mkdir(parents=True)
client_modules = {"__init__.py", "contract.py", "wire.py", "client.py", "p4_client.py", "p5_client.py", "p5_client_v2.py", "p5_context.py", "boundary.py"}
if args.role == "actor":
    client_modules = {"__init__.py", "contract.py", "wire.py", "client.py", "boundary.py"}
elif args.role == "provider":
    client_modules = {"__init__.py", "contract.py", "wire.py", "boundary.py"}
elif args.role == 'relay':
    client_modules = {'__init__.py','contract.py','wire.py','sandbox.py'}
if args.shared_a and args.role=="relay":client_modules.add("p5_context.py")
for source in package.glob("*.py"):
    if (args.role == "gateway" and source.name not in ("p5_client.py", "p5_client_v2.py")) or (args.role != "gateway" and source.name in client_modules):
        shutil.copy2(source, output / source.name)
if args.role in ("actor", "provider", "relay"):
    import reliops.agent
    agent = pathlib.Path(reliops.agent.__file__).parent
    destination = site / "reliops/agent"
    destination.mkdir()
    modules = {"__init__.py", "protocol.py"}
    modules |= {"actor.py"} if args.role == "actor" else {"provider.py", "worker.py", "credentials.py", "accounting.py", "pricing.py", "authorization.py", "diagnostics.py", "catalog.py", "direct_profile.py", "direct_pricing.py", "direct_accounting.py", "direct_provider.py", "direct_diagnostics.py"}
    if args.role=='relay':
        modules={'__init__.py','protocol.py','accounting.py','authorization.py','credentials.py','diagnostics.py',
                 'direct_profile.py','direct_pricing.py','direct_accounting.py','launcher.py','relay.py','transcript.py','sandbox.py'}
    if args.shared_a and args.role in ('provider','relay'):
        modules |= {'shared_a_policy.py','shared_a_accounting.py','shared_a_calendar.py','research_accounting.py'}
    if args.shared_a and args.role=='relay':
        modules |= {'p5_transcript.py','shared_a_session.py'}
    for name in sorted(modules):
        shutil.copy2(agent/name, destination/name)
# ldd only on trusted installed executables/extensions; all dependencies copied as files.
elfs = [runtime / "bin/python3"] + list(runtime.rglob("*.so"))
libs = set()
for elf in elfs:
    result = subprocess.run(["ldd", str(elf)], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise SystemExit("ELF dependency inspection failed: " + str(elf))
    if "not found" in result.stdout:
        raise SystemExit("unresolved shared library")
    libs.update(re.findall(r"(?:=>\s+|^\s*)(/[^\s]+)", result.stdout, re.MULTILINE))
for library in libs:
    target = root / "system" / library.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(pathlib.Path(library).resolve(), target)
if args.role in ("gateway", "provider"):
    target = root / "system/etc/resolv.conf"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile("/etc/resolv.conf", target)
print("Staged", args.role, "Python", sys.version.split()[0], "dependencies", sorted(names), "shared libraries", len(libs))
