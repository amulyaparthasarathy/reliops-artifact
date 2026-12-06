"""Native direct OpenAI Responses through pinned LiteLLM and a fixed HTTP guard."""
import re
import signal
import time
from .provider import FixedHTTP, litellm
from .direct_profile import ROUTE, BASE, validate_request
from .diagnostics import ProviderFailure, diagnostic


def invoke(key, body, seconds, *, invocation, compatibility=False, transport=None, p7_condition=None, m2_treatment=None, m2_profile='m2-six-condition-v1'):
    if m2_treatment is not None:
        if p7_condition is not None: raise ValueError("mixed treatment contracts")
        from .m2_profiles import protocol
        protocol(m2_profile).validate_request(body,*m2_treatment,compatibility=compatibility)
    elif m2_profile != 'm2-six-condition-v1':
        raise ValueError('documentation profile requires M2 treatment')
    elif p7_condition is None:
        validate_request(body, compatibility=compatibility)
    else:
        from .p7_protocol import validate_request as validate_p7
        validate_p7(body,p7_condition,compatibility=compatibility)
    handler=FixedHTTP(key,body,seconds,transport=transport,direct=True,client_request_id=invocation)
    started=time.monotonic();previous=signal.getsignal(signal.SIGALRM)
    if signal.getitimer(signal.ITIMER_REAL)[0]:
        handler.close();raise ValueError('provider_timer_already_active')
    def expired(*_):raise TimeoutError('provider_total_timeout')
    signal.signal(signal.SIGALRM,expired);signal.setitimer(signal.ITIMER_REAL,seconds)
    try:
        response=litellm.responses(model=ROUTE,api_base=BASE,api_key=key,
            **{k:v for k,v in body.items() if k!='model'},
            timeout=seconds,num_retries=0,max_retries=0,client=handler)
        if handler.calls!=1 or handler.raw is None:raise ValueError('native_dispatch_not_established')
        wrapper=getattr(response,'id',None)
        if not isinstance(wrapper,str) or not re.fullmatch(r'resp_[A-Za-z0-9_+=/:-]{1,2000}',wrapper) or key in wrapper:wrapper=None
        return {'response':handler.raw,'wire_response_b64':handler.wire_b64,
                'provider_response_id':handler.raw.get('id'),'wrapper_response_id':wrapper,
                'request_id':handler.request_id,'client_request_id':invocation,
                'native_dispatches':handler.calls,'provider':'OpenAI',
                'rate_limits':handler.evidence.get('rate_limits',{}),
                'latency_seconds':time.monotonic()-started}
    except Exception as exc:
        raise ProviderFailure(diagnostic(exc,stage=handler.stage,dispatch=handler.dispatch,
            elapsed=time.monotonic()-started,state=handler.evidence,key=key)) from None
    finally:
        signal.setitimer(signal.ITIMER_REAL,0);signal.signal(signal.SIGALRM,previous);handler.close()
