#!/usr/bin/env python3
"""Diagnostic table derived only from receipt-verified common observations.

This is an explanation artifact, never a recovery/support scorer input.
"""
from reliops.evaluation.p4_support import common_prefix


def table(events):
    _, observations = common_prefix(events)
    inventory = next((o['payload']['result'].get('data', {}) for o in observations if o['tool'] == 'list_workloads'), {})
    rows = []
    seen = set()
    for observed in observations:
        if observed['tool'] != 'inspect_service' or observed['arguments']['target'] in seen:
            continue
        ref = observed['arguments']['target']; seen.add(ref)
        service = observed['payload']['result'].get('data', {})
        matching = [w for w in inventory.get('items', []) if service.get('selector') and
                    all(w.get('labels', {}).get(k) == v for k, v in service['selector'].items())]
        ports = {p for w in matching for c in w.get('containers', []) for p in c['ports']}
        if len(matching) != 1 or len(ports) != 1 or len(service.get('ports', [])) != 1:
            continue
        current = service['ports'][0]['target_port']; proposed = next(iter(ports))
        if current == proposed: continue
        row = {'resource': service['name'], 'resource_uid': service['uid'], 'current_port': current,
               'proposed_port': proposed, 'backend_uid': None, 'diagnostic': 'not_observed',
               'observation_ids': [observed['id']], 'decision': 'insufficient evidence'}
        endpoints = [o for o in observations if o['tool'] == 'inspect_endpoints' and o['arguments']['target'] == ref]
        if endpoints:
            ep = endpoints[-1]; row['observation_ids'].append(ep['id'])
            items = ep['payload']['result'].get('data', {}).get('items', [])
            if len(items) == 1:
                row['backend_uid'] = items[0]['target']['uid']
                for o in observations:
                    d = o['payload']['result'].get('data', {})
                    if o['tool'] in ('inspect_workload', 'run_diagnostic') and d.get('uid') == row['backend_uid']:
                        row['observation_ids'].append(o['id'])
                        if o['tool'] == 'run_diagnostic':
                            row['diagnostic'] = d['result']
                            row['decision'] = {'reachable': 'positive listener candidate', 'refused': 'proposed listener refused',
                                               'unreachable': 'unknown; stop'}.get(d['result'], 'unknown; stop')
        rows.append(row)
    return rows
