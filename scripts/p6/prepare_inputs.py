#!/usr/bin/env python3
"""Prepare private operational inputs from pinned development definitions.

No cloud/key access. The generated plan is UNREADY until fresh owner/activity,
budget and inventory evidence are reviewed after the credential/smoke gates.
This trusted source is excluded from all evaluated/provider role runtimes.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
from reliops.environment.p4_protocol import Scenario, TASK
from reliops.environment.p6_campaign import PHASE_CAPS, PAIR_SECONDS
from reliops.gateway.contract import digest, encode


def prepare(root,candidate,chart):
    root=root.resolve();repo=Path(__file__).resolve().parents[2]
    if root.is_relative_to(repo):raise ValueError('private_output_outside_checkout_required')
    root.mkdir(mode=0o700)
    source=chart/'charts/compose-post-service/values.yaml'
    if not source.is_file():raise ValueError('pinned_chart_missing')
    scenario=Scenario(version='p4-scenario-v1',split='development',scenario_id='p4-dev-routing-001',
        mechanism='numeric_service_target_port',service='compose-post-service',port_name='9090',injected_port=65000,
        source_revision='b2006cb6458785c1b353d0fd1753db7fe3a30795',public_task=TASK)
    # The existing controller independently verifies the port reference, UID,
    # refused listener, one fault dispatch, and absent activation effects.
    values={'scenario.json':scenario.model_dump(),
            'scenario-provenance.json':{'source_revision':scenario.source_revision,'chart_values_sha256':digest(source.read_bytes()),
                 'definition':'admitted P4 numeric target-port development incident','candidate':candidate},
            'LIVE_PLAN.pending.json':{'version':'p6-campaign-v1','candidate':candidate,'campaign_seconds':7200,
                 'admissions_seconds':5400,'p6_pair_seconds':PAIR_SECONDS,'p6_phase_caps':PHASE_CAPS,
                 'namespaces':['reliops-p4-'+secrets.token_hex(10) for _ in range(4)],
                 'preflight_epoch':None,'forecast_usd':None,'offline_gate_passed':False,
                 'status':'pending_post_handoff_fresh_Azure_evidence'}}
    for name,value in values.items():
        fd=os.open(root/name,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,'wb') as f:f.write(encode(value));f.flush();os.fsync(f.fileno())
    return {'prepared':True,'live_ready':False,'directory':str(root)}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path)
    p.add_argument('--candidate',required=True);p.add_argument('--chart',type=Path,required=True)
    a=p.parse_args();print(json.dumps(prepare(a.output,a.candidate,a.chart),sort_keys=True))
