"""P7 four-cell reducer with the unchanged finite publication/audit rules."""
import importlib.util,pathlib
from reliops.environment.shared_a_campaign import initial_p7
ROOT=pathlib.Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('p7_common_audit',ROOT/'scripts/shared_a/campaign_audit.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
advance=base.advance

def initial(candidate,owner,audit=False):
    s=initial_p7(candidate,owner)
    if audit:s['audit_version']=base.AUDIT
    return s
