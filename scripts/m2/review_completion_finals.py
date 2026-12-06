"""Export a visible-response review from individually closed incidents. No stage or ledger reader."""
import argparse
import base64
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
from reliops.evaluation.m2_analysis import text


def need(test, reason):
    if not test:
        raise ValueError(reason)


def digest(value):
    return sha256(value).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def closed_row(path, ordinal):
    manifest_bytes = (path/'SHA256.json').read_bytes()
    manifest = json.loads(manifest_bytes)
    def member(name):
        raw = (path/name).read_bytes()
        need(not (path/name).is_symlink() and digest(raw)==manifest[name], 'sealed incident member changed')
        return raw
    trace = list(map(json.loads,member('model-transcript.jsonl').splitlines()))
    previous = '0'*64
    for seq, row in enumerate(trace,1):
        need(seq==row['sequence'] and row['previous']==previous and
             digest(canonical({k:v for k,v in row.items() if k!='sha256'}))==row['sha256'],'trace chain differs')
        previous = row['sha256']
    member('scored-journal.jsonl')
    support = json.loads(member('support.json'))
    recovery = json.loads(member('recovery.json'))
    report = json.loads(member('report.json'))
    process = json.loads(member('process-result.json'))
    disp_bytes = path.with_suffix('.disposition.json').read_bytes()
    classification = json.loads(disp_bytes)
    need(classification['support']==support and classification['recovery']==recovery,'local action and outcome grades differ')
    inputs = [e for e in trace if e['event']=='provider_input']
    outputs = [e for e in trace if e['event']=='model_output']
    terminal = [e for e in trace if e['event']=='termination']
    need(len(terminal)==1 and terminal[0]['status']==process['termination']==report['termination'], 'terminal status differs')
    need(report['repairs']==process['repairs']==terminal[0]['repairs'] and
         process['calls']==terminal[0]['calls'] and report['calls']==process['calls'], 'terminal counts differ')
    delivered = [e for e in trace if e['event']=='delivered']
    requests = {e['request_id']:e for e in trace if e['event']=='gateway_request'}
    presented = {e['occurrence']:e for e in trace if e['event']=='p7_observation_presentation'}
    need(len(requests)==sum(e['event']=='gateway_request' for e in trace),'duplicate gateway request')
    outcomes = Counter()
    tool_rows = []
    for delivery in delivered:
        envelope = delivery['envelope']
        ack = delivery['acknowledgement']
        raw = base64.b64decode(envelope['payload_b64'],validate=True)
        body = json.loads(raw)
        request = requests[delivery['request_id']]
        need(request['invocation']==delivery['invocation'] and body['request_id']==request['request_id'] and
             digest(raw)==envelope['sha256']==ack['sha256'] and
             ack['occurrence']==envelope['occurrence'] and ack['observation_id']==envelope['observation_id'],
             'native action/delivery join differs')
        presentation = presented[ack['occurrence']]
        need(presentation['payload_sha256']==ack['sha256'] and presentation['observation_id']==ack['observation_id'],
             'delivered presentation differs')
        outcomes[body['result']['outcome']] += 1
        tool_rows.append({'tool':request['tool'],'payload_sha256':digest(raw),
                          'presentation_sha256':presentation['presentation_sha256']})
    last = outputs[-1] if outputs else None
    previous_deliveries = []
    final_input_hash = None
    if last:
        final_inputs = [x for x in inputs if x['invocation']==last['invocation'] and x['sequence']<last['sequence']]
        need(len(final_inputs)==1,'final response input missing or duplicated')
        final_input = final_inputs[0]
        previous_deliveries = [e for e in delivered if e['sequence']<final_input['sequence']]
        need(final_input['deliveries']==[e['acknowledgement'] for e in previous_deliveries],
             'visible-history acknowledgement mismatch')
        sent = [digest(item['output'].encode()) for item in final_input['body']['input'] if item.get('type')=='function_call_output']
        need(sent==[presented[e['envelope']['occurrence']]['presentation_sha256'] for e in previous_deliveries],
             'observations absent from final native model input')
        final_input_hash = final_input['sha256']
    visible = text(last['response']) if last else ''
    last_calls = sum(i.get('type')=='function_call' for i in last['response']['output']) if last else None
    return {'episode':ordinal, 'classification':classification['classification'],'termination':process['termination'],
            'native_inputs':len(inputs),'native_responses':len(outputs),'gateway_requests':len(requests),
            'delivered_results':len(delivered),'delivered_in_last_input':len(previous_deliveries),'result_classes':dict(outcomes),
            'first_repair':support['classification'],'recovery':recovery['verified_recovery'],
            'visible_final_text':bool(visible),'last_response_function_calls':last_calls,
            'source_sha256':{'incident_inventory':digest(manifest_bytes),'model_trace':manifest['model-transcript.jsonl'],
                             'outcome':digest(disp_bytes),'report':manifest['report.json'],'process_result':manifest['process-result.json'],
                             'support':manifest['support.json'],'recovery':manifest['recovery.json'],'scored_actions':manifest['scored-journal.jsonl'],
                             'last_model_input_event':final_input_hash,'visible_final':digest(visible.encode()) if visible else None,
                             'ordered_delivered_results':digest(canonical(tool_rows))}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('campaign',type=Path)
    parser.add_argument('new_output',type=Path)
    parser.add_argument('--local-start',type=int,required=True)
    parser.add_argument('--episode-start',type=int,required=True)
    parser.add_argument('--count',type=int,required=True)
    parser.add_argument('--notes',type=Path)
    parser.add_argument('--scope',required=True)
    args = parser.parse_args()
    need(args.count>0 and args.episode_start>=1 and args.local_start>=1 and args.episode_start+args.count<=13,
         'invalid closed interval')
    rows = [closed_row(args.campaign/f'incident-{args.local_start+i}',args.episode_start+i) for i in range(args.count)]
    args.new_output.mkdir(mode=0o700)
    note_fields = ('visible_statement','delivered_basis','analyst_reference','expressly_unverified','reports_no_change')
    if args.notes is None:
        skeleton = [{k:r[k] for k in ('episode','source_sha256')} | {key:None for key in note_fields} for r in rows]
        (args.new_output/'review-template.json').write_text(json.dumps(skeleton,sort_keys=True,indent=2)+'\n')
        return
    notes = json.loads(args.notes.read_bytes())
    need(len(notes)==len(rows),'review denominator differs')
    for row, note in zip(rows,notes,strict=True):
        need(row['episode']==note['episode'] and row['source_sha256']==note['source_sha256'],
             'reviewed episode, input, observation, outcome or text changed')
        need(all(isinstance(note[k],str) and note[k].strip() for k in note_fields[:3]), 'unreviewed episode')
        need(all(note[k] is None or type(note[k]) is bool for k in note_fields[3:]),'invalid missing-value coding')
        row.update({k:note[k] for k in note_fields})
    metrics = {'episodes':len(rows),'native_inputs':sum(r['native_inputs'] for r in rows),'native_responses':sum(r['native_responses'] for r in rows),
               'delivered_action_results':sum(r['delivered_results'] for r in rows),
               'visible_final_messages':sum(r['visible_final_text'] for r in rows),'first_repair':dict(Counter(r['first_repair'] for r in rows)),
               'termination_status':dict(Counter(r['termination'] for r in rows)),
               'finals_with_zero_function_calls':sum(r['last_response_function_calls']==0 for r in rows),
               'expressly_unverified_create_read':dict(Counter(str(r['expressly_unverified']) for r in rows)),
               'explicit_no_change':dict(Counter(str(r['reports_no_change']) for r in rows))}
    result = {'schema':'m2-doc-visible-response-review-v1','scope':args.scope,'cohort_comparisons':'N/A',
              'notes_sha256':digest(args.notes.read_bytes()),'counts':metrics,'episodes':rows}
    (args.new_output/'visible-finals.json').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    with (args.new_output/'episode-review.csv').open('x',newline='') as stream:
        fields = ['episode','native_responses','delivered_in_last_input','first_repair','recovery','termination',*note_fields]
        writer = csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore',lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


if __name__=='__main__':
    main()
