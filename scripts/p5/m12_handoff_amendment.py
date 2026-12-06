"""Append-only, ordinal-specific extension within the original aggregate cap."""
import json
import pathlib
import readiness_policy as p
from m12_plan import bound
from m12_reentry_ack import authority

VERSION = 'm12-ordinal3-handoff-extension-v1'
ALLOWANCE = {'ordinal': 3, 'additional_windows': 2, 'additional_reads': 80,
             'personal_windows': 4, 'personal_reads': 111,
             'aggregate_windows': 16, 'aggregate_reads': 640}


def verify(plan, root):
    ref = plan['handoff_budget_amendment']
    a = json.loads(bound(ref).read_bytes())
    owner = authority(a['authority'])
    p.need(a['version'] == VERSION and a['allowance'] == ALLOWANCE and
           owner['handoff_amendment'] == ALLOWANCE and
           plan['handoff_budget_policy'] == 'm1-m2-handoff-budget-v2', 'handoff amendment authority differs')
    old_path = bound(a['baseline_plan']); old = json.loads(old_path.read_bytes())
    p.need('handoff_budget_amendment' not in old and old['task_activation'] == 3 and
           old['prior_handoff_budget'] == plan['prior_handoff_budget'] and
           old['managed_lifecycle']['authority'] == plan['managed_lifecycle']['authority'], 'handoff amendment predecessor differs')
    from handoff_wait import verify_budget, reservations
    p.need(verify_budget(old) == {'windows': 5, 'reserved_cli_reads': 91, 'dispatched_cli_reads': 91},
           'handoff amendment baseline consumption differs')
    inventory = json.loads(bound(a['baseline_inventory']).read_bytes())
    prior = pathlib.Path(old['handoff_budget'])
    actual = {str(f.relative_to(prior)): p.sha(f.read_bytes()) for f in prior.rglob('*') if f.is_file()}
    p.need(inventory == {'root': str(prior), 'files': actual} and
           all(not (root / name).is_symlink() and p.sha((root / name).read_bytes()) == h
               for name, h in actual.items()), 'handoff amendment lost/changed reserved prefix')
    windows, calls = reservations(old, prior)
    selected = {x['root'] for x in windows if x['activation'] == 3}
    p.need(len(selected) == 2 and sum(str(pathlib.Path(x['root']).parent) in selected for x in calls) == 31,
           'handoff amendment ordinal baseline differs')
    return a


def personal(plan, root, ordinal):
    if 'handoff_budget_amendment' in plan:
        verify(plan, root)
        if ordinal == 3: return 4, 111
    return 2, 80


def bind_plan(plan):
    a = verify(plan, pathlib.Path(plan['handoff_budget']))
    for r in [plan['handoff_budget_amendment']] + [a[k] for k in ('authority', 'baseline_plan', 'baseline_inventory')]:
        p.need(plan['closure'].get(r['path'], {}).get('sha256') == r['sha256'], 'handoff amendment outside closure')
