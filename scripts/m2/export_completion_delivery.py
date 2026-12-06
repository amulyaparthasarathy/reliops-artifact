"""Export per-request delivery measures from the independently admitted completion matrix."""
import argparse
import csv
import json
from pathlib import Path

from reliops.agent.common_tool_docs import GUIDE
from reliops.evaluation.m2_analysis import load, need, rows, sha
from reliops.evaluation.m2_comparison import analyze_cohort
from reliops.gateway.contract import digest
from reliops.memory.verified import checked_bytes


def export(retirement, expected_hash, output):
    need(sha(retirement) == expected_hash, 'retirement receipt changed')
    receipt = load(retirement)
    before = retirement.parent / 'M2_ADMISSION_BEFORE_RETIREMENT.json'
    admission = Path(receipt['admission']['path'])
    need(checked_bytes(receipt['admission']) == before.read_bytes(), 'retirement admission changed')
    checked_bytes(receipt['plan'])
    stage = json.loads(checked_bytes(receipt['stage_retirement']))
    need(receipt['post_retirement_replay_identical'] and stage['complete_new_matrix']
         and stage['status'] == 'retired_admitted' and stage['remaining_live_authority'] == 0,
         'completed and retired matrix required')
    cohort, traces = analyze_cohort(Path(receipt['plan']['path']), admission)
    need(cohort['candidate'] == stage['candidate'] and
         cohort['common_inputs']['guide_sha256'] == digest(GUIDE.encode()), 'documented cohort differs')
    result = []
    for episode, trace, outcome in zip(cohort['episodes'], traces, load(admission)['outcomes'], strict=True):
        evidence = Path(trace['source_root']) / 'model-transcript.jsonl'
        need(sha(evidence) == episode['trace_sha256'], 'trace changed')
        events = rows(evidence)
        ack = []
        index = 0
        for event in events:
            if event['event'] == 'delivered':
                ack.append(event['acknowledgement'])
            elif event['event'] == 'provider_input':
                index += 1
                body = event['body']
                outputs = sum(item.get('type') == 'function_call_output' for item in body['input'])
                need(body['instructions'].endswith(GUIDE) and event['deliveries'] == ack and
                     outputs == len(ack), 'native documentation/history delivery differs')
                result.append({
                    'episode': episode['episode'],
                    'native_request': index,
                    'common_guide_verified': True,
                    'assigned_memory_present': episode['memory_delivered'],
                    'full_history_verified': outcome['treatment']['full_native_history_verified'],
                    'evidence_on': outcome['treatment']['evidence_on'],
                    'prior_gateway_results_in_input': outputs,
                    'input_sha256': event['input_sha256'],
                    'trace_sha256': episode['trace_sha256'],
                })
        need(index == outcome['treatment']['native_inputs'] == episode['native_responses']
             and len(ack) == outcome['treatment']['receipt_confirmed_presentations'], 'partial request export')
    need(len(result) == cohort['summary']['native_responses'], 'request denominator differs')
    with output.open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=result[0], lineterminator='\n')
        writer.writeheader()
        writer.writerows(result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('retirement', type=Path)
    parser.add_argument('retirement_sha256')
    parser.add_argument('new_output', type=Path)
    args = parser.parse_args()
    export(args.retirement, args.retirement_sha256, args.new_output)
