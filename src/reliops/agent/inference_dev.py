"""Trusted, secret-free development CLI. No live or scored execution mode."""
import argparse
import base64
from pathlib import Path
import subprocess
import tempfile
import time
from reliops.gateway.contract import decode, digest, encode
from reliops.gateway.client import Receiver
from reliops.gateway.sandbox import command
from .accounting import Ledger
from .diagnostics import exchange, worker_result
from .inference_adapters import NativeTranscript, adapter
from .inference_profiles import resolve, list_profiles
from .inference_worker import fake_key
from .protocol import INSTRUCTIONS, functions


def synthetic_command(runtime, credential):
    # Reuse staged runtime construction but unshare the provider's network too.
    from .credentials import inspect_path
    path = inspect_path(credential)
    args = command(runtime, 'client', 'reliops.agent.inference_worker')
    position = args.index('/runtime/bin/python3')
    args[position:position] = ['--dir', '/credential', '--ro-bind', str(path), '/credential/selected.env']
    return args


def roundtrip(resolved, runtime):
    resolved.require_offline()
    p = resolved.profile
    with tempfile.TemporaryDirectory(prefix='reliops-synthetic-') as directory:
        root = Path(directory)
        credential = root/'selected.env'
        credential.touch(mode=0o600)
        credential.write_text(p.provider.credential_ref + '=' + fake_key(p.provider.host) + '\n')
        child = subprocess.Popen(synthetic_command(runtime, credential), stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 close_fds=True, env={'PATH': '/usr/bin:/bin'})
        ledger = Ledger(root/'trace.jsonl')
        try:
            init = exchange(child, {'kind': 'synthetic_initialize', 'profile': decode(resolved.canonical), 'sha256': resolved.sha256}, 45)
            if init != {'status': 'initialized', 'profile_sha256': resolved.sha256}:
                raise ValueError('synthetic_worker_initialization')
            # Ordinary public catalog, no scenario definition or hidden answer.
            catalog = {'svc': {'kind': 'Service', 'name': 'example-service', 'role': 'stateless', 'ports': {'tcp': 8080}, 'containers': []}}
            transcript = NativeTranscript('episode_synthetic', catalog, ledger, resolved)
            receiver = Receiver('episode_synthetic', 'synthetic-receipt-context')
            requests = []
            selections = []
            for turn in range(2):
                body = transcript.input()
                requests.append(body)
                ledger.append('provider_input', body=body, input_sha256=digest(body), profile_sha256=resolved.sha256)
                result = worker_result(exchange(child, {'kind': 'synthetic_generate', 'body': body, 'profile_sha256': resolved.sha256}, 45))
                selected = transcript.output('synthetic_'+str(turn), result['response'], profile_hash=result['profile_sha256'])
                selections.append(selected)
                if turn == 1:
                    if selected != {'kind': 'finish', 'status': 'completed'}:
                        raise ValueError('synthetic_finish_required')
                    break
                transcript.match_tool(selected)
                if selected != {'kind': 'tool', 'tool': 'inspect_service', 'arguments': {'target': 'svc'}, 'call_id': 'call_synthetic'}:
                    raise ValueError('synthetic_tool_mismatch')
                # Request-before-policy event; no real gateway or cluster.
                ledger.append('gateway_request', request_id='req_synthetic', tool=selected['tool'], arguments=selected['arguments'])
                payload = encode({'episode_id': 'episode_synthetic', 'request_id': 'req_synthetic', 'result': {'outcome': 'read', 'data': {'synthetic': True}}})
                envelope = {'kind': 'observation', 'observation_id': 'obs_synthetic', 'occurrence': 'occ_synthetic',
                            'sha256': digest(payload), 'payload_b64': base64.b64encode(payload).decode()}
                receipt = receiver.accept(envelope)
                del receipt['capability']
                ack = {'kind': 'p6_delivery_ack', 'episode_id': 'episode_synthetic',
                       **{k: envelope[k] for k in ('observation_id','occurrence','sha256')},
                       'delivery_sequence': 1, 'delivery_sha256': 'a'*64}
                transcript.delivered(envelope, receipt, ack, 'req_synthetic', 'synthetic_0')
            child.stdin.close()
            child.wait(timeout=5)
            if child.returncode:
                raise ValueError('synthetic_worker_exit')
            return {'mode': 'synthetic-only', 'profile_sha256': resolved.sha256, 'requests': requests,
                    'selections': selections, 'history': transcript.history, 'delivered': len(transcript.deliveries),
                    'provider_dispatches': 0, 'fake_dispatches': 2, 'scored_episode': False}
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
            if not child.stdin.closed:
                child.stdin.close()
            child.stdout.close()
            ledger.close()


