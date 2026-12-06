"""Prospective M2-DOC requests; the historical M2 builder stays byte-exact."""
from . import m2_protocol as historical
from .common_tool_docs import GUIDE, VERSION as DOCUMENTATION, documented_functions
from .p5_transcript import SharedTranscript
from .p7_protocol import SCHEMA, OBSERVATION
from reliops.gateway.contract import digest

PROFILE = 'm2-doc-six-condition-v1'
EXPERIMENT = 'm2-doc-development-v1'
CONDITIONS = historical.CONDITIONS
ORDER = historical.ORDER


def request(history, evidence_on, memory=b'', *, compatibility=False):
    body = historical.request(history, evidence_on, memory, compatibility=compatibility)
    body['instructions'] += GUIDE
    body['tools'] = documented_functions()
    return body


def validate_request(body, evidence_on, memory=b'', *, compatibility=False):
    if not isinstance(body, dict) or body != request(
            body.get('input'), evidence_on, memory, compatibility=compatibility):
        raise ValueError('m2_doc_request_not_frozen')
    return body


class M2DocTranscript(historical.M2Transcript):
    def __init__(self, episode_id, catalog, ledger, evidence_on, memory):
        SharedTranscript.__init__(self, episode_id, catalog, ledger, profile=PROFILE)
        self.evidence_on = evidence_on
        self.memory = memory
        ledger.append('m2_protocol', evidence_on=evidence_on, memory_sha256=digest(memory),
                      memory_bytes=len(memory), schema_sha256=digest(SCHEMA),
                      instructions_sha256=digest(request([], evidence_on, memory)['instructions']),
                      observation_version=OBSERVATION)
        ledger.append('m2_doc_protocol', profile=PROFILE, documentation=DOCUMENTATION,
                      tools_sha256=digest(documented_functions()), guide_sha256=digest(GUIDE.encode()))

    def input(self):
        if self.pending is not None:
            raise ValueError('tool_result_pending')
        return request(self.history, self.evidence_on, self.memory)
