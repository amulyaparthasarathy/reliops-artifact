"""P7 entrypoint in the existing provider sandbox; only this role reads its key."""
import time
from .p7_policy import authorization,price,dispatch_seconds
from .p7_protocol import PROFILE,validate_request
from .accounting import workload_estimate,Blocked
from .credentials import read_key
from .diagnostics import ProviderFailure,diagnostic
from .protocol import CONTROL_FRAME
from reliops.gateway.contract import digest
from reliops.gateway.wire import receive,send


def serve(receive_message,send_message,*,direct_credential='/credential/openai.env',direct_inference=None):
    init=receive_message()
    if set(init)!={'kind','authorization','inventory','slot','campaign'} or init['kind'] not in ('initialize_p7','initialize_p7_preflight'):
        raise Blocked('p7_worker_initialization')
    approval=authorization(init['authorization'],live=direct_inference is None)
    inventory=price(init['inventory'],live=direct_inference is None)
    if approval['price_sha256']!=digest(inventory):raise Blocked('p7_price_changed')
    preflight=init['kind']=='initialize_p7_preflight';slot=init['slot']
    if type(init['campaign']) is not int or not 1<=init['campaign']<=4:raise Blocked('p7_campaign')
    if type(slot) is not int or not (slot==0 if preflight else 1<=slot<=4):raise Blocked('p7_slot')
    condition='B' if preflight else approval['cells'][slot-1]['condition']
    production=direct_inference is None
    if production:
        from .direct_provider import invoke
        direct_inference=invoke
    key=read_key(direct_credential,assignment='OPENAI_API_KEY')
    send_message({'status':'initialized','profile':PROFILE})
    while True:
        try:message=receive_message()
        except EOFError:return
        started=time.monotonic()
        try:
            if (set(message)!={'kind','body','seconds','originating_caps','invocation','compatibility'} or
                message['kind']!='generate' or type(message['compatibility']) is not bool or
                (message['compatibility'] and not preflight)):
                raise Blocked('p7_worker_operation')
            validate_request(message['body'],condition,compatibility=message['compatibility'])
            workload_estimate(message['body'],message['originating_caps'],direct=True,
                              compatibility=message['compatibility'],p7_condition=condition)
            if production:dispatch_seconds(approval,inventory,'preflight' if preflight else 'episode',message['seconds'])
            result=direct_inference(key,message['body'],message['seconds'],invocation=message['invocation'],
                                    compatibility=message['compatibility'],p7_condition=condition)
            send_message({'status':'ok','result':result})
        except Exception as exc:
            detail=exc.detail if isinstance(exc,ProviderFailure) else diagnostic(exc,key=key,elapsed=time.monotonic()-started)
            send_message({'status':'error','diagnostic':dict(detail,candidate=approval['candidate'],profile=PROFILE)})
            return
        if preflight:return


if __name__=='__main__':
    import sys
    serve(lambda:receive(sys.stdin.fileno(),CONTROL_FRAME,time.monotonic()+900),
          lambda value:send(sys.stdout.fileno(),value,CONTROL_FRAME,time.monotonic()+5))
