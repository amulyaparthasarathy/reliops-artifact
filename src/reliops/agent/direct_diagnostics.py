"""Reviewed direct API diagnostics; no arbitrary upstream text crosses the worker."""
import re
from .diagnostics import projection, identity
from .direct_profile import selected_model


def fields(value, headers, key):
    if not isinstance(value, dict):return {}
    safe = projection(value, key)
    if selected_model(value.get('model')):safe['model']=value['model']
    result={'accounting_response':safe}
    if safe.get('id'):result['provider_response_id']=safe['id']
    error=value.get('error') if isinstance(value.get('error'),dict) else {}
    for name in ('type','code'):
        allowed={'invalid_request_error','authentication_error','permission_error','rate_limit_error',
                 'server_error','insufficient_quota','model_not_found','invalid_api_key',
                 'unsupported_parameter','invalid_value','context_length_exceeded'}
        if isinstance(error.get(name),str) and error[name] in allowed:result['error_'+name]=error[name]
    # Explanations are fixed reviewed projections, never arbitrary input excerpts.
    message=error.get('message')
    result['safe_message']='No reviewed explanation available.'
    templates=(('Incorrect API key provided','The selected API credential was rejected.'),
               ('You exceeded your current quota','The API reported insufficient quota.'),
               ('Rate limit reached','The API reported a rate limit.'),
               ('The model','The API rejected the selected model or its access; inspect the error code.'),
               ('Unsupported parameter','The API reported an unsupported parameter.'),
               ('Unknown parameter','The API reported an unknown parameter.'),
               ('Invalid schema','The API rejected a function schema.'),
               ('Invalid value','The API reported an invalid parameter value.'))
    if isinstance(message,str) and len(message.encode())<=4096:
        for prefix,text in templates:
            if message.startswith(prefix):result['safe_message']=text;break
    incomplete=value.get('incomplete_details')
    if isinstance(incomplete,dict) and incomplete.get('reason') in ('max_output_tokens','content_filter'):
        result['incomplete_reason']=incomplete['reason']
    limits={}
    for name in ('x-ratelimit-limit-requests','x-ratelimit-limit-tokens','x-ratelimit-remaining-requests',
                 'x-ratelimit-remaining-tokens','x-ratelimit-reset-requests','x-ratelimit-reset-tokens'):
        item=headers.get(name)
        if isinstance(item,str) and re.fullmatch(r'[0-9.hms]{1,32}',item):limits[name]=item
    result['rate_limits']=limits
    return result
