#!/usr/bin/env python3
"""P7 entrypoint reusing trusted campaign orchestration and safety closeout."""
import importlib.util,pathlib,sys
ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/p5'))
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
base=load('p7_common_supervisor',ROOT/'scripts/shared_a/supervisor.py')
audit=load('p7_audit',ROOT/'scripts/p7/campaign_audit.py')
class Ledger(base.Ledger):
    initial=staticmethod(audit.initial)
    advance=staticmethod(audit.advance)
Supervisor=base.Supervisor
controller_command=base.controller_command
verify_closure=base.verify_closure
if __name__=='__main__':base.main()
