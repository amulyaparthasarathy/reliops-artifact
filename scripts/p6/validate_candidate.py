#!/usr/bin/env python3
"""Validate installed/staged P6 foundation bytes; this does not admit live use."""
import argparse
import importlib.metadata
import json
from pathlib import Path
import platform
import re
import zipfile
from reliops.gateway.contract import Binding, digest
from reliops.agent.protocol import functions, request
from reliops.agent.direct_profile import request as direct_request


def validate(out):
    root = out/"candidate"
    manifest = json.loads((out/"candidate-manifest.json").read_text())
    for relative, item in manifest.items():
        path = root/relative
        if digest(path.read_bytes()) != item["sha256"] or oct(path.stat().st_mode & 0o777) != item["mode"]:
            raise ValueError("candidate_bytes_changed")
        if path.name in {".env", "openai.env", "scenario.json", "kubeconfig", "token", "config.sh", "LIVE_PLAN.json"}:
            raise ValueError("private_candidate_path")
    wheel, = (out/"wheels").glob("*.whl")
    installation = Path(importlib.metadata.distribution("reliops-gateway").locate_file(""))
    with zipfile.ZipFile(wheel) as archive:
        for source in (root/"src/reliops").rglob("*.py"):
            relative = str(source.relative_to(root/"src"))
            if archive.read(relative) != source.read_bytes() or (installation/relative).read_bytes() != source.read_bytes():
                raise ValueError("wheel_install_mismatch")
    role_hashes = {}
    for role in ("client", "gateway", "actor", "provider", "relay"):
        runtime = out/role
        package = runtime/"runtime/lib/python3.12/site-packages/reliops"
        for staged in package.rglob("*.py"):
            if staged.read_bytes() != (root/"src/reliops"/staged.relative_to(package)).read_bytes():
                raise ValueError("staged_source_mismatch")
        if any((package/forbidden).exists() for forbidden in ("environment", "evaluation")):
            raise ValueError("trusted_code_staged")
        if role in ("actor", "provider") and (package/"gateway/p4_client.py").exists():
            raise ValueError("solver_staged")
        if role == "actor" and ((package/"agent/provider.py").exists() or (package.parent/"litellm").exists()):
            raise ValueError("provider_in_actor")
        files = {str(p.relative_to(runtime)): digest(p.read_bytes()) for p in sorted(runtime.rglob("*")) if p.is_file()}
        (out/(role+"-manifest.json")).write_text(json.dumps(files, sort_keys=True, indent=2)+"\n")
        role_hashes[role] = digest(files)
    for path, value in (("configs/p3/trusted-binding.schema.json", Binding.model_json_schema()),
                        ("configs/p6/functions.json", functions()), ("configs/p6/request-template.json", request([])),
                        ("configs/p6/request-template-v3.json",direct_request([]))):
        if json.loads((root/path).read_text()) != value:
            raise ValueError("public_schema_drift")
    results = {}
    for suite in ("infra", "p2", "p3", "p4", "p6", "provider"):
        text = (out/("tests-"+suite+".txt")).read_text()
        match = re.search(r"Ran (\d+) tests? in .*\n\nOK\s*$", text)
        if not match or re.search(r"\b(?:FAIL|ERROR|skipped)\b", text):
            raise ValueError("regression_not_clean:"+suite)
        results[suite] = int(match[1])
    return {"result": "offline_integration_passed", "paid_execution_ready": False,
            "blocker": "owner_credential_readiness_required", "live_controller_adapted": True,
            "tree": (out/"tree.txt").read_text().strip(), "source_files": len(manifest),
            "wheel_sha256": digest(wheel.read_bytes()), "runtime_sha256": role_hashes,
            "tests": results, "platform": platform.platform(),
            "provider_lock_sha256": digest((root/"requirements-p6-provider.lock").read_bytes())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    print(json.dumps(validate(parser.parse_args().output), indent=2, sort_keys=True))
