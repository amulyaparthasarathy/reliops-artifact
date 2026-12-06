"""One bounded old-token deny probe per retired setup in each fresh fixture.

Only exact archived ephemeral scoped tokens bound by the approved plan are read.
No operator/Azure/provider credential stores, logs, retries or authorization fallback.
This is an operational contamination check, never retrospective reset admission.
"""
import json
import base64
import pathlib
import time
import readiness_policy as p
from operational_handoff import bound
from reliops.gateway.contract import decode


def runtime_root(manifest):
    old=pathlib.Path(manifest['attempt'])
    if manifest['version']=='p5-retired-setup-access-v3':
        p.need(manifest['role'] in ('evaluated','trusted_healthy'),'retired runtime role')
        return old if manifest['role']=='evaluated' else old/'trusted-gate-b'
    return old/'trusted-gate-b'


def tls_identity(manifest):
    if manifest['version']=='p5-retired-setup-access-v1':
        return json.loads(bound(manifest,'connection').read_bytes())['endpoint'],manifest['ca']['sha256']
    # Successful retirement removes the active config. Reuse only the already
    # sealed native description through this trusted parser; never republish it.
    source=bound(manifest,'tls_evidence');old=pathlib.Path(manifest['attempt'])
    inventory=json.loads((old/'SHA256.json').read_bytes())
    p.need(source.parent==runtime_root(manifest) and source.name.endswith('-scoped-api-description.stdout') and
           inventory[str(source.relative_to(old))]==manifest['tls_evidence']['sha256'],'retired TLS source binding')
    clusters=json.loads(source.read_bytes())['clusters'];p.need(len(clusters)==1,'ambiguous retired TLS endpoint')
    cluster=clusters[0]['cluster']
    return cluster['server'],p.sha(base64.b64decode(cluster['certificate-authority-data'],validate=True))


def contract(plan):
    records=plan.get('retired_setup_credentials',[])
    p.need(isinstance(records,list) and len(records)<=(12 if plan.get('managed_lifecycle',{}).get('version')=='p5-managed-lifecycle-v5' else 4),'retired setup credential ceiling')
    for record in records:
        manifest_path=bound({'manifest':record},'manifest')
        p.need(plan['closure'].get(str(manifest_path),{}).get('sha256')==record['sha256'],'retired input outside closure')
        manifest=json.loads(manifest_path.read_bytes())
        p.need(manifest['version'] in ('p5-retired-setup-access-v1','p5-retired-setup-access-v2','p5-retired-setup-access-v3') and manifest['maximum_reads']==1 and
               manifest['request_seconds']==15 and manifest['no_active_sessions'] is True and
               manifest['namespace_uid_cleanup_verified'] is True,'retired access prerequisites')
        old=pathlib.Path(manifest['attempt'])
        p.need(bound(manifest,'identity')==old/'identity.json' and
               bound(manifest,'terminal_inventory')==old/'SHA256.json','retired setup provenance')
        identity=json.loads((old/'identity.json').read_bytes())
        p.need(identity['owner']==plan['owner'] and identity['namespace']==manifest['namespace'],'retired owner/namespace')
        if manifest['version']=='p5-retired-setup-access-v3':
            p.need(plan.get('managed_lifecycle',{}).get('version')=='p5-managed-lifecycle-v5','retired role needs development authority')
        scoped=runtime_root(manifest);prefix=str(scoped.relative_to(old))+'/' if scoped!=old else ''
        token=bound(manifest,'token')
        p.need(token.parent==scoped and token.name.endswith('-scoped-token.stdout'),
               'only the exact archived nested ephemeral scoped token is permitted')
        inventory=json.loads((old/'SHA256.json').read_bytes())
        p.need(inventory[str(token.relative_to(old))]==manifest['token']['sha256'],'retired token inventory binding')
        if manifest['version']=='p5-retired-setup-access-v1':
            for key,rel in (('connection','trusted-gate-b/runtime/config/connection.json'),
                            ('ca','trusted-gate-b/runtime/config/ca.crt')):
                p.need(bound(manifest,key)==old/rel and inventory[rel]==manifest[key]['sha256'],
                       'retired TLS connection binding')
        tls_identity(manifest)
        if not manifest['capability_issued'] and not manifest['observations_issued']:
            p.need(not any(name in inventory for name in tuple(prefix+n for n in ('retired-public.json','scored-journal.jsonl','runtime/public/session.json','runtime/audit/events.jsonl'))),'claimed unissued identity has published history')
        else:
            proof_path=bound(manifest,'offline_identity_denial')
            proof=json.loads(proof_path.read_bytes())
            p.need(proof['old_capability_denied'] is True and proof['old_observation_denied'] is True and
                   proof['actual_sandboxes'] is True,'retired identity denial unresolved')
            p.need(proof['old_binding_sha256']==inventory[prefix+'binding.json'] and
                   proof['old_public_sha256']==inventory[prefix+'retired-public.json'] and
                   proof['old_journal_sha256']==inventory[prefix+'scored-journal.jsonl'] and
                   proof['old_namespace']==manifest['namespace'] and proof['fresh_namespace']!=manifest['namespace'],
                   'retired identity denial provenance')
            for name,sha256 in proof['files'].items():
                path=pathlib.Path(name)
                p.need(not path.is_symlink() and p.sha(path.read_bytes())==sha256,'retired identity proof changed')
            check_root=proof_path.parent/('retired-identity-check-'+manifest['role'] if manifest['version']=='p5-retired-setup-access-v3' else 'retired-identity-check')
            p.need({str(f):p.sha(f.read_bytes()) for f in check_root.rglob('*') if f.is_file()}==proof['files'],
                   'retired identity proof inventory')
            old_binding=json.loads((scoped/'binding.json').read_bytes())
            from reliops.evaluation.p4_support import validate_journal
            for mode,message in (('old-capability',b'capability unavailable'),('old-observation',b'observation unavailable')):
                root=check_root/mode;result=json.loads((root/'process-result.json').read_bytes())
                fresh=json.loads((root/'fresh-binding.json').read_bytes())
                p.need(result=={'client_exit':0,'gateway_exit':0} and message in (root/'client-output.txt').read_bytes() and
                       fresh['namespace']==proof['fresh_namespace'] and fresh['episode_id']!=old_binding['episode_id'] and
                       fresh['initialization_id']!=old_binding['initialization_id'] and
                       fresh['capability_sha256']!=old_binding['capability_sha256'] and
                       not (root/'config').exists() and not (root/'public').exists() and
                       not list((root/'audit/raw').glob('*')),'fresh controlled-runtime denial incomplete')
                validate_journal([json.loads(x) for x in (root/'audit/events.jsonl').read_bytes().splitlines()])
    return records


