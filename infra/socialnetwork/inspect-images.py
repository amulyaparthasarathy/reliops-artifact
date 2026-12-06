#!/usr/bin/env python3
"""Read-only metadata inventory. No layers, login, cloud writes, or retries."""
import argparse
import datetime
import json
import pathlib
import subprocess
import yaml


def command(crane, *args):
    return subprocess.check_output([crane, *args], text=True, stderr=subprocess.PIPE, timeout=60).strip()


def inventory(documents):
    images = {}
    for doc in documents:
        if not doc:
            continue
        if doc['kind'] == 'Deployment':
            pod = doc['spec']['template']['spec']
        elif doc['kind'] == 'Pod':
            pod = doc['spec']
        else:
            continue
        for group in ('initContainers', 'containers'):
            for container in pod.get(group, []):
                images.setdefault(container['image'], []).append({
                    'resource': doc['kind'] + '/' + doc['metadata']['name'],
                    'container': container['name'], 'purpose': group,
                    'pull_policy': container.get('imagePullPolicy', 'unspecified')})
    return images


def locked_inventory(documents, helper, lock):
    """Match every deployed consumer to the immutable checked-in inventory."""
    actual = inventory([*documents, helper])
    expected = {}
    for record in lock['images']:
        effective = record['effective']
        if '@sha256:' not in effective or effective.rsplit('@', 1)[1] != record['resolved_digest']:
            raise ValueError('Lock effective reference/digest mismatch: ' + effective)
        if effective in expected:
            raise ValueError('Duplicate lock reference: ' + effective)
        consumers = []
        for consumer in record['consumers']:
            consumer = dict(consumer)
            # Historical lock purpose is descriptive for the helper; its actual
            # Pod field is containers. Preserve the description in output records.
            if consumer['resource'] == 'Pod/fixture-probe':
                consumer['purpose'] = 'containers'
            consumers.append(consumer)
        expected[effective] = consumers
    def canonical(images):
        return {ref: sorted(json.dumps(c, sort_keys=True) for c in consumers)
                for ref, consumers in images.items()}
    if len(expected) != 9 or canonical(actual) != canonical(expected):
        raise ValueError('Rendered application/helper image consumers differ from images.lock.json')
    return sorted(lock['images'], key=lambda record: record['effective'])


def diagnostic(exc):
    message = getattr(exc, 'stderr', None) or str(exc)
    if isinstance(message, bytes):
        message = message.decode('utf-8', errors='replace')
    return str(message)[:2000]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rendered')
    parser.add_argument('output')
    parser.add_argument('--crane', required=True)
    parser.add_argument('--helper', required=True, help='Pinned probe.yaml')
    parser.add_argument('--lock', required=True, help='Reviewed images.lock.json; never overwritten')
    args = parser.parse_args(argv)
    if pathlib.Path(args.output).resolve() == pathlib.Path(args.lock).resolve():
        parser.error('Metadata output must not overwrite the reviewed image lock')
    images = locked_inventory(
        list(yaml.safe_load_all(pathlib.Path(args.rendered).read_text())),
        yaml.safe_load(pathlib.Path(args.helper).read_text()),
        json.loads(pathlib.Path(args.lock).read_text()))
    records = []
    for locked in images:
        original, effective = locked['original'], locked['effective']
        record = {'original': original, 'effective': effective,
                  'checked_reference': effective, 'consumers': locked['consumers'],
                  'metadata_checked_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  'node_evidence': [], 'runtime_status': 'not-tested'}
        try:
            repository = locked['repository']
            digest = command(args.crane, 'digest', effective)
            if digest != locked['resolved_digest']:
                raise ValueError('Registry digest differs from reviewed immutable reference')
            manifest = json.loads(command(args.crane, 'manifest', effective))
            record.update(repository=repository, resolved_digest=digest,
                          media_type=manifest.get('mediaType'), effective=effective,
                          index_digest=None, amd64_digest=digest)
            if 'manifests' in manifest:
                record['index_digest'] = digest
                record['platforms'] = [x.get('platform', {}) for x in manifest['manifests']]
                matches = [x for x in manifest['manifests'] if x.get('platform', {}).get('os') == 'linux'
                           and x.get('platform', {}).get('architecture') == 'amd64']
                if len(matches) != 1:
                    raise ValueError('Expected exactly one linux/amd64 child')
                record['amd64_digest'] = matches[0]['digest']
                child = json.loads(command(args.crane, 'manifest', repository + '@' + matches[0]['digest']))
            else:
                child = manifest
            if record['amd64_digest'] != locked['amd64_digest']:
                raise ValueError('AMD64 child digest differs from reviewed lock')
            record['amd64_media_type'] = child.get('mediaType')
            if child.get('schemaVersion') != 2:
                raise ValueError('Unsupported legacy manifest schema: ' + str(child.get('schemaVersion')))
            config = json.loads(command(args.crane, 'config', repository + '@' + record['amd64_digest']))
            record['config_platform'] = {k: config.get(k) for k in ('os', 'architecture')}
            if record['config_platform'] != {'os': 'linux', 'architecture': 'amd64'}:
                raise ValueError('Image configuration is not linux/amd64')
            if not record['index_digest']:
                record['platforms'] = [record['config_platform']]
            record['metadata_status'] = 'passed'
        except (subprocess.SubprocessError, ValueError) as exc:
            record['metadata_status'] = 'blocked'
            record['error_type'] = ('timeout' if isinstance(exc, subprocess.TimeoutExpired)
                                    else 'command' if isinstance(exc, subprocess.SubprocessError)
                                    else 'metadata')
            cmd = getattr(exc, 'cmd', None)
            record['failed_reference'] = str(cmd[-1]) if isinstance(cmd, (list, tuple)) and cmd else effective
            record['error'] = diagnostic(exc)
        records.append(record)
        print(original, record['metadata_status'], flush=True)
    pathlib.Path(args.output).write_text(json.dumps({'schema': 1, 'images': records}, indent=2) + '\n')
    raise SystemExit(any(x['metadata_status'] != 'passed' for x in records))


if __name__ == '__main__':
    main()
