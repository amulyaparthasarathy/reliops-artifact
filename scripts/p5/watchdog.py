#!/usr/bin/env python3
"""Independent closeout, tied to the original campaign clock and process identity."""
import os
import pathlib
import signal
import subprocess
import sys
import time
from supervisor import clock_module, elapsed, save, shutdown_evidence, trusted_env
from reliops.gateway.contract import decode
from reliops.gateway.failure import exception_record


def observed_shutdown(plan, root):
    if 'attribution_containment' in plan:
        from attribution_containment import observed,settle_containment
        if observed(plan,root):
            if 'task_budget' in plan:settle_containment(plan,pathlib.Path(os.environ['P5_PLAN']),root)
            return
    if plan.get('version')=='p5-execution-plan-v7' and (root/'power-proof/power.json').is_file():
        from prospective_stop import verify_power_only
        verify_power_only(root)
        # Power is durable before terminal publication. This watchdog return
        # cannot provide the supervisor's audit/admission receipt.
        return
    shutdown_evidence(root,require_v2=plan.get('version') in ('p5-execution-plan-v4','p5-execution-plan-v5','p5-execution-plan-v7'),require_v3=plan.get('version')=='p5-execution-plan-v5',require_prospective=plan.get('version')=='p5-execution-plan-v7')


def owns_process(plan,plan_path,root,pid):
    """Match the exact launcher argv, including plan, batch and campaign."""
    if not all(isinstance(plan.get(k),str) for k in ('python','batch_root')):return False
    lane='m2' if 'm2' in plan else 'm1' if 'm1' in plan else 'p7' if 'p7' in plan else 'shared_a' if 'shared_a' in plan else 'p5'
    script=pathlib.Path(__file__).resolve().parents[1]/lane/'supervisor.py'
    from m2_recovery_contract import enabled,route
    try:batch=route(plan,root)[1] if enabled(plan) else plan['batch_root']
    except ValueError:return False
    expected=[plan['python'],'-B',str(script),str(plan_path.absolute()),
              batch,str(root.absolute())]
    try:
        parts=pathlib.Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        return parts==[p.encode() for p in expected]+[b'']
    except FileNotFoundError: return False


def monitor(plan_path,root,pid):
    plan=decode(plan_path.read_bytes()); anchor=decode((root/'clock-anchor.json').read_bytes())
    owned=lambda:owns_process(plan,plan_path,root,pid)
    while not (root/'STOPPED').exists():
        if 'attribution_containment' in plan:
            from attribution_containment import observed
            if observed(plan,root):return observed_shutdown(plan,root)
        age=elapsed(anchor,clock_module.sample())
        # CLOSING announces the parent's normal shutdown. It is neither a
        # failure nor a receipt, and must not interrupt an in-budget closeout.
        if age>=6120 or not owned(): break
        time.sleep(5)
    if (root/'STOPPED').exists():
        observed_shutdown(plan,root)
        return
    if owned():
        try: os.kill(pid,signal.SIGTERM)
        except ProcessLookupError:
            pass  # Parent exited after the identity check; continue safe takeover.
    # Independent safe-closeout path remains available if the parent dies. It
    # never deletes namespaces and never adopts unknown ownership. The existing
    # stop primitive independently verifies ownership and shutdown evidence.
    while elapsed(anchor,clock_module.sample())<6600 and owned() and not (root/'STOPPED').exists():
        time.sleep(5)
    if not (root/'STOPPED').exists():
        remaining=7200-elapsed(anchor,clock_module.sample())
        if 'attribution_containment' in plan:
            from attribution_containment import location,remaining as containment_remaining
            if (location(root)/'transition.json').exists():remaining=containment_remaining(plan,root)
        if remaining<=0: raise ValueError('campaign deadline; no new stop dispatch')
        with (root/'watchdog-closeout.log').open('xb') as log:
            env=trusted_env.build(plan,plan_path,root);leases=()
            if 'attribution_containment' in plan:
                from attribution_containment import inherited_leases,lease_environment
                leases=inherited_leases(plan);env.update(lease_environment(leases))
            child=subprocess.Popen(['bash',str(pathlib.Path(__file__).with_name('management.sh')),'stop'],
                                   stdout=log,stderr=subprocess.STDOUT,start_new_session=True,
                                   env=env,pass_fds=leases)
            try: code=child.wait(timeout=remaining)
            except BaseException:
                os.killpg(child.pid,signal.SIGKILL)
                child.wait(timeout=5)
                raise
            if code!=0:
                if 'attribution_containment' in plan:
                    from attribution_containment import observed
                    if observed(plan,root):return observed_shutdown(plan,root)
                raise ValueError('watchdog stop failed; shutdown unverified')
    observed_shutdown(plan,root)


def run(plan_path,root,pid):
    try:
        return monitor(plan_path,root,pid)
    except BaseException as exc:
        power_verified=False
        if plan_path.is_file() and (root/'power-proof/power.json').is_file():
            try:
                from prospective_stop import verify_power_only
                verify_power_only(root);power_verified=True
            except (ValueError,KeyError,OSError):pass
        save(root/'WATCHDOG_FAILURE.json',{'reason':type(exc).__name__,'resume_allowed':False,
             'power_verified':power_verified,'experimental_admission':False,'cause':exception_record(exc)})
        raise

if __name__=='__main__': run(pathlib.Path(sys.argv[1]),pathlib.Path(sys.argv[2]),int(sys.argv[3]))
