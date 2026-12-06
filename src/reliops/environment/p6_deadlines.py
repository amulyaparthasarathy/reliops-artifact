"""Trusted scoped-token timing; no token value or hash leaves this function."""
import base64
import json
from datetime import datetime, timezone


def token_deadline(token, binding_expiry, *, now=None):
    now=datetime.now(timezone.utc).timestamp() if now is None else now
    try:
        payload=token.split(b'.')[1]
        claims=json.loads(base64.urlsafe_b64decode(payload+b'='*(-len(payload)%4)))
        start,end=claims['iat'],claims['exp']
        expiry=datetime.fromisoformat(binding_expiry).timestamp()
        if (type(start) is not int or type(end) is not int or not 0<end-start<=900 or
                end-now<660 or expiry-now<660 or expiry-now>900):
            raise ValueError()
    except Exception:
        raise ValueError('fresh_scoped_token_binding_deadline_required') from None
    return {'lifetime_seconds':end-start,'remaining_seconds':min(end,expiry)-now}
