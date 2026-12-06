"""Verify finite native writer/store retirement evidence, never cancellation.

The collector must retain the actual UID-scoped commands and native responses.
This reader accepts neither an extra absence poll nor a frontend-only teardown.
"""
from reliops.environment.delayed_write import timestamp
from reliops.environment.terminal_store import MONGO, REDIS
from reliops.evaluation.p4_recovery import require
from reliops.gateway.contract import digest

VERSION = 'm12-owned-writer-retirement-v1'


def verify(proof, report):
    require(proof['version'] == VERSION and
            all(proof[k] == report[k] for k in ('episode_id','initialization_id','namespace')),
            'terminal retirement identity/version')
    start = timestamp(proof['reset_started'])
    end = timestamp(proof['namespace_absent_at'])
    require(start <= end <= proof['reset_deadline'] == start+480,
            'retirement changed original reset deadline')
    elapsed=timestamp(proof['namespace_absent_boottime'])-timestamp(proof['reset_started_boottime'])
    require(0<=elapsed<=480 and abs(elapsed-(end-start))<1 and bool(proof['clock_boot_id']),
            'retirement suspend/boot clock differs')
    require(proof['configuration_sha256'] == report['pre_retirement_configuration_sha256'] and
            proof['functional_snapshot_sha256'] == digest(report['final_snapshot']) and
            proof['functional_http_sha256'] == digest(report['final_http']),
            'functional/configuration evidence not preserved')
    namespace = proof['namespace_before']
    require(namespace['metadata']['name'] == report['namespace'] and
            namespace['metadata']['uid'] == proof['namespace_uid'] and
            namespace['metadata']['labels']['reliops-owner'] == proof['owner'] and
            namespace['metadata']['labels']['reliops-session'] == proof['session'],
            'retirement namespace ownership')
    owned = proof['owned_before']
    require(len({(r['kind'],r['metadata']['name']) for r in owned}) == len(owned), 'duplicate retirement inventory')
    deployments = {r['metadata']['name']:r for r in owned if r['kind'] == 'Deployment'}
    require(len(deployments) == 27 and set(MONGO+REDIS) < set(deployments), 'retirement workload membership')
    writers = set(deployments)-set(MONGO+REDIS)
    require(set(proof['writer_deletes']) == writers, 'all owned writers must retire')
    for name in writers:
        intent = proof['writer_deletes'][name]
        require(intent['namespace'] == report['namespace'] and intent['name'] == name and
                intent['body'] == {'preconditions':{'uid':deployments[name]['metadata']['uid']},
                                   'propagationPolicy':'Foreground'} and
                intent['returncode'] == 0 and start <= intent['started'] <= intent['finished'] <= proof['writers_absent_at'] and
                intent['finished']-intent['started'] <= 30,
                'UID-scoped writer retirement incomplete')
    remaining = proof['owned_after_retirement']
    require({r['metadata']['name'] for r in remaining if r['kind'] == 'Deployment'} == set(MONGO+REDIS),
            'writer deployment survived retirement')
    old_pods = {r['metadata']['uid']:r for r in owned if r['kind'] == 'Pod'}
    pods = {r['metadata']['uid']:r for r in remaining if r['kind'] == 'Pod'}
    require(set(pods) <= set(old_pods), 'new/unowned pod during retirement')
    for name,intent in proof['helper_deletes'].items():
        require(name in ('p4-tcp','p5-gate-tcp') and intent['namespace']==report['namespace'] and
                intent['body']=={'preconditions':{'uid':next(p['metadata']['uid'] for p in old_pods.values() if p['metadata']['name']==name)}} and
                intent['returncode']==0 and start<=intent['started']<=intent['finished']<=proof['writers_absent_at'],
                'helper UID retirement differs')
    allowed_pods = {proof['helper_uid']}
    require(set(proof['stores']) == set(MONGO+REDIS), 'store fence set differs')
    last_fence = proof['writers_absent_at']
    earliest_expiry = proof['reset_deadline']+1
    for name, fence in proof['stores'].items():
        uid = fence['pod_uid']; allowed_pods.add(uid)
        require(uid in pods and pods[uid]['metadata']['name'] == fence['pod_name'] and
                pods[uid]['metadata']['namespace'] == report['namespace'] and
                fence['deployment_uid'] == deployments[name]['metadata']['uid'], 'store UID binding differs')
        require(fence['container_before'] == fence['container_after'] ==
                {'container_id':fence['container_id'],'restart_count':fence['restart_count']},
                'store restarted across fence/capture')
        for collection,key in ((list(pods.values()),'container_before'),(proof['pods_after_capture'],'container_after')):
            pod,=[p for p in collection if p['metadata']['uid']==uid]
            status,=pod['status']['containerStatuses']
            require(status['state'].get('running') is not None and fence[key]==
                    {'container_id':status['containerID'],'restart_count':status['restartCount']},
                    'container evidence differs from native inventory')
        require(fence['returncode'] == 0 and
                proof['writers_absent_at'] <= fence['started'] <= fence['finished'] and
                fence['finished']-fence['started'] <= 30, 'store fence command failed/late')
        if name in MONGO:
            require(fence['argv'] == ['mongo','--quiet','--eval','printjsononeline(db.adminCommand({fsync:1,lock:true}))'] and
                    fence['response']['ok'] == 1 and fence['response']['lockCount'] == 1 and
                    fence['terminal_lock']['fsyncLock'] is True, 'Mongo writer fence missing')
        else:
            require(fence['argv'] == ['redis-cli','CLIENT','PAUSE','480000','WRITE'] and
                    fence['response'] == 'OK', 'Redis writer fence missing')
            earliest_expiry = min(earliest_expiry,fence['started']+480)
        last_fence = max(last_fence,fence['finished'])
    require(set(pods) == allowed_pods, 'writer pod survived retirement')
    terminal = report['terminal_snapshot']
    require(last_fence <= terminal['capture_started'] <= terminal['capture_finished'] <= proof['namespace_delete_started'] and
            report['terminal_stores']['capture_started'] >= last_fence and
            report['terminal_stores']['capture_finished'] <= proof['namespace_delete_started'],
            'terminal capture outside closed store interval')
    require(proof['namespace_delete_body'] == {'preconditions':{'uid':proof['namespace_uid']}} and
            proof['namespace_delete_started'] <= end < earliest_expiry and
            proof['namespace_after'] is None and
            not any(p['metadata']['namespace'] == report['namespace'] or p['metadata']['uid'] in old_pods
                    for p in proof['pods_after']['items']), 'store destruction/absence proof incomplete')
    require(not proof['unlock_commands'] and proof['command_trace_complete'] is True,
            'fence release or incomplete native command trace')
    return {'version':VERSION,'bounded_through_retirement':True,
            'retired_at':end,'commit_time':None,'server_side_cancellation_claimed':False}
