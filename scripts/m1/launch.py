"""Qualified M1 launch; no provider readiness or model dispatch."""
import json
import os
import pathlib
import sys
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/p5'))
from trusted_env import build
from m12_plan import validate_m1, need


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('plan', type=pathlib.Path)
    parser.add_argument('campaign', type=pathlib.Path)
    a = parser.parse_args(); plan = json.loads(a.plan.read_bytes())
    need(sys.executable == plan['python'] and str(a.campaign) in plan['campaign_paths'], 'M1 pinned launch binding')
    validate_m1(plan)
    from task_budget import require_active, exposure
    require_active(plan, a.plan); exposure(plan)
    args = [plan['python'], '-B', str(ROOT / 'scripts/m1/supervisor.py'), str(a.plan), plan['batch_root'], str(a.campaign)]
    os.execve(args[0], args, build(plan, a.plan, a.campaign))


if __name__ == '__main__':
    main()
