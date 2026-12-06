"""Independent M2 treatment/history replay, separate from recovery/support."""
from collections import Counter
from reliops.agent.m2_protocol import M2Transcript
from reliops.agent.protocol import decision
from reliops.gateway.contract import Binding,MUTATIONS,digest

def need(value,message):
    if not value:raise ValueError(message)

class Memory:
    def __init__(self):self.events=[]
    def append(self,event,**data):self.events.append({'event':event,**data})

def grade(binding,events,evidence_on,memory_bytes):
    binding=Binding.model_validate(binding);memory=Memory()
    from reliops.agent.m2_profiles import transcript as transcript_class
    transcript=transcript_class(binding.execution_profile)(binding.episode_id,binding.public()['resources'],memory,evidence_on,memory_bytes)
    models=set();native_invalid=False;calls=0;repeated_bytes=0;inputs=[]
    for event in events:
        kind=event['event']
        if kind=='provider_input':
            need(not native_invalid and event['body']==transcript.input(),'M2 full native history/request differs')
            need(event['input_sha256']==digest(event['body']),'M2 model input hash differs')
            from reliops.gateway.contract import encode
            repeated_bytes+=len(encode(event['body']['input']));inputs.append(event)
        elif kind=='model_output':
            calls+=1;response=event['response']
            if response.get('model'):models.add(response['model'])
            try:transcript.output(event['invocation'],response)
            except ValueError:native_invalid=True
        elif kind=='delivered':
            envelope=event['envelope'];receipt={'kind':'receipt',**{k:envelope[k] for k in ('observation_id','occurrence','sha256')}}
            transcript.delivered(envelope,receipt,event['acknowledgement'],event['request_id'],event['invocation'])
    names={'shared_context','m2_protocol','model_output','m2_evidence','delivered','p7_observation_presentation','m2_doc_protocol'}
    actual=[{k:v for k,v in e.items() if k not in ('sequence','previous','sha256')} for e in events if e['event'] in names]
    need(actual==memory.events,'M2 treatment/presentation replay differs')
    assessments=[e['assessment'] for e in memory.events if e['event']=='m2_evidence']
    counts=Counter(e['status'] for e in assessments)
    return {'version':'m2-treatment-regrade-v1','evidence_on':evidence_on,'memory_sha256':digest(memory_bytes),'model_responses':calls,
            'native_inputs':len(inputs),'native_common_action_unparseable':native_invalid,
            'evidence_records':{k:counts[k] for k in ('complete','missing','malformed')},
            'citation_issues':sum(len(e['citation_issues']) for e in assessments),
            'repair_responses':sum(e['repair_decision'] for e in assessments),
            'pre_repair_checks_complete':sum(e['pre_repair_check_complete'] for e in assessments),
            'evidence_utf8_bytes':sum(e['evidence_utf8_bytes'] for e in assessments),
            'serialized_history_bytes_across_calls':repeated_bytes,'returned_models':sorted(models),
            'full_native_history_verified':True,'receipt_confirmed_presentations':len(transcript.deliveries),
            'support_claims_are_not_independent_scores':True}
