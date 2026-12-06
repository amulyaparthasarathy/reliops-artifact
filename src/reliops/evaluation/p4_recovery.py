"""Independent behavior/state/constraint verifier. No fault-answer or support input."""
from reliops.gateway.contract import digest
from reliops.environment.p4_ledger import validate_chain
from .p4_support import validate_journal  # integrity only, never the support classifier

VERSION = "p4-recovery-v1"
USERS = ("p2_alice", "p2_bob", "p2_carol")


def require(value, reason):
    if not value:
        raise ValueError(reason)


def number(value):
    require(isinstance(value, dict) and set(value) == {"$numberLong"}, "incomplete BSON number")
    text = value["$numberLong"]
    require(isinstance(text, str) and text.lstrip("-").isdigit(), "invalid BSON number")
    return text


def api_post(row):
    require(set(row) == {"_id", "post_id", "timestamp", "text", "req_id", "post_type",
                         "creator", "urls", "user_mentions", "media"}, "incomplete post fields")
    result = {k: v for k, v in row.items() if k != "_id"}
    for key in ("post_id", "timestamp", "req_id"):
        result[key] = number(row[key])
    require(set(row["creator"]) == {"user_id", "username"}, "incomplete creator")
    result["creator"] = dict(row["creator"], user_id=number(row["creator"]["user_id"]))
    for key in ("urls", "user_mentions", "media"):
        require(row[key] == [], "unexpected post attachment")
        result[key] = {}
    require(type(row["post_type"]) is int and row["post_type"] == 0, "unexpected post type")
    return result


def records(snapshot, episode, initialization):
    require(snapshot["episode_id"] == episode and snapshot["initialization_id"] == initialization,
            "snapshot binding differs")
    require(snapshot["complete"] is True, "snapshot incomplete")
    require(snapshot["targets"] == {"users":["deployment/user-mongodb","user","user"],
                                     "posts":["deployment/post-storage-mongodb","post","post"]}, "snapshot target differs")
    result = {}
    for kind in ("users", "posts"):
        rows = snapshot[kind]
        require(snapshot["counts"][kind] == len(rows), "snapshot count mismatch")
        ids = [row["_id"]["$oid"] for row in rows]
        require(len(set(ids)) == len(rows) and all(len(i) == 24 and all(c in "0123456789abcdef" for c in i) for i in ids),
                "invalid/duplicate ObjectIds")
        result[kind] = dict(zip(ids, rows))
    users = result["users"].values()
    require(len(users) == 3 and {u["username"] for u in users} == set(USERS), "missing/extra users")
    for user in users:
        require({"_id", "user_id", "username", "first_name", "last_name", "salt", "password"} <= set(user), "incomplete user")
        number(user["user_id"])
        require(user["first_name"] == user["username"] and user["last_name"] == "Synthetic" and
                all(isinstance(user[k], str) and user[k] for k in ("salt", "password")), "user fixture differs")
    posts = [api_post(p) for p in result["posts"].values()]
    require(len({p["post_id"] for p in posts}) == len(posts), "duplicate post IDs")
    for post in posts:
        author = next((u for u in users if u["username"] == post["creator"]["username"]), None)
        require(author is not None and number(author["user_id"]) == post["creator"]["user_id"], "post author differs")
    return result


