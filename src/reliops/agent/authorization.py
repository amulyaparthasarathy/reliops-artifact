"""Trusted local readiness handoff; never reads the credential value."""
import os
import stat
from pathlib import Path
from reliops.gateway.contract import decode
from .protocol import PROFILE
from .accounting import Blocked

CREDENTIAL = '/srv/reliops-archive/secrets/.env'
DIRECT_CREDENTIAL = '/srv/reliops-archive/secrets/openai.env'


def validate(record):
    if isinstance(record,dict) and record.get("profile") in ("m2-six-condition-v1","m2-doc-six-condition-v1"):
        from .m2_policy import authorization
        return authorization(record)
    if isinstance(record,dict) and record.get('profile')=='p7-no-memory-v1':
        from .p7_policy import authorization
        return authorization(record)
    if isinstance(record,dict) and record.get("profile")=="p6-openai-a-p5-v1":
        from .shared_a_policy import authorization
        return authorization(record)
    if (not isinstance(record, dict) or set(record) != {'profile', 'credential_path', 'owner_reply', 'candidate', 'price_sha256', 'ready_at'} or
            record['profile'] not in (PROFILE, 'p6-openai-a-v3') or
            record['credential_path'] != (DIRECT_CREDENTIAL if record['profile']=='p6-openai-a-v3' else CREDENTIAL) or
            record['owner_reply'] != 'ready' or not record['ready_at'] or
            any(not isinstance(record[k], str) or len(record[k]) not in (40, 64) for k in ('candidate', 'price_sha256'))):
        raise Blocked('owner_credential_readiness_required')
    return record


def read(path, candidate, price_hash):
    path = Path(path)
    if path.is_symlink():
        raise Blocked('readiness_symlink')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or
                info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_size > 65536):
            raise Blocked('readiness_file_invalid')
        record = validate(decode(os.read(fd, 65537)))
        if ((record['profile'] not in ('p7-no-memory-v1','m2-six-condition-v1','m2-doc-six-condition-v1') and info.st_size>4096) or
            (record['profile']=='p7-no-memory-v1' and info.st_size>16384)):
            raise Blocked('readiness_file_invalid')
    finally:
        os.close(fd)
    if record['candidate'] != candidate or record['price_sha256'] != price_hash:
        raise Blocked('readiness_candidate_changed')
    return record