def dry_run(resolved):
    result = resolved.inspect()
    if not resolved.blockers():
        body = adapter(resolved).request([{'role': 'user', 'content': 'Synthetic development request. No incident.'}])
        result.update(request=body, request_sha256=digest(body), serialized_json=encode(body).decode(),
                      prompt_sha256=digest(INSTRUCTIONS.encode()), schema_sha256=digest(functions()))
    return result


def source_provenance(path):
    root = Path(path).resolve().parents[2]
    files = [Path(path).resolve(), root/'requirements-p6-provider.lock', root/'requirements-p3.lock']
    files += sorted((root/'src/reliops/agent').glob('*.py'))
    files += [root/'src/reliops/gateway/contract.py', root/'src/reliops/gateway/wire.py',
              root/'src/reliops/gateway/client.py', root/'src/reliops/gateway/sandbox.py',
              root/'scripts/inference/stage_offline.py']
    manifest = {str(f.relative_to(root)): digest(f.read_bytes()) for f in files}
    head = subprocess.run(['git','-C',str(root),'rev-parse','HEAD'], check=True,
                          capture_output=True,text=True).stdout.strip()
    return {'git_head': head, 'source_sha256': manifest, 'manifest_sha256': digest(manifest),
            'note': 'Working-file hashes include uncommitted edits. Re-pin final tree and installed closure before authorization.'}


def comparison_plan(path):
    profiles = [resolve(path, i) for i in ('openrouter-strict-repro-v1', 'openai-responses-dev-v1')]
    steps = []
    for p in profiles:
        strict = dry_run(p)
        minimal = {'model': p.profile.model.wire_id, 'input': 'Reply OK.', 'max_output_tokens': 32, 'store': False, 'stream': False}
        steps.append({'profile_id': p.profile.id, 'profile_sha256': p.sha256, 'endpoint': p.profile.provider.endpoint,
                      'client': {'library': 'litellm', 'version': '1.106.4', 'api': 'responses'},
                      'minimal_text': {'body': minimal, 'serialized_json': encode(minimal).decode(), 'sha256': digest(minimal), 'dispatches': 1},
                      'strict_initial': strict, 'strict_initial_dispatches': 1,
                      'continuation_dispatches': 1, 'continuation_body': 'Bind exact observed native output and delivered synthetic result before dispatch; currently unavailable',
                      'delta_minimal_to_strict': 'adds frozen instructions, ten schemas, full generation settings and route filters; different request bodies'})
    return {'mode': 'dry-run-only', 'provenance': source_provenance(path), 'authorization': None, 'paid_execution_enabled': False,
            'base_inference_dispatches': 6, 'conditional_identical_json_http_dispatches': 1,
            'maximum_planned_dispatches': 7, 'metadata_dispatches': 0,
            'conditional_control': {'client': 'raw HTTP via pinned HTTPX 0.28.1',
                                    'body': 'identical serialized strict OpenRouter JSON',
                                    'validates_litellm': False, 'implemented': False},
            'runner_implemented': False,
            'aggregate_usd_ceiling': None, 'steps': steps,
            'required': ['fresh explicit paid authorization', 'aggregate USD ceiling', 'current verified prices and reservations',
                         'code/tree and dependency closure hashes', 'isolated live launcher and durable uncertain-cost ledger',
                         'approved private evidence destination', 'local selected credential readiness'],
            'rules': 'No retries, redirects, fallback or stripping. Count each continuation and any newly authorized metadata call. Stop on failure. Do not reuse historical allowance.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['list','inspect','validate','dry-run','comparison-plan','synthetic-roundtrip'])
    parser.add_argument('--profiles', type=Path, default=Path('configs/inference/profiles.json'))
    parser.add_argument('--inference-profile')
    parser.add_argument('--runtime', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.operation == 'list':
            value = list_profiles(args.profiles)
        elif args.operation == 'comparison-plan':
            value = comparison_plan(args.profiles)
        else:
            if not args.inference_profile:
                parser.error('--inference-profile is required')
            resolved = resolve(args.profiles, args.inference_profile)
            if args.operation == 'synthetic-roundtrip':
                if args.runtime is None:
                    parser.error('--runtime is required for the staged offline worker')
                value = roundtrip(resolved, args.runtime)
            else:
                value = dry_run(resolved) if args.operation == 'dry-run' else resolved.inspect()
        print(encode(value).decode())
        return 0
    except Exception:
        # Profile validation errors can echo input. Never print arbitrary errors.
        print('{"status":"blocked","reason":"invalid_or_unready_development_selection"}')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
