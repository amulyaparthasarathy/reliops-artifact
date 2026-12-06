"""Neutral common context. No treatment, scenario, controller or saved answers."""
from .contract import ARGS, digest

VERSION='p5-shared-context-v1'
RULES='''For this fixture, each eligible stateless Service has exactly one current
Deployment with the same name. This is a fixture convention, not a general
Kubernetes rule. Validate current Deployment match labels against its Pod-template
labels. Use complete current application Pod membership and readiness. Excluded
helper Pods have none of the public selection keys service, app, or
app.kubernetes.io/name. Protected database Pods remain in the public scope.
Empty endpoints and an arbitrary reachable Pod do not identify an intended
backend. Declarations nominate ports; bound positive TCP establishes reachability.
Incomplete, contradictory or nonunique evidence does not establish a repair.
Tools return receipt-confirmed observations. Repairs use current Service CAS.
A permitted repair does not require an evidence record or a support classification.
'''


def context(catalog):
    tools={name:model.model_json_schema() for name,model in sorted(ARGS.items())}
    body={'version':VERSION,'fixture_rules':RULES,'tools':tools,'catalog_sha256':digest(catalog)}
    return body|{'sha256':digest(body)}


def validate(value,catalog):
    if value!=context(catalog): raise ValueError('common context/tool/catalog mismatch')
