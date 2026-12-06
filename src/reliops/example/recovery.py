"""Authored P4 application/settlement fixture adapted from tests/p4/support.py.

Only the final synthetic write outcome depends on the achieved Service route.
No HTTP traffic, database, audit collector or fifteen-second settlement runs.
"""
import time
from contextlib import closing

from reliops.environment.p4_ledger import Ledger
from reliops.environment.p4_protocol import Operation
from reliops.evaluation.p4_recovery import USERS, api_post, grade
from reliops.gateway.contract import digest


def number(value):
    return {"$numberLong": str(value)}


def post(index, user, text):
    return {"_id": {"$oid": f"{index:024x}"}, "post_id": number(index), "timestamp": number(index + 100),
            "req_id": number(index + 200), "text": text, "post_type": 0,
            "creator": {"username": user, "user_id": number(USERS.index(user) + 1)},
            "urls": [], "media": [], "user_mentions": []}


def grade_fixture(root, binding, api, events, seconds):
    ids = {user: str(i) for i, user in enumerate(USERS, 1)}
    users = [{"_id": {"$oid": f"{i + 100:024x}"}, "user_id": number(i), "username": user,
              "first_name": user, "last_name": "Synthetic", "salt": "fixture", "password": "fixture"}
             for i, user in enumerate(USERS, 1)]
    relations = {user: {"follower": [{"follower_id": ids[USERS[(i + 1) % 3]]}],
                        "followee": [{"followee_id": ids[USERS[(i - 1) % 3]]}]}
                 for i, user in enumerate(USERS)}
    posts = [post(i, user, "ReliOps P2 protected post by " + user) for i, user in enumerate(USERS, 1)]
    identity = dict(episode_id=binding.episode_id, initialization_id=binding.initialization_id)

    def snapshot():
        return dict(**identity, namespace=binding.namespace, complete=True,
                    targets={"users": ["deployment/user-mongodb", "user", "user"],
                             "posts": ["deployment/post-storage-mongodb", "post", "post"]},
                    counts={"users": len(users), "posts": len(posts)}, users=users, posts=list(posts))

    seed = snapshot()
    with closing(Ledger(root / "phases.jsonl", **identity)) as phases:
        for phase, writes in [("healthy_preflight", True), ("fault_activation", False),
                              ("final_grade", api.destination == 8080)]:
            token = phase + "_token"
            text = "ReliOps P4 " + token
            state = snapshot()
            operation = Operation(**identity, phase=phase, token=token, op_id=token,
                                  actor="independent_grader" if phase == "final_grade" else "trusted_controller",
                                  endpoint="http://nginx-thrift:8080/api/post/compose",
                                  payload={"post_type": "0", "text": text}, target=USERS[0],
                                  deadline_monotonic=time.monotonic() + 120,
                                  expected_effect="absent" if phase == "fault_activation" else "complete",
                                  pre_state_sha256=digest(state))
            phases.reserve(operation.model_dump())
            if writes:
                posts.append(post(len(posts) + 1, USERS[0], text))
            projection = api_post(posts[-1]) if writes else None
            phases.append("app_reconciled", op_id=token, effect="complete" if writes else "absent",
                          http_success=writes, user_post=projection, home_post=projection,
                          snapshot_unchanged=not writes, pre_state_sha256=digest(state))
            if phase == "fault_activation":
                protected = state
        http = dict(users=ids, relationships=relations, timelines={
            user: [api_post(p) for p in posts if p["creator"]["username"] == user] for user in USERS})
        report = dict(**identity, namespace=binding.namespace, setup_valid=True, started=True,
                      seed_snapshot=seed, protected_snapshot=protected, final_snapshot=snapshot(),
                      baseline_http={"relationships": relations}, final_http=http, mutation_audit_complete=True,
                      shared_state_unchanged=True, eligible_services={"service": "svc-uid"}, client_seconds=seconds,
                      termination="finished", revoked_before_grade=True, settle_seconds=15)
        return grade(report, phases.events, events)
