#!/usr/bin/env python3
"""Namespace-specific render validation, preserving the fixed P2 validator."""
import argparse
import copy
import importlib.util
import json
import pathlib
import re
import yaml


def check(documents, namespace, root):
    if not re.fullmatch(r'reliops-p4-[a-f0-9]{20}', namespace):
        raise ValueError('opaque P4 namespace required')
    documents = list(documents)
    if any(d['metadata'].get('namespace', namespace) != namespace for d in documents):
        raise ValueError('cross-namespace rendered resource')
    # Reuse image/resource/security validation on a private copy with only namespace
    # normalized; never rewrite deployed YAML or the canonical fixed P2 render.
    normalized = copy.deepcopy(documents)
    for d in normalized:
        d['metadata']['namespace'] = 'reliops-socialnetwork-dev'
    path = root/'infra/socialnetwork/check-render.py'
    spec = importlib.util.spec_from_file_location('p2_render_validation', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.check(normalized, json.loads((root/'infra/socialnetwork/images.lock.json').read_text()))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('render', type=pathlib.Path)
    p.add_argument('namespace')
    a = p.parse_args()
    print(check(yaml.safe_load_all(a.render.read_text()), a.namespace, pathlib.Path(__file__).resolve().parents[2]))
