"""Inactive prospective common documentation option; no live profile registration.

Only this explicit offline renderer adds documentation. Frozen request builders,
public argument schemas, permissions, stopping and treatment instructions remain
unchanged. A future caller needs a new common freeze and execution authority.
"""
import copy
from reliops.agent.m2_protocol import request as historical_request
from reliops.agent.protocol import functions
from reliops.gateway.contract import digest

VERSION = 'common-tool-documentation-option-v1'
GUIDE = '''\nCommon tool calling convention (common-tool-documentation-option-v1):
Use the Resource catalog's reference keys as target, not its display names.
The catalog gives each reference's kind, role, ports and container names. A port_ref
is exactly a key in the selected resource's ports mapping, not a target:port pair.
Service, Deployment and Pod references are different even when names are related.
run_diagnostic accepts only a bound stateless Pod, profile="tcp", and a port_ref
from that Pod's catalog entry. It returns TCP reachability, not an application
post-creation/readback test. No functional diagnostic profiles are supported.
Synthetic example only: if the catalog contains pod_example, kind Pod, role
stateless, ports {"rpc": 8080}, the call is run_diagnostic(target="pod_example",
profile="tcp", port_ref="rpc"). This example identifies no actual faulty resource.
Read results contain bounded current observations; logs and events can be partial.
A Deployment's container state can be unknown even when ready_replicas is positive;
its projection is not a direct Pod container-status observation. Inspect the Pod
for its current status. Declarations and TCP reachability have different meanings.
A blocked result reports a denied or stale request and its reason, not a successful
diagnostic or proof about application health. Use catalog references and the
returned reason to interpret it; denial grants no additional permissions. Ordinary
observation and repair budgets still apply. Repairs require the current Service
precondition returned by inspect_service (compare-and-set); stale values return a conflict with no applied change.
Repair permission is independent of evidence-record completeness or support score.
'''
DESCRIPTIONS = {
 'list_workloads':'No arguments. Return current public application Deployment and Pod membership and bounded status, including completeness indicators.',
 'inspect_service':'target: catalog Service reference. Return current selector, ports, identity and Service precondition for compare-and-set.',
 'inspect_endpoints':'target: catalog Service reference. Return its current endpoint membership, readiness, addresses and ports, with completeness indicator.',
 'inspect_workload':'target: catalog Pod or Deployment reference. Return identity, labels, declared ports and bounded current status for that resource kind.',
 'read_logs':'target: catalog Pod reference; container: a container name in that Pod catalog entry. Return a bounded sanitized log tail; completeness is not asserted.',
 'read_events':'No arguments. Return bounded recent events for the permitted resources, with completeness indicators.',
 'run_diagnostic':'target: bound stateless Pod catalog reference; profile: tcp; port_ref: exact key in that Pod catalog ports. Return reachable, refused or unreachable TCP observation with bound identity/address/port. This does not test application create/read behavior.',
 'read_observation':'observation_id: canonical ID of a previously receipt-confirmed observation in this episode. Return the immutable prior observation; this is not a fresh measurement.',
 'set_service_target_port':'target: mutable stateless Service catalog reference; port_ref: exact Service catalog port key; target_port: proposed numeric destination (permitted range 1024..65535); precondition: current inspect_service CAS value. Return applied, noop, blocked, conflict or uncertain result under unchanged gateway policy.',
 'set_service_selector':'target: mutable stateless Service catalog reference; selector: proposed nonempty label dictionary; precondition: current inspect_service CAS value. Protected resources, prohibited selections and stale preconditions remain denied. Return the recorded mutation outcome.',
}


def documented_functions():
    result=copy.deepcopy(functions())
    for tool in result:tool['description']=DESCRIPTIONS[tool['name']]
    return result


def preview_request(history, evidence_on, memory=b''):
    """Render proposed delivered bytes offline. Does not activate a runtime profile."""
    body=historical_request(history,evidence_on,memory)
    body['instructions']+=GUIDE
    body['tools']=documented_functions()
    return body


def identity():
    return {'version':VERSION,'inactive':True,'historical_tools_sha256':digest(functions()),
            'proposed_tools_sha256':digest(documented_functions()),'guide_sha256':digest(GUIDE.encode()),
            'historical_profile':'m2-six-condition-v1','new_live_profile':None}