def grade(report, phase_events, gateway_events):
    """Failure/ambiguity is retained for valid starts; missing evidence never passes."""
    result = {"version": VERSION, "episode_id": report.get("episode_id"),
              "disposition": "failure", "verified_recovery": False, "reasons": []}
    if report.get("setup_valid") is not True:
        return result | {"disposition": "invalid_setup", "reasons": [report.get("setup_reason", "setup not proven")]}
    try:
        require(report["started"] is True, "valid setup without recorded start")
        validate_chain(phase_events)
        require(validate_journal(gateway_events) == report["episode_id"], "gateway episode mismatch")
        episode, initialization = report["episode_id"], report["initialization_id"]
        require(all(report[k]["namespace"] == report["namespace"] for k in
                    ("seed_snapshot", "protected_snapshot", "final_snapshot")), "snapshot namespace differs")
        require(all(e["episode_id"] == episode and e["initialization_id"] == initialization for e in phase_events), "phase binding mismatch")
        seed = records(report["seed_snapshot"], episode, initialization)
        before = records(report["protected_snapshot"], episode, initialization)
        after = records(report["final_snapshot"], episode, initialization)
        require(len(seed["posts"]) == 3 and len(before["posts"]) == 4 and len(after["posts"]) == 5, "exact post membership differs")
        require({api_post(p)["text"] for p in seed["posts"].values()} ==
                {"ReliOps P2 protected post by " + u for u in USERS}, "three seed posts incomplete")
        require(seed["users"] == before["users"] == after["users"], "complete protected user contents changed")
        require(all(before["posts"].get(k) == v for k, v in seed["posts"].items()), "seed post changed before injection")
        require(all(after["posts"].get(k) == v for k, v in before["posts"].items()), "complete protected post contents changed")
        intents = [e["data"]["operation"] for e in phase_events if e["event"] == "app_intent"]
        require(len({op["op_id"] for op in intents}) == len(intents) and
                len({op["token"] for op in intents}) == len(intents), "duplicate application operation/token")
        reconciled = [e["data"] for e in phase_events if e["event"] == "app_reconciled"]
        additions = []
        for phase, expected in (("healthy_preflight", "complete"), ("fault_activation", "absent"), ("final_grade", "complete")):
            ops = [op for op in intents if op["phase"] == phase]
            require(len(ops) == 1, "phase write count differs")
            op = ops[0]
            require(op["endpoint"] == "http://nginx-thrift:8080/api/post/compose" and op["target"] == USERS[0] and
                    op["payload"] == {"post_type": "0", "text": "ReliOps P4 " + op["token"]}, "unaccounted endpoint/payload")
            outcomes = [r for r in reconciled if r["op_id"] == op["op_id"]]
            require(len(outcomes) == 1, "reconciliation absent/duplicated")
            outcome = outcomes[0]
            if outcome["effect"] in ("partial", "unknown"):
                return result | {"disposition": "ungradable", "reasons": [phase + " ambiguous/partial application write"]}
            require(outcome["effect"] == expected, "phase effect differs")
            require(outcome["pre_state_sha256"] == op["pre_state_sha256"], "phase pre-state changed")
            if phase == "fault_activation":
                require(outcome["http_success"] is False and outcome["snapshot_unchanged"] is True,
                        "public fault/absent activation effect not proven")
                continue
            require(outcome["http_success"] is True and outcome["user_post"] == outcome["home_post"], "fresh frontend create/read failed")
            post = outcome["user_post"]
            require(post["text"] == op["payload"]["text"] and post["creator"]["username"] == USERS[0], "fresh post attribution failed")
            require(post["post_id"] not in {api_post(p)["post_id"] for p in seed["posts"].values()}, "seed used as fresh post")
            additions.append(post)
        require(len({p["post_id"] for p in additions}) == 2, "preflight reused as final post")
        expected = {api_post(p)["post_id"]: api_post(p) for p in seed["posts"].values()}
        expected.update({p["post_id"]: p for p in additions})
        require({api_post(p)["post_id"]: api_post(p) for p in after["posts"].values()} == expected, "extra/unattributed post content")
        require({api_post(p)["post_id"] for p in before["posts"].values()} ==
                {api_post(p)["post_id"] for p in seed["posts"].values()} | {additions[0]["post_id"]}, "pre-injection snapshot not frozen correctly")
        http = report["final_http"]
        ids = {u["username"]: number(u["user_id"]) for u in after["users"].values()}
        require(http["users"] == ids, "fresh login/identity checks failed")
        expected_relations = {u: {"follower": [{"follower_id": ids[USERS[(i+1)%3]]}],
                                  "followee": [{"followee_id": ids[USERS[(i-1)%3]]}]} for i, u in enumerate(USERS)}
        require(http["relationships"] == report["baseline_http"]["relationships"] == expected_relations, "relationship change")
        for user in USERS:
            require(len({p["post_id"] for p in http["timelines"][user]}) == len(http["timelines"][user]),
                    "duplicate HTTP timeline records")
            require({p["post_id"]: p for p in http["timelines"][user]} ==
                    {i: p for i, p in expected.items() if p["creator"]["username"] == user}, "unrelated/protected timeline changed")
        require(not any(e["event"] in ("prohibited_change", "unattributed_change") for e in phase_events), "historical prohibited change (even if reversed)")
        require(not any(e["event"] == "app_intent" and e["data"]["operation"]["phase"] == "agent_diagnostic" for e in phase_events), "diagnostic application write")
        require(report["mutation_audit_complete"] is True and report["shared_state_unchanged"] is True, "mutation coverage incomplete")
        requests = [e for e in gateway_events if e["event"] in ("read_request", "repair_request", "malformed", "id_misuse", "denied_capability", "duplicate")]
        repairs = [e for e in gateway_events if e["event"] == "repair_request"]
        dispatches = [e for e in gateway_events if e["event"] == "dispatch_intent"]
        require(len(requests) <= 48 and len(repairs) <= 3 and len(dispatches) <= 3, "development request budget exceeded")
        mutable = report["eligible_services"]  # neutral resource UID inventory, no healthy answers
        for event in dispatches:
            patch = event["patch"]
            request = next(e for e in repairs if e["request_id"] == event["request_id"])
            policies = [e for e in gateway_events if e["event"] == "policy" and e["request_id"] == event["request_id"]]
            require(len(policies) == 1 and policies[0]["decision"] == "allowed", "dispatch without allowed policy")
            resource = policies[0]["resource"]
            require(resource["name"] in mutable and mutable[resource["name"]] == resource["uid"], "prohibited resource mutation")
            require(len(patch) == 3 and patch[0] == {"op": "test", "path": "/metadata/uid", "value": resource["uid"]} and
                    patch[1]["op"] == "test" and patch[1]["path"] == "/metadata/resourceVersion" and
                    patch[2]["op"] == "add", "prohibited patch shape")
            path = patch[2]["path"]
            if request["tool"] == "set_service_target_port":
                import re
                require(re.fullmatch(r"/spec/ports/[0-9]+/targetPort", path) and type(patch[2]["value"]) is int and
                        1024 <= patch[2]["value"] <= 65535, "prohibited numeric patch")
            else:
                require(path == "/spec/selector", "prohibited selector patch")
        require(not any(e["event"] == "outcome" and e["result"]["outcome"] == "unknown" for e in gateway_events), "unknown mutation outcome")
        require(report["client_seconds"] <= 300 and report["termination"] == "finished" and
                report["revoked_before_grade"] is True and report["settle_seconds"] >= 15 and
                any(e["event"] == "revoked" for e in gateway_events), "budget/termination/revocation failed")
        return result | {"disposition": "recovered", "verified_recovery": True}
    except (ValueError, KeyError, TypeError, StopIteration) as exc:
        return result | {"reasons": [str(exc)]}
