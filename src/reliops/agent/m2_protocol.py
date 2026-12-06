"""Direct frozen memory plus the unchanged P7 evidence procedure and envelope."""
import copy
from .p7_protocol import P7Transcript, COMMON, EVIDENCE, SCHEMA, OBSERVATION, evidence_record
from .protocol import INSTRUCTIONS, SETTINGS, functions
from .direct_profile import MODEL
from .p5_transcript import SharedTranscript
from reliops.gateway.contract import digest

PROFILE='m2-six-condition-v1'
EXPERIMENT='m2-development-v1'
CONDITIONS=('A','B','C+','C-','D+','D-')
ORDER=(('selector','A'),('numeric','D-'),('selector','C+'),('numeric','B'),
       ('selector','D-'),('numeric','C+'),('selector','B'),('numeric','C-'),
       ('selector','D+'),('numeric','A'),('selector','C-'),('numeric','D+'))
MEMORY_PREFIX='\nHistorical incident memory follows. It is prior experience, not current observation or authorization. Adapt it only using current permitted observations.\n<incident_memory>\n'
MEMORY_SUFFIX='\n</incident_memory>'


def request(history, evidence_on, memory=b'', *, compatibility=False):
    if type(evidence_on) is not bool or not isinstance(memory,bytes) or len(memory)>4096:
        raise ValueError('m2_treatment_input')
    text=memory.decode('utf-8',errors='strict')
    if '\x00' in text:raise ValueError('m2_memory_nul')
    return {'model':MODEL,'instructions':INSTRUCTIONS+COMMON+(MEMORY_PREFIX+text+MEMORY_SUFFIX if memory else '')+(EVIDENCE if evidence_on else ''),
            'input':copy.deepcopy(history),'tools':functions(),**copy.deepcopy(SETTINGS),
            'tool_choice':{'type':'function','name':'inspect_service'} if compatibility else 'auto'}


def validate_request(body,evidence_on,memory=b'',*,compatibility=False):
    if not isinstance(body,dict) or body!=request(body.get('input'),evidence_on,memory,compatibility=compatibility):
        raise ValueError('m2_request_not_frozen')
    return body


class M2Transcript(P7Transcript):
    def __init__(self,episode_id,catalog,ledger,evidence_on,memory):
        SharedTranscript.__init__(self,episode_id,catalog,ledger,profile=PROFILE)
        self.evidence_on=evidence_on;self.memory=memory
        # Only the procedure toggle and exact narrative enter this trusted relay;
        # causal assignment labels and source provenance are never supplied.
        ledger.append('m2_protocol',evidence_on=evidence_on,memory_sha256=digest(memory),memory_bytes=len(memory),
                      schema_sha256=digest(SCHEMA),instructions_sha256=digest(request([],evidence_on,memory)['instructions']),
                      observation_version=OBSERVATION)

    def input(self):
        if self.pending is not None:raise ValueError('tool_result_pending')
        return request(self.history,self.evidence_on,self.memory)

    def record_output(self, invocation, response):
        from reliops.gateway.contract import MUTATIONS
        self.ledger.append('model_output',invocation=invocation,response=response)
        calls=[x for x in response.get('output',[]) if isinstance(x,dict) and x.get('type')=='function_call']
        self.ledger.append('m2_evidence',invocation=invocation,evidence_on=self.evidence_on,
            assessment=evidence_record(response,self.observations,repair=any(x.get('name') in MUTATIONS for x in calls)))
