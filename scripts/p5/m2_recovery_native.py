"""Allowlisted native evidence from in-memory CLI debug; never save raw debug."""
import ast
import json
import re
from urllib.parse import urlsplit
from m12_plan import need
from recovery_stop import target

HEADERS={'x-ms-client-request-id','x-ms-request-id','x-ms-correlation-request-id',
         'azure-asyncoperation','location','date','content-type'}


def capture(plan,raw):
    need(len(raw)<=16*1024*1024,'native trace size')
    records=[];record=None;section=None;body=None;messages=[]
    for line in raw.decode('utf-8',errors='replace').splitlines():
        marker='azure.cli.core.sdk.policies: '
        if marker in line:messages.append(line.split(marker,1)[1])
        elif messages and messages[-1].lstrip().startswith(('{','[',"b'",'b"')):
            messages[-1]+='\n'+line
    for text in messages:
        if text.startswith('Request URL: '):
            if record is not None:records.append(record)
            url=ast.literal_eval(text[len('Request URL: '):]);u=urlsplit(url)
            if u.scheme!='https' or u.netloc not in ('management.azure.com','withheld-location.invalid.management.azure.com'):
                record=None;continue
            # Never retain identity, credential retrieval, or policy-token payloads.
            path=u.path.lower();cluster=target(plan).lower()
            allowed=path==cluster or (path.startswith('/subscriptions/'+plan['subscription_id'].lower()+
                   '/providers/microsoft.containerservice/locations/withheld-location.invalid/') and
                   any(x in path for x in ('/operations/','/operationstatuses/','/operationresults/')))
            record={'url':url,'request_headers':{},'response_headers':{}} if allowed else None
            section=None;body=None
        elif record is None:continue
        elif text.startswith('Request method: '):record['method']=ast.literal_eval(text[len('Request method: '):])
        elif text=='Request headers:':section='request_headers';body=None
        elif text=='Response headers:':section='response_headers';body=None
        elif text.startswith('Response status: '):record['status']=int(text[len('Response status: '):]);body=None
        elif text=='Request body:':body='request_body';section=None
        elif text=='Response content:':body='response_body';section=None
        elif section:
            match=re.fullmatch(r"\s*'([^']+)': (.+)",text)
            if match and match[1].lower() in HEADERS:
                record[section][match[1].lower()]=ast.literal_eval(match[2])
        elif body:
            try:
                raw_body=ast.literal_eval(text) if text.startswith(("b'",'b"')) else text
                if isinstance(raw_body,bytes):raw_body=raw_body.decode('utf-8')
                value,_=json.JSONDecoder().raw_decode(raw_body.lstrip())
            except (ValueError,SyntaxError,UnicodeError):
                body=None;continue
            if isinstance(value,(dict,list)):
                def sensitive(v):
                    if isinstance(v,dict):return any(k.lower() in ('token','accesstoken','clientsecret','password','kubeconfigs') or sensitive(x) for k,x in v.items())
                    return isinstance(v,list) and any(sensitive(x) for x in v)
                if not sensitive(value):record[body]=value
            body=None
    if record is not None:records.append(record)
    return {'version':'m2-doc-recovery-native-capture-v1','records':records,'raw_debug_retained':False}


def read_proved(plan,event,captures):
    """Join an actual GET response by native server/client identity, not group."""
    http=event.get('httpRequest') or {};props=event.get('properties') or {}
    identities={x for x in (event.get('operationId'),http.get('clientRequestId'),
                            props.get('requestId'),props.get('clientRequestId')) if x}
    asynchronous={v for packet in captures for r in packet['records']
                  if r.get('method')=='PUT' and urlsplit(r['url']).path.lower()==target(plan).lower()
                  for k,v in r['response_headers'].items() if k in ('azure-asyncoperation','location')}
    matches=[]
    for packet in captures:
        for r in packet['records']:
            native={r['request_headers'].get('x-ms-client-request-id'),r['response_headers'].get('x-ms-request-id')}-{None}
            body=r.get('response_body')
            scoped=(isinstance(body,dict) and
                    ((urlsplit(r['url']).path.lower()==target(plan).lower() and body.get('id','').lower()==target(plan).lower())
                     or (r['url'] in asynchronous and isinstance(body.get('status'),str))))
            if (r.get('method')=='GET' and r.get('status')==200 and scoped
                and identities&native and event['resourceId'].lower()==target(plan).lower()
                ):
                matches.append(r)
    return len(matches)==1
