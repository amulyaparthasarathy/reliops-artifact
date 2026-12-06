"""Read-only diagnosis of sealed P7 native outputs and blocked next requests.

No provider, cloud, credential reader, or mutable execution ledger is opened.
Output contains hashes and measurements, not private observations or answers.
"""
import argparse
import base64
import copy
import hashlib
import json
import re
from pathlib import Path

from reliops.agent.accounting import Blocked, workload_estimate
from reliops.agent.p7_protocol import P7Transcript, FIELDS, COMMON
from reliops.agent.protocol import INSTRUCTIONS, CONTROL_FRAME
from reliops.evaluation.p7_trace import Memory, grade
from reliops.gateway.contract import Binding, encode, digest


def load(path):
    return json.loads(path.read_bytes())


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def decomposition(body, caps):
    counted = copy.deepcopy(body)
    encrypted = 0
    for item in counted['input']:
        if item.get('type') == 'reasoning':
            encrypted += len(item.get('encrypted_content', '').encode())
            item.pop('encrypted_content', None)
    categories = {
        'instructions_json_bytes': len(encode(counted['instructions'])),
        'tools_json_bytes': len(encode(counted['tools'])),
        'initial_task_context_json_bytes': len(encode(counted['input'][0])),
        'delivered_observations_json_bytes': sum(len(encode(x)) for x in counted['input'][1:]
                                                if x.get('type') == 'function_call_output'),
        'native_continuation_json_bytes': sum(len(encode(x)) for x in counted['input'][1:]
                                              if x.get('type') != 'function_call_output'),
    }
    total = len(encode(counted))
    categories['settings_and_json_framing_bytes'] = total - sum(categories.values())
    framing = 32 * (len(counted['input']) + len(counted['tools']))
    text = '\n'.join(p.get('text', '') for x in counted['input'] if x.get('type') == 'message'
                     for p in x.get('content', []) if p.get('type') == 'output_text')
    return {
        'byte_categories': categories, 'counted_json_bytes': total,
        'utf8_quarter_rounded_up': (total + 3) // 4, 'item_tool_framing_units': framing,
        'reasoning_origin_caps': list(caps), 'reasoning_origin_allowance_units': sum(caps),
        'estimate_units': (total + 3) // 4 + framing + sum(caps),
        'wire_input_json_bytes': len(encode(body)), 'control_frame_limit_bytes': CONTROL_FRAME - 1024,
        'encrypted_content_utf8_bytes_excluded_only_from_estimate': encrypted,
        'common_instructions_utf8_bytes': len((INSTRUCTIONS + COMMON).encode()),
        'evidence_instruction_utf8_bytes': len(body['instructions'].encode()) - len((INSTRUCTIONS + COMMON).encode()),
        'evidence_json_utf8_bytes_subset_of_native_continuation': sum(len(s.encode()) for s in re.findall(r'<evidence>(.*?)</evidence>', text, re.S)),
        'actual_next_request_usage': None,
    }