def verify(cycle,plan):
    results=[]
    for record in contract(plan):
        manifest=json.loads(pathlib.Path(record['path']).read_bytes())
        p.need(cycle.namespace!=manifest['namespace'],'retired namespace reused')
        p.need(time.monotonic()+15<=cycle.deadline,'retired deny check cannot fit current phase')
        identity=decode((cycle.root/'identity.json').read_bytes())
        p.need(identity['namespace']==cycle.namespace and identity['owner']==plan['owner'],'fresh fixture identity')
        api=cycle.core.api_client;cfg=api.configuration
        p.need(cfg.verify_ssl is True and cfg.host.startswith('https://'),'trusted TLS endpoint required')
        endpoint,ca_sha256=tls_identity(manifest)
        p.need(cfg.host.rstrip('/')==endpoint.rstrip('/') and
               p.sha(pathlib.Path(cfg.ssl_ca_cert).read_bytes())==ca_sha256,
               'retired denial endpoint/CA differs')
        token=pathlib.Path(manifest['token']['path']).read_text().strip()
        p.need(token and not any(c.isspace() for c in token),'archived ephemeral token malformed')
        response=api.rest_client.pool_manager.request('GET',cfg.host.rstrip('/')+
            '/api/v1/namespaces/'+cycle.namespace+'/services/nginx-thrift',
            headers={'Authorization':'Bearer '+token,'Accept':'application/json'},
            retries=False,redirect=False,timeout=15,preload_content=False)
        try:status=response.status
        finally:response.close();response.release_conn();del token
        p.need(status in (401,403),'retired scoped token denial not proved')
        results.append({'manifest_sha256':record['sha256'],'http_status':status,'old_token_denied':True,
                        'capability_issued':manifest['capability_issued'],'observations_issued':manifest['observations_issued'],
                        'retrospective_reset_admission':False})
    from recovery_stop import save
    save(cycle.root/'retired-setup-denial.json',{'version':'p5-retired-setup-denial-v1','candidate':plan['candidate'],
         'fresh_namespace':cycle.namespace,'results':results})
    return results
