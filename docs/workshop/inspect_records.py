"""Read the expanded tool guidance CSVs shipped with this workshop."""
import argparse
import csv
from pathlib import Path


DATA = Path(__file__).resolve().parents[1] / "reviews" / "completion-matrix" / "data"
CONDITIONS = ("A", "B", "C+", "C-", "D+", "D-")
COLUMNS = {
    "episodes": "episode target condition native_responses repair_requests support recovery termination",
    "treatment": "episode evidence_on requests_with_verified_memory verified_full_history_requests c_d_bytes_equal",
    "delivery": "episode native_request input_sha256 assigned_memory_present prior_gateway_results_in_input",
    "responses": "episode response input_sha256 evidence_status citation_validation_applicable citation_issue_count citation_issue_classes decision",
    "actions": "episode response tool outcome",
}


def read_csv(name):
    path = DATA / f"{name}.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        missing = set(COLUMNS[name].split()).difference(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path.name} lacks columns: {', '.join(sorted(missing))}")
        return list(reader)


def index(rows, key):
    result = {}
    for row in rows:
        value = row[key]
        if value in result:
            raise ValueError(f"duplicate {key} {value} within selection")
        result[value] = row
    return result


def inspect(tables, episode, detail):
    number = episode["episode"]
    rows = {name: [r for r in table if r["episode"] == number] for name, table in tables.items()}
    if len(rows["treatment"]) != 1:
        raise ValueError(f"episode {number} needs one treatment row")
    treatment = rows["treatment"][0]
    delivery = index(rows["delivery"], "native_request")
    responses = index(rows["responses"], "response")
    actions = index(rows["actions"], "response")
    total = int(episode["native_responses"])
    ordinals = [str(i) for i in range(1, total + 1)]
    if set(ordinals) != delivery.keys() or delivery.keys() != responses.keys():
        raise ValueError(f"episode {number} has mismatched request and response ordinals")
    if any(delivery[i]["input_sha256"] != responses[i]["input_sha256"] for i in ordinals):
        raise ValueError(f"episode {number} has mismatched response input identities")
    memory = sum(d["assigned_memory_present"] == "True" for d in delivery.values())
    if memory != int(treatment["requests_with_verified_memory"]):
        raise ValueError(f"episode {number} has conflicting memory delivery counts")
    if detail:
        pair = treatment["c_d_bytes_equal"] if memory else "unassigned"
        print(f"Episode {number} | {episode['target']} {episode['condition']} | "
              f"full history {treatment['verified_full_history_requests']}/{total} | "
              f"memory {memory}/{total} | C/D byte equality {pair}")
        print("response | prior results | record | citation issues | action and outcome")
        for i in ordinals:
            r = responses[i]
            action = actions.get(i)
            outcome = f"{action['tool']} {action['outcome']}" if action else r["decision"]
            citations = r["citation_issue_count"] if r["citation_validation_applicable"] == "True" else "not assessed"
            if r["citation_issue_classes"]:
                citations += " " + r["citation_issue_classes"].replace("|", ", ")
            print(i, delivery[i]["prior_gateway_results_in_input"], r["evidence_status"],
                  citations, outcome, sep=" | ")
        print(f"repair requests {episode['repair_requests']} | first repair {episode['support']} | "
              f"recovery {episode['recovery']} | termination {episode['termination']}")
    else:
        complete = sum(r["evidence_status"] == "complete" for r in responses.values())
        assessed = [r for r in responses.values() if r["citation_validation_applicable"] == "True"]
        issues = sum(int(r["citation_issue_count"]) for r in assessed)
        print(episode["condition"], number, f"{memory}/{total}",
              f"{complete}/{total}" if treatment["evidence_on"] == "True" else "not requested",
              issues if assessed else "not assessed", episode["repair_requests"], episode["support"],
              episode["recovery"], episode["termination"], sep=" | ")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    views = parser.add_subparsers(dest="view", required=True)
    views.add_parser("numeric", help="compare the port-number episodes in condition order")
    detail = views.add_parser("episode", help="inspect one episode in response order")
    detail.add_argument("number", help="episode ordinal from episodes.csv")
    args = parser.parse_args()
    try:
        tables = {name: read_csv(name) for name in COLUMNS}
        if args.view == "numeric":
            numeric = index((r for r in tables["episodes"] if r["target"] == "numeric"), "condition")
            if numeric.keys() != set(CONDITIONS):
                raise ValueError("expected one numeric episode for each of the six conditions")
            print("condition | episode | memory | complete | issues | repairs | first repair | recovery | termination")
            for condition in CONDITIONS:
                inspect(tables, numeric[condition], detail=False)
        else:
            episodes = index(tables["episodes"], "episode")
            if args.number not in episodes:
                parser.error(f"unknown episode {args.number}. See episodes.csv for the available ordinals.")
            inspect(tables, episodes[args.number], detail=True)
    except (OSError, csv.Error, ValueError) as exc:
        parser.exit(1, f"Cannot read the workshop export: {exc}\n")


if __name__ == "__main__":
    main()
