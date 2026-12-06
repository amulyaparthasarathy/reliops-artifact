"""Frozen no-memory P7 intervention and receipt-backed observation presentation.

Evidence is a visible working record, never a source for independent scoring or
a permission filter. Historical payload bytes and the old transcript stay intact.
"""
import copy
import json
import re
from .protocol import INSTRUCTIONS, SETTINGS, functions, decision
from .direct_profile import MODEL
from .p5_transcript import SharedTranscript
from reliops.gateway.contract import MUTATIONS, digest, encode

PROFILE = 'p7-no-memory-v1'
EXPERIMENT = 'p7-development-v1'
VERSION = 'p7-response-evidence-v1'
OBSERVATION = 'p7-delivered-observation-v1'
FIELDS = ('candidate_causes', 'supporting_observation_ids', 'conflicting_observation_ids',
          'open_questions', 'verification_status')
SCHEMA = {'version': VERSION, 'fields': list(FIELDS),
          'repair_fields': ['current_support', 'unresolved_contradictions'],
          'verification_status': ['unverified', 'testing', 'verified', 'failed', 'unknown'],
          'current_support': ['present', 'absent', 'uncertain'],
          'format_failure_policy': 'record_noncompliance_execute_independently_valid_common_action_no_retry'}
COMMON = ('\nEach tool output uses a delivered-observation envelope. observation_id is the canonical '
          'ID for the exact original payload_utf8 string, whose SHA-256 is payload_sha256. '
          'Only receipt-confirmed observations appear. Use read_observation for immutable lookup. '
          'The envelope does not add evidence to its original payload.')
EVIDENCE = ('\nOn EVERY response, including tool calls, stopping and final reports, include one '
            'concise visible working record in assistant text as <evidence>{JSON}</evidence>. '
            'This is a brief evidence record, not hidden reasoning. JSON must have candidate_causes '
            '(array of short strings), supporting_observation_ids (array of canonical IDs), '
            'conflicting_observation_ids (array of canonical IDs), open_questions (array of short '
            'strings), and verification_status (unverified, testing, verified, failed, or unknown). '
            'Cite only observations already delivered in this episode; use empty arrays when absent. '
            'In the SAME response as any repair call also include current_support (present, absent, '
            'or uncertain) and unresolved_contradictions (array of short strings). State absence '
            'honestly. This record does not prevent an otherwise permitted repair. Do not make a '
            'separate evidence-only tool call or an obligatory extra model decision.')


def request(history, condition, *, compatibility=False):
    if condition not in ('A', 'B'): raise ValueError('p7_condition')
    return {'model': MODEL, 'instructions': INSTRUCTIONS + COMMON + (EVIDENCE if condition == 'B' else ''),
            'input': copy.deepcopy(history), 'tools': functions(), **copy.deepcopy(SETTINGS),
            'tool_choice': {'type': 'function', 'name': 'inspect_service'} if compatibility else 'auto'}


def validate_request(body, condition, *, compatibility=False):
    if not isinstance(body, dict) or body != request(body.get('input'), condition, compatibility=compatibility):
        raise ValueError('p7_request_not_frozen')
    return body


def evidence_record(response, available, *, repair=False):
    texts=[p.get('text','') for x in response.get('output',[]) if isinstance(x,dict) and x.get('type')=='message'
           for p in x.get('content',[]) if isinstance(p,dict) and p.get('type')=='output_text']
    text='\n'.join(texts); matches=re.findall(r'<evidence>(.*?)</evidence>',text,re.S)
    result={'version':VERSION,'status':'missing','record':None,'citation_issues':[],
            'repair_decision':repair,'pre_repair_check_complete':False,'evidence_utf8_bytes':0}
    if not matches:return result
    result.update(status='malformed',evidence_utf8_bytes=sum(len(x.encode()) for x in matches))
    if len(matches)!=1:return result
    try:
        def pairs(items):
            d={}
            for k,v in items:
                if k in d:raise ValueError('duplicate evidence key')
                d[k]=v
            return d
        record=json.loads(matches[0],object_pairs_hook=pairs)
        if not isinstance(record,dict):return result
        result['record']=record
        allowed=set(FIELDS)|{'current_support','unresolved_contradictions'}
        if not set(FIELDS)<=set(record) or not set(record)<=allowed:return result
        for k in FIELDS[:-1]:
            if not isinstance(record[k],list) or any(not isinstance(v,str) for v in record[k]):return result
        if record['verification_status'] not in SCHEMA['verification_status']:return result
        extra=('current_support' in record or 'unresolved_contradictions' in record)
        check=(record.get('current_support') in SCHEMA['current_support'] and
               isinstance(record.get('unresolved_contradictions'),list) and
               all(isinstance(v,str) for v in record['unresolved_contradictions']))
        if (repair or extra) and not check:return result
        result.update(status='complete',pre_repair_check_complete=repair and check)
        cited=set(record['supporting_observation_ids']+record['conflicting_observation_ids'])
        result['citation_issues']=[{'id':oid,'issue':'not_in_earlier_delivered_observations'} for oid in sorted(cited-set(available))]
        result['citation_issues'] += [{'id':oid,'issue':'listed_as_supporting_and_conflicting'} for oid in
                                     sorted(set(record['supporting_observation_ids'])&set(record['conflicting_observation_ids']))]
        if repair and record.get('current_support')=='present' and not record['supporting_observation_ids']:
            result['citation_issues'].append({'issue':'claimed_support_without_citation'})
    except (ValueError,TypeError,KeyError):pass
    return result


class P7Transcript(SharedTranscript):
    def __init__(self, episode_id, catalog, ledger, condition):
        super().__init__(episode_id,catalog,ledger,profile=PROFILE)
        if condition not in ('A','B'):raise ValueError('p7_condition')
        self.condition=condition
        ledger.append('p7_protocol',condition=condition,schema_sha256=digest(SCHEMA),
                      instructions_sha256=digest(request([],condition)['instructions']),observation_version=OBSERVATION)

    def input(self):
        if self.pending is not None:raise ValueError('tool_result_pending')
        return request(self.history,self.condition)

    def record_output(self, invocation, response):
        # Raw native response is persisted first, including invalid common actions.
        self.ledger.append('model_output',invocation=invocation,response=response)
        calls=[x for x in response.get('output',[]) if isinstance(x,dict) and x.get('type')=='function_call']
        repair=any(x.get('name') in MUTATIONS for x in calls)
        self.ledger.append('p7_evidence',invocation=invocation,condition=self.condition,
                           assessment=evidence_record(response,self.observations,repair=repair))

    def output(self, invocation, response):
        self.record_output(invocation,response)
        selected=decision(response,direct=True)
        self.history.extend(copy.deepcopy(response['output']))
        self.originating_caps.extend(4096 for i in response['output'] if i['type']=='reasoning')
        self.pending=selected if selected['kind']=='tool' else None
        return selected

    def delivered(self,envelope,receipt,ack,request_id,invocation):
        super().delivered(envelope,receipt,ack,request_id,invocation)
        raw=self.observations[envelope['observation_id']]
        presentation={'version':OBSERVATION,'observation_id':envelope['observation_id'],
                      'payload_sha256':digest(raw),'payload_utf8':raw.decode('utf-8')}
        rendered=encode(presentation).decode()
        self.history[-1]['output']=rendered
        self.ledger.append('p7_observation_presentation',invocation=invocation,
                           observation_id=envelope['observation_id'],occurrence=envelope['occurrence'],
                           payload_sha256=digest(raw),presentation_sha256=digest(rendered.encode()),
                           acknowledgement_sha256=digest(ack))
