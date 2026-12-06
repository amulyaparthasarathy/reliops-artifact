"""P5 startup input qualification and resource-specific LB representation.

No cloud calls. Raw evidence and old plans are never rewritten. The optional
versioned binding permits only a proved Regional Standard LB representation and
the two equivalent, independently checked NIC/IP backend reference collections.
"""
import copy
import json
import pathlib
import re
import sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
import readiness_policy as p

VERSION='p5-startup-inputs-v1'
SYSTEM={'default','kube-system','kube-public','kube-node-lease'}


def retained(plan):
    value=plan.get('retained_namespace_uids')
    p.need(isinstance(value,dict),'retained_namespace_uids must be an explicit namespace-to-UID mapping; null is unresolved')
    p.need(all(isinstance(k,str) and re.fullmatch('[a-z0-9]([-a-z0-9]*[a-z0-9])?',k) and
               len(k)<=63 and k not in SYSTEM and isinstance(v,str) and v.strip()==v and v and
               not any(c.isspace() for c in v) for k,v in value.items()),'malformed retained namespace name/UID')
    p.need(len(set(value.values()))==len(value),'duplicate retained namespace UID')
    p.need(not set(value)&set(plan['namespaces']+plan.get('witness_namespaces',[])),'retained/planned namespace collision')
    return value


def bound(plan,record):
    path=pathlib.Path(record['path'])
    p.need(path.is_absolute() and not path.is_symlink() and p.sha(path.read_bytes())==record['sha256'], 'startup evidence binding changed')
    p.need(plan['closure'].get(str(path),{}).get('sha256')==record['sha256'],'startup evidence outside closure')
    return path


def lb_id(plan):
    return plan['startup_inputs']['load_balancer']['resource_id'].lower()


def tier(plan,item):
    result=copy.deepcopy(item)
    if result.get('id','').lower()!=lb_id(plan):return result
    p.need(result.get('type','').lower()=='microsoft.network/loadbalancers' and
           result['sku']['name']=='Standard' and result['sku'].get('tier') in (None,'Regional'),
           'retained LB SKU/tier changed')
    result['sku']['tier']='Regional'
    return result


def static_lb(plan,item):
    result=tier(plan,item)
    if result.get('id','').lower()==lb_id(plan):
        for pool in result.get('backendAddressPools',[]):
            pool.pop('backendIPConfigurations',None)
            pool.pop('loadBalancerBackendAddresses',None)
    return result


def backend_addresses(pool,expected):
    """Second NIC/IP reference representation, not arbitrary IP backends."""
    rows=pool.get('loadBalancerBackendAddresses',[])
    p.need(isinstance(rows,list),'LB backend address list shape')
    names=set();ids=[]
    for row in rows:
        p.need(set(row)=={'name','networkInterfaceIPConfiguration'} and
               isinstance(row['name'],str) and row['name'] and row['name'] not in names,
               'unsupported/duplicate LB backend address')
        names.add(row['name']);ref=row['networkInterfaceIPConfiguration']
        p.need(isinstance(ref,dict) and set(ref)<= {'id','resourceGroup'} and
               isinstance(ref.get('id'),str) and
               ('resourceGroup' not in ref or ref['resourceGroup'].lower()==p.GROUPS[1]),
               'LB backend NIC reference shape/group')
        ids.append(ref['id'].lower())
    p.need(len(ids)==len(set(ids)) and set(ids)==set(expected),'LB address/NIC membership differs')


def validate(plan):
    mapping=retained(plan)
    if 'startup_inputs' not in plan:return mapping
    rule=plan['startup_inputs'];p.need(rule['version']==VERSION,'startup input version')
    source=bound(plan,rule['namespace_source']);manifest=bound(plan,rule['namespace_manifest'])
    import yaml
    owned=yaml.safe_load(manifest.read_text());meta=owned['metadata']
    p.need(owned['kind']=='Namespace' and meta['name']=='reliops-socialnetwork-dev' and
           meta['labels']=={'app.kubernetes.io/part-of':'reliops','reliops-task':'p2'},'retained namespace project provenance')
    rows=json.loads(source.read_bytes())['items'];matches=[x['metadata'] for x in rows if x['metadata']['name']==meta['name']]
    p.need(len(matches)==1 and mapping=={meta['name']:matches[0]['uid']} and
           all(matches[0].get('labels',{}).get(k)==v for k,v in meta['labels'].items()) and
           all(matches[0].get('annotations',{}).get(k)==v for k,v in meta.get('annotations',{}).items()),
           'retained namespace metadata/UID provenance differs')
    proof=json.loads(bound(plan,rule['load_balancer']['evidence']).read_bytes())
    from prospective import canonical
    expected,=plan['prospective']['expected_static']['lb']
    p.need(expected['id'].lower()==lb_id(plan) and expected['sku']=={'name':'Standard','tier':'Regional'} and
           proof['resource_id'].lower()==lb_id(plan) and proof['expected_static_sha256']==p.digest(expected),
           'LB equivalence target/reviewed configuration differs')
    expected_row,=[x for x in plan['resource_inventory']['node-resources'] if x['id'].lower()==lb_id(plan)]
    p.need(len(proof['observations'])>=2,'LB equivalence lacks detailed/list evidence')
    for observation in proof['observations']:
        detailed=json.loads(bound(plan,observation['detailed']).read_bytes())
        listed=json.loads(bound(plan,observation['listed']).read_bytes())
        one,=[x for x in detailed if x['id'].lower()==lb_id(plan)]
        row,=[x for x in listed if x['id'].lower()==lb_id(plan)]
        p.need(one['sku']=={'name':'Standard','tier':'Regional'} and
               canonical(static_lb(plan,one))==canonical(static_lb(plan,expected)),
               'LB detailed effective configuration differs')
        p.need(p.resource_projection([tier(plan,row)])==p.resource_projection([tier(plan,expected_row)]),
               'LB list representation has another material difference')
    return mapping


if __name__=='__main__':
    validate(json.loads(pathlib.Path(sys.argv[1]).read_bytes()))
