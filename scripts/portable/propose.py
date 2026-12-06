"""Write a private, non-authorizing proposal bound to an initialized run. No network."""

import argparse
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run import MODEL, PRICE_PROFILE, ROOT, URL, binding, digest, identity, install_config, private_dir, read


def propose(installation, run_id, price_source, output):
    for path in (installation, price_source, output):
        install_config.outside_git(path, ROOT)
    if not re.fullmatch('[a-z][a-z0-9-]{0,47}', run_id) or installation.name != 'installation.json':
        raise ValueError('invalid installation or run ID')
    private_dir(installation.parent)
    private_dir(output.parent)
    install_config.private_file(price_source)
    record = read(installation)
    frozen = read(installation.parent / 'runs' / run_id / 'freeze.json')
    if record['state'] != 'installed' or binding(record, run_id) != frozen:
        raise ValueError('installed source, application or run freeze changed')
    quote = {'version': 'shared-a-price-v1', 'profile': PRICE_PROFILE, 'model': MODEL, 'endpoint': URL,
             'service_tier': 'default', 'maximum_input_tokens': 1050000, 'maximum_output_tokens': 4096,
             'input_upper_usd_per_million': None, 'output_upper_usd_per_million': None,
             'coverage': 'all-context-cache-tiers-and-fees', 'source': None, 'source_sha256': identity(price_source),
             'reviewed_on': None, 'reviewed': False, 'synthetic': False, 'valid_until': None}
    value = {key: frozen[key] for key in ('run_id', 'source_commit', 'installation_id', 'cluster_id')}
    value.update(approved=False, freeze_sha256=digest(frozen), expires_at=None, episode_requests=32,
                 max_usd=None, price=quote, source_copy=str(price_source))
    with os.fdopen(os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'w') as handle:
        json.dump(value, handle, indent=2, allow_nan=False)
        handle.write('\n')
        handle.flush()
        os.fsync(handle.fileno())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installation', required=True, type=Path)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--price-source', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    options = parser.parse_args()
    try:
        propose(**vars(options))
    except (ValueError, RuntimeError, OSError, KeyError) as error:
        parser.exit(1, f'Proposal not completed: {error}\n')
    print('Private draft written; no access or expenditure authorized.')
