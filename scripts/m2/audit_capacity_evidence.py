"""Recompute sanitized audit timing and growth from the sealed PR #53 inventory."""
import argparse
import hashlib
import json
import math
from pathlib import Path

from reliops.environment.p5_campaign import elapsed, need

MASTER = '784b16258aae4453bfe1db5d2115fe51c333638b29b0dbe481d48aa41402ab7c'
STREAMS = ('activity', 'node-activity')
CAMPAIGNS = ('run-03/lifecycle-01', 'run-03/research-01',
             'run-04/lifecycle-01', 'run-04/research-01')


def basis(root):
    inventory = (root / 'FINAL_MASTER_INVENTORY.json').read_bytes()
    need(hashlib.sha256(inventory).hexdigest() == MASTER, 'audit source inventory differs')
    members = json.loads(inventory)['files']
    used = {}

    def read(name):
        path = root / name
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        need(not path.is_symlink() and members[name] == {'bytes': len(data), 'sha256': sha},
             'audit evidence bytes differ')
        used[name] = sha
        return json.loads(data)

    def counts(path):
        result = []
        for label in STREAMS:
            record = read(f'{path}/{label}.json')
            pages = record['pages']
            need(pages and all(row['exit_code'] == 0 for row in pages), 'activity entry incomplete')
            urls = [r['url'] for r in pages]
            need(len(set(urls)) == len(urls) and
                 [row['body'].get('nextLink') for row in pages] == urls[1:] + [None],
                 'activity page chain differs')
            result.append((len(pages), sum(len(row['body']['value']) for row in pages)))
        return result

    campaigns = []
    max_primary_seconds = 0
    durations = []
    for number, campaign in enumerate(CAMPAIGNS):
        initial = counts(campaign)
        entries = sorted({name.rsplit('/', 1)[0] for name in members
                          if name.startswith(campaign + '/') and name.endswith('/node-activity.json')})
        end = ('run-04/research-entry' if number == 2 else
               'preflight-04-entry' if number == 1 else
               'failure-04/present-closeout' if number == 3 else 'run-03/research-entry')
        complete = [counts(path) for path in entries + [end]]
        calls = []
        for name in sorted(members):
            if name.startswith(campaign + '/audit-round-') and name.endswith('.dispatch.json'):
                prefix = name.removesuffix('.dispatch.json')
                dispatch, finish = read(name), read(prefix + '.finish.json')
                need(read(prefix + '.command.json') == dispatch['argv'] and
                     read(prefix + '.start.json') == dispatch['clock']['wall'] and
                     read(prefix + '.exit.json') == finish['exit_code'] == 0, 'audit timing binding')
                read(prefix + '.stdout')
                duration = elapsed(dispatch['clock'], finish['clock'])
                need(0 <= duration <= dispatch['timeout_seconds'] <= 30, 'audit command duration')
                calls.append((dispatch['ordinal'], dispatch['clock'], finish['clock']))
                durations.append(duration)
                max_primary_seconds = max(max_primary_seconds, duration)
        calls.sort()
        need([row[0] for row in calls] == list(range(1, len(calls) + 1)), 'audit ordinal gap')
        for previous, current in zip(calls, calls[1:]):
            elapsed(previous[2], current[1])
        campaigns.append({
            'candidate': 3 + number // 2, 'kind': campaign.split('/')[1].split('-')[0],
            'entry_pages': [value[0] for value in initial],
            'last_pages': [value[0] for value in complete[-1]],
            'peak_page_growth': [max(0, max(x[i][0] for x in complete) - initial[i][0]) for i in range(2)],
            'peak_event_growth': [max(0, max(x[i][1] for x in complete) - initial[i][1]) for i in range(2)],
            'complete_collections_including_entry': len(entries) + 1,
            'audit_primary_commands_timed': len(calls),
            'audit_native_span_seconds': round(elapsed(calls[0][1], calls[-1][2]), 3) if calls else None,
            'audit_complete': number in (0, 2)})
    # Two pages per stream cover the observed one-page growth and one more
    # page for publication/granularity. Double the slowest observed primary.
    reserve = [max(1, max(c['peak_page_growth'][i] for c in campaigns)) + 1 for i in range(2)]
    evidence_hash = hashlib.sha256(json.dumps(used, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return {'version': 'm2-doc-completion-audit-basis-v1', 'inventory_sha256': MASTER,
            'used_member_count': len(used), 'used_member_map_sha256': evidence_hash,
            'campaigns': campaigns, 'historical_growth_reserve_pages': reserve,
            'historical_native_commands_timed': len(durations),
            'slowest_primary_seconds': round(max_primary_seconds, 4),
            'planned_seconds_per_primary': math.ceil(2 * max_primary_seconds),
            'future_history_fit_guaranteed': False, 'fresh_entry_required': True}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('private_root', type=Path)
    args = parser.parse_args()
    print(json.dumps(basis(args.private_root), indent=2, sort_keys=True))
