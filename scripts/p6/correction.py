#!/usr/bin/env python3
"""Accept an immutable tested candidate between reset-complete attempts only."""
import argparse
import hashlib
import json
import pathlib
import re


def accept(old, new, ready):
    read = lambda p: json.loads(p.read_text())
    request = read(ready)
    if new.resolve() == old.resolve() or not request.get('reason', '').strip():
        raise ValueError('new candidate and evidence-backed correction reason required')
    old_tree, new_tree = [(p/'tree.txt').read_text().strip() for p in (old, new)]
    if new_tree == old_tree or new_tree != request['tree']:
        raise ValueError('unchanged retry or candidate identity mismatch')
    for name in ('campaign.sh', 'watchdog.sh', 'preflight.sh', 'preflight.py', 'stop.sh', 'attempt.py', 'correction.py', 'elapsed.py'):
        if (old/'candidate/scripts/p4'/name).read_bytes() != (new/'candidate/scripts/p4'/name).read_bytes():
            raise ValueError('active supervisor cannot be hot-patched')
    for name in ('development-v1.json', 'campaign-v2.json'):
        if (old/'candidate/configs/p4'/name).read_bytes() != (new/'candidate/configs/p4'/name).read_bytes():
            raise ValueError('frozen limits changed')
    frozen=('scripts/p6/campaign.sh','scripts/p6/attempt.py','scripts/p6/correction.py',
            'scripts/p6/check_gate.py','configs/p6/development-v2.json',
            'configs/p6/development-v3.json','configs/p6/openai-prices-2026-11-03.json',
            'src/reliops/agent/direct_accounting.py','src/reliops/agent/direct_pricing.py',
            'src/reliops/agent/direct_profile.py','src/reliops/agent/direct_diagnostics.py',
            'src/reliops/agent/accounting.py','src/reliops/agent/pricing.py',
            'src/reliops/environment/p6_campaign.py','src/reliops/environment/p6_reset.py',
            'src/reliops/environment/p6_deadlines.py','src/reliops/agent/protocol.py','src/reliops/agent/authorization.py',
            'src/reliops/agent/diagnostics.py')
    for name in frozen:
        if (old/'candidate'/name).read_bytes() != (new/'candidate'/name).read_bytes():
            raise ValueError('active P6 safety machinery cannot change')
    checked = read(new/'candidate-validation.json')
    if checked['result'] != 'offline_integration_passed' or checked['tree'] != new_tree:
        raise ValueError('candidate validation missing')
    # A full current pass is short; it avoids accepting stale test evidence after
    # runtime changes. The dependency/source cache may still be reused.
    tests = {}
    for suite in ('infra', 'p2', 'p3', 'p4', 'p6', 'provider'):
        path = new/('tests-'+suite+'.txt'); text = path.read_text()
        match = re.search(r'Ran (\d+) tests? in .*\n\nOK\s*$', text)
        if not match or re.search(r'\b(?:FAIL|ERROR|skipped)\b', text):
            raise ValueError('required clean regression pass missing: '+suite)
        tests[suite] = {'passed': int(match[1]), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    return {'version': 'p6-campaign-v1', 'old_candidate': old_tree, 'candidate': new_tree,
            'reason': request['reason'], 'tests': tests, 'accepted': True}


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('old', type=pathlib.Path); p.add_argument('new', type=pathlib.Path); p.add_argument('ready', type=pathlib.Path)
    a = p.parse_args(); print(json.dumps(accept(a.old, a.new, a.ready), sort_keys=True))
