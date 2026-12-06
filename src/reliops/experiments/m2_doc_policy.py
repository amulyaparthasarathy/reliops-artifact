"""Prospective November 24 documentation experiment; no retired allowances."""
import json

from reliops.memory.verified import checked_bytes
from reliops.experiments.m2_successor_policy import POLICY as PREVIOUS_POLICY
from reliops.agent.shared_a_calendar import M2_DOC_CALENDAR

VERSION = 'm2-doc-stage-v1'
AUTHORITY = 'm2-doc-owner-v1'
RECEIVED = 'withheld-utc-31'
SUBMISSION_SHA256 = '710b3455d92098054e82256c5a9a11c7ca4c11ba2d3450c7302e18162298caf7'
POLICY = PREVIOUS_POLICY | {
    'version': VERSION, 'azure_usd': '35', 'combined_usd': '60',
}
CALENDAR = M2_DOC_CALENDAR


def authority(reference):
    value = json.loads(checked_bytes(reference))
    receipt = json.loads(checked_bytes(value['receipt']))
    if not (value['version'] == AUTHORITY and value['source'] == 'current user submission'
            and value['policy'] == POLICY and value['calendar'] == CALENDAR
            and value['lifecycle_route'] == 'ordinary'
            and value['documentation'] == 'common-tool-documentation-option-v1'
            and receipt['version'] == 'm2-doc-owner-receipt-v1'
            and receipt['verbatim'] is True and receipt['received_at'] == RECEIVED
            and receipt['message']['sha256'] == SUBMISSION_SHA256
            and len(checked_bytes(receipt['message'])) == receipt['utf8_bytes'] == 11518):
        raise ValueError('M2-DOC prospective owner authority differs')
    return value


def history(value):
    if not (value['version'] == 'm2-doc-history-v1' and value['authority_retired'] is True
            and value['startups'] == 22 and value['running_seconds'] == 38046.49494552612
            and value['model_usd'] == '6.817772860' and value['outstanding_model_holds'] == 0):
        raise ValueError('M2-DOC historical accounting differs')
    expected = {
        'admission': '5776acf057a7b264a57b74170be7ab821892d8de5c9374f31f47e47da908142b',
        'retirement': '23181619ca2b8a25e631acf245cfa65a49c63c8fa2164818a46427276d88ebaa',
        'inventory': '7e0c36804be533dfbda19a3fdf8044f7a45f53624855cb045fafa00733d714fd',
        'accounting': '703992184434c97d77180bab4787ba02b4733daf9b0c1bb0365d4f3c62665ab1',
        'plan': '0f8716feda99a4583410d7d2067095527320c236d4dee896647a2e7a71ee98bc',
    }
    for key, sha in expected.items():
        if value['anchors'][key]['sha256'] != sha:
            raise ValueError('M2-DOC predecessor anchor differs')
        checked_bytes(value['anchors'][key])
    return value