def diagnose(root, memories=()):
    seal = load(root / 'FINAL_SEAL.json')
    inventory = load(root / 'FINAL_INVENTORY.json')
    assert sha(root / 'FINAL_INVENTORY.json') == seal['inventory_sha256']
    for name, item in inventory['files'].items():
        assert sha(root / name) == item['sha256'], name
    plan = load(root / 'batch-02/production-01/PLAN.approved.json')
    journal = load(sorted(Path(plan['batch_root']).glob('event-*.json'))[-1])['state']
    native = {e['invocation']: e['result'] for e in rows(Path(plan['shared_a']['task_ledger']))
              if e['event'] == 'provider_result'}
    result = {'version': 'p7-saved-diagnosis-v1', 'sealed_files_verified': len(inventory['files']),
              'inventory_sha256': seal['inventory_sha256'], 'plan_sha256': sha(root / 'batch-02/production-01/PLAN.approved.json'),
              'candidate': plan['candidate'], 'source_commit': '2de2b78204299a9773cb792291120688388c0a18',
              'provider_or_cloud_operations': 0, 'b_responses': [], 'numeric_terminations': [], 'cells': []}
    for entry in journal['attempts']:
        case = Path(entry['root'])
        events = rows(case / 'model-transcript.jsonl')
        binding = Binding.model_validate(load(case / 'binding.json'))
        condition = entry['condition']
        graded = grade(binding, events, condition)
        transcript = P7Transcript(binding.episode_id, binding.public()['resources'], Memory(), condition)
        ordinal = 0
        usages = []
        for event in events:
            if event['event'] == 'provider_input':
                assert event['body'] == transcript.input()
                assert workload_estimate(event['body'], transcript.originating_caps, direct=True,
                                         p7_condition=condition) == event['local_workload_estimate']
            elif event['event'] == 'model_output':
                ordinal += 1
                response = event['response']
                original = native[event['invocation']]
                wire = base64.b64decode(original['wire_response_b64'], validate=True)
                assert json.loads(wire) == original['response'] == response
                usages.append(response['usage'])
                transcript.output(event['invocation'], response)
                assessment = transcript.ledger.events[-1]['assessment']
                if condition == 'B':
                    texts = [p['text'] for x in response['output'] if x.get('type') == 'message'
                             for p in x.get('content', []) if p.get('type') == 'output_text']
                    text = '\n'.join(texts)
                    record = assessment['record']
                    result['b_responses'].append({
                        'mechanism': entry['mechanism'], 'response_ordinal': ordinal,
                        'native_wire_sha256': hashlib.sha256(wire).hexdigest(),
                        'native_response_sha256': digest(response), 'native_projection_equal': True,
                        'assistant_text_exists': bool(texts), 'assistant_text_utf8_bytes': len(text.encode()),
                        'opening_delimiters': text.count('<evidence>'), 'closing_delimiters': text.count('</evidence>'),
                        'required_fields_present': {k: isinstance(record, dict) and k in record for k in FIELDS},
                        'status': assessment['status'], 'repair': assessment['repair_decision'],
                        'pre_repair_check_complete': assessment['pre_repair_check_complete'],
                        'claimed_support': record.get('current_support') if isinstance(record, dict) else None,
                        'citation_issues': len(assessment['citation_issues']), 'parser_matches_saved_replay': True,
                        'omission': None if assessment['status'] == 'complete' else
                                    ('assistant_text_without_delimiters' if texts else 'no_assistant_text'),
                    })
            elif event['event'] == 'delivered':
                env = event['envelope']
                receipt = {'kind': 'receipt', **{k: env[k] for k in ('observation_id', 'occurrence', 'sha256')}}
                transcript.delivered(env, receipt, event['acknowledgement'], event['request_id'], event['invocation'])
        result['cells'].append({'cell': entry['mechanism'] + '-' + condition, 'treatment': graded,
                                'trace_sha256': sha(case / 'model-transcript.jsonl')})
        if entry['mechanism'] == 'numeric':
            report = load(case / 'report.json')
            assert report['termination'] == 'workload_estimate_exceeded'
            body = transcript.input()
            try:
                workload_estimate(body, transcript.originating_caps, direct=True, p7_condition=condition)
            except Blocked as exc:
                assert str(exc) == 'workload_estimate_exceeded'
            else:
                raise AssertionError('saved termination not reproduced')
            detail = decomposition(body, transcript.originating_caps)
            detail.update(cell='numeric-' + condition, blocked_next_call=ordinal + 1,
                          last_returned_usage=usages[-1], sum_returned_input_tokens=sum(u['input_tokens'] for u in usages),
                          sum_returned_reasoning_tokens=sum(u['output_tokens_details']['reasoning_tokens'] for u in usages),
                          reconstructed_next_input_sha256=digest(body))
            detail['prospective_memory_fit'] = []
            for memory in memories:
                raw = memory.read_bytes()
                enriched = copy.deepcopy(body)
                enriched['input'].insert(1, {'role': 'user', 'content':
                    'Historical incident memory; not current evidence or authorization.\n' + raw.decode('utf-8')})
                fit = decomposition(enriched, transcript.originating_caps)
                detail['prospective_memory_fit'].append({
                    'memory_sha256': digest(raw), 'memory_utf8_bytes': len(raw),
                    'full_history_preserved': enriched['input'][:1]+enriched['input'][2:] == body['input'],
                    'estimate_units': fit['estimate_units'], 'wire_input_json_bytes': fit['wire_input_json_bytes'],
                    'within_proposed_65536_estimate': fit['estimate_units'] <= 65536,
                    'within_actual_frame': fit['wire_input_json_bytes'] <= CONTROL_FRAME - 1024,
                    'provider_usage': None,
                    'limitation': 'Saved next-request fit only; not a guarantee of completing 32 full-history calls.'})
            result['numeric_terminations'].append(detail)
    assert len(result['b_responses']) == 14
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('p7_root', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--memory', type=Path, action='append', default=[])
    args = parser.parse_args()
    output = diagnose(args.p7_root, args.memory)
    with args.output.open('x') as stream:
        json.dump(output, stream, indent=2, sort_keys=True)
        stream.write('\n')
