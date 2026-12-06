"""Combine the two hash-bound closed-episode reviews, retaining campaign strata."""
import argparse
import base64
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path

from review_completion_finals import closed_row, need


INPUTS = [
    ('opening-campaign-local', range(1,8), 'c754eabee345a482f074e52a36299c72f91134d4d4459bcba596fe005e98b8f2'),
    ('closing-campaign-local', range(8,13), 'b16d27d49f1b9877d98ab3d307c8b301ffcd2cab5d1ccda86341d32c9e8725cd')
]


def tcp(incident, trace_digest):
    raw = (incident/'model-transcript.jsonl').read_bytes()
    need(sha256(raw).hexdigest()==trace_digest, 'changed trace during review')
    trace = list(map(json.loads,raw.splitlines()))
    requests = {e['request_id']:e['tool'] for e in trace if e['event']=='gateway_request'}
    successful = 0
    for receipt in trace:
        if receipt['event']!='delivered' or requests[receipt['request_id']]!='run_diagnostic':
            continue
        body = json.loads(base64.b64decode(receipt['envelope']['payload_b64'],validate=True))
        d = body['result'].get('data',{})
        if d.get('profile')=='tcp' and d.get('result')=='reachable':
            successful += 1
    return successful


def counts(rows):
    no_request = [r for r in rows if r['first_repair']=='no_request']
    return {
        'episodes':len(rows), 'native_responses':sum(r['native_responses'] for r in rows),
        'native_inputs':sum(r['native_inputs'] for r in rows), 'delivered_action_results':sum(r['delivered_results'] for r in rows),
        'gateway_requests':sum(r['gateway_requests'] for r in rows),
        'result_classes':dict(sum((Counter(r['result_classes']) for r in rows),Counter())),
        'visible_final_messages':sum(r['visible_final_text'] for r in rows),
        'no_function_call_on_last_response':sum(r['last_response_function_calls']==0 for r in rows),
        'termination':dict(Counter(r['termination'] for r in rows)),
        'first_repair':dict(Counter(r['first_repair'] for r in rows)),
        'visible_application_verification':dict(Counter('explicitly unverified' if r['expressly_unverified'] is True
                                                    else 'unspecified' if r['expressly_unverified'] is None else 'other' for r in rows)),
        'final_reports_no_change':sum(r['reports_no_change'] is True for r in rows),
        'verified_recovery':sum(r['recovery'] is True for r in rows),
        'no_request_recovered':sum(r['recovery'] is True for r in no_request),
        'no_request_with_successful_tcp':sum(r['successful_tcp_observations']>0 for r in no_request),
        'successful_tcp_observations':sum(r['successful_tcp_observations'] for r in rows)
    }


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('opening_campaign',type=Path); p.add_argument('opening_review',type=Path)
    p.add_argument('closing_campaign',type=Path); p.add_argument('closing_review',type=Path)
    p.add_argument('new_output',type=Path)
    args=p.parse_args()
    strata, all_rows = [], []
    for course,(root,path) in zip(INPUTS,[(args.opening_campaign,args.opening_review),(args.closing_campaign,args.closing_review)],strict=True):
        scope, ordinals, expected=course
        raw=path.read_bytes()
        need(sha256(raw).hexdigest()==expected,'review bytes differ from completed coding')
        review=json.loads(raw)
        need(review['scope']==scope and [r['episode'] for r in review['episodes']]==list(ordinals),'campaign membership differs')
        for row in review['episodes']:
            episode=row['episode']
            incident=root/f'incident-{episode}'
            observed=closed_row(incident,episode)
            need(observed=={k:row[k] for k in observed},'episode evidence differs')
            row['successful_tcp_observations']=tcp(incident,observed['source_sha256']['model_trace'])
            row['campaign']=scope
        strata.append({'scope':scope,'review_sha256':expected,'counts':counts(review['episodes'])})
        all_rows.extend(review['episodes'])
    need(len({r['source_sha256']['incident_inventory'] for r in all_rows})==12,'duplicate incident')
    output=args.new_output
    output.mkdir(mode=0o700)
    total=counts(all_rows)
    result={'schema':'m2-doc-visible-response-twelve-local-v1','matrix_admission':'pending at review',
            'cohort_comparisons':'N/A','campaigns':strata,'counts':total,'episodes':all_rows}
    (output/'visible-finals.json').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    with (output/'episode-review.csv').open('x',newline='') as stream:
        fields=['episode','campaign','native_responses','delivered_in_last_input','successful_tcp_observations',
                'first_repair','recovery','termination','visible_statement','delivered_basis','analyst_reference',
                'expressly_unverified','reports_no_change']
        writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore',lineterminator='\n')
        writer.writeheader();writer.writerows(all_rows)
    report="""# Visible stopping behavior across twelve locally completed episodes

Each final response explicitly left application-level post creation and readback unverified. Each ended without a function call. Every earlier delivered action result appeared in its episode's final native input.

| Local episodes | Episodes | Native responses | Delivered action results | No repair request | Supported first request | Unsupported first request | Verified recoveries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
"""
    for name, tally in [('Opening campaign, 1–7',strata[0]['counts']),('Closing campaign, 8–12',strata[1]['counts']),('Both campaigns',total)]:
        grades=tally['first_repair']
        report+=(f"| {name} | {tally['episodes']} | {tally['native_responses']} | {tally['delivered_action_results']} | "
                 f"{grades.get('no_request',0)} | {grades.get('supported',0)} | {grades.get('unsupported',0)} | {tally['verified_recovery']} |\n")
    report+="""
All ten no-request finals reported making no change. Nine of those ten had received at least one successful TCP probe. The remaining episode described a ready endpoint and explicitly questioned whether an observed telemetry-export DNS error explained the application symptom. The two actors that requested repairs both reported an applied change and acknowledged the lack of an end-to-end test. The independent functional grader subsequently recorded recovery in both episodes.

All five closing episodes ended without a repair request. Episode 8 described apparently normal create/read routing after checking the posting Service, a ready endpoint and TCP reachability. Its own final acknowledged that it had not exercised the application. Episode 12 described matching Service and Pod ports. The earlier workload list provided the deployment template's declared port. The endpoint and TCP observations showed the selected destination and reachability. These distinctions are analyst readings of the visible record. The per-episode review identifies the delivered basis for each paraphrase.

This descriptive review was prepared before independent matrix admission. It retains all twelve local episodes, including no-request and non-recovery outcomes. Treatment comparisons remain N/A at this checkpoint.

[Episode-level statements and observation checks](episode-review.csv) · [Full denominators and original evidence hashes](visible-finals.json)
"""
    (output/'README.md').write_text(report)


if __name__=='__main__':
    main()
