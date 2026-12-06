"""Rebuild the final case-study claims, tables and figures from public evidence."""
import argparse
import csv
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from reliops.agent.m2_protocol import ORDER


ROOT = Path(__file__).resolve().parents[2]
REVIEWS = Path("docs/reviews")
ORIGINAL = REVIEWS / "m2-analysis-20261124"
MATRIX = REVIEWS / "completion-matrix"
DOC = MATRIX / "data"
RESULT = REVIEWS / "2026-11-26_M2_DOC_COMPLETION_RESULTS.json"
TERMINAL = REVIEWS / "2026-11-26_M2_DOC_COMPLETION.md"
FINALS = REVIEWS / "completion-visible-finals/visible-finals.json"
COMPARE = MATRIX / "comparison/by-condition.csv"
BASE = "41475f42d18c1ed4324a6742679cb3efb5787c4c"


M1 = REVIEWS / "2026-11-23_M1_TARGET_ADMISSION_RESULTS.json"
MARKER = "8037c6410303fe3fdb76312173e883cb96f8022ba55824ba7a4c79aabe2baf2e"
DOC_ANNOTATION = REVIEWS / "completion-visible-finals/episode-review.csv"
COHORTS = (("M2", ORIGINAL), ("DOC", DOC))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def json_file(path):
    return json.loads((ROOT / path).read_bytes())


def table(path):
    with (ROOT / path).open(newline="") as stream:
        return list(csv.DictReader(stream))


def require(test, reason):
    if not test:
        raise ValueError(reason)


def verify_inputs(root):
    names = set()
    for line in (root / "docs/final/inputs.sha256").read_text().splitlines():
        expected, name = line.split("  ", 1)
        require(name not in names, f"duplicate input {name}")
        names.add(name)
        require(sha(root / name) == expected, f"changed input {name}")
    return names


def verify_decision():
    # Bind the accepted section while allowing future additions to the decision log.
    log = (ROOT / "docs/DECISIONS.md").read_text()
    start = log.index("## DELIVERY-003:")
    decision = log[start:log.index("## ", start + 3)]
    require(hashlib.sha256(decision.encode()).hexdigest() ==
            "a9c3df1660367e544e5082573ea407ab6ad380a8ce12a7db5726dafa11569da5", "D1 decision changed")


def boolean(value):
    return {"true": True, "false": False}[value.lower()]


def validate_rows(episodes, responses, actions):
    require([(e["target"], e["condition"]) for e in episodes] == list(ORDER), "matrix order")
    require([int(e["episode"]) for e in episodes] == list(range(1, 13)), "episode identities")
    expected_actions = []
    expected_responses = []
    for e in episodes:
        rr = [r for r in responses if r["episode"] == e["episode"]]
        expected_responses.extend((e["episode"], str(n)) for n in range(1, int(e["native_responses"]) + 1))
        require(rr and rr[-1]["decision"] == "finish", "missing visible finish")
        for r in rr:
            require((r["target"], r["condition"]) == (e["target"], e["condition"]), "response cell")
            require(boolean(r["evidence_on"]) == (e["condition"] in ("B", "D+", "D-")), "assignment")
            if r["decision"] == "tool":
                expected_actions.append((r["episode"], r["response"], r["tool"], boolean(r["repair_request"])))
        repairs = sum(boolean(r["repair_request"]) for r in rr)
        require(repairs == int(e["repair_requests"]) and (repairs == 0) == (e["support"] == "no_request"),
                "repair denominator")
    require(expected_responses == [(r["episode"], r["response"]) for r in responses], "response membership")
    require(expected_actions == [(a["episode"], a["response"], a["tool"], boolean(a["is_repair"]))
                                 for a in actions], "response/action join")


def condition_counts(episodes, responses, actions):
    on = [r for r in responses if boolean(r["evidence_on"])]
    complete = [r for r in on if r["evidence_status"] == "complete"]
    diagnostics = [a for a in actions if a["tool"] == "run_diagnostic"]
    counts = dict(episodes=len(episodes), recovered=sum(boolean(e["recovery"]) for e in episodes),
                  native_responses=len(responses), evidence_responses=len(on),
                  complete_with_citation_issue=sum(int(r["citation_issue_count"]) > 0 for r in complete),
                  citation_issues=sum(int(r["citation_issue_count"]) for r in on),
                  diagnostic_requests=len(diagnostics), diagnostic_accepted=sum(a["outcome"] == "read" for a in diagnostics))
    for category in ("supported", "unsupported", "ambiguous", "no_request"):
        counts[category] = sum(e["support"] == category for e in episodes)
    for category in ("complete", "missing", "malformed"):
        counts[category] = sum(r["evidence_status"] == category for r in on)
    require(sum(counts[k] for k in ("complete", "missing", "malformed")) == len(on), "format denominator")
    return counts


def inspection_rows(prefix, directory, episodes, actions):
    # Both exporters hash {tool, arguments}. inspect_service takes only target.
    annotations = directory / "episodes.csv" if prefix == "M2" else DOC_ANNOTATION
    notes = {r["episode"]: r for r in table(annotations)}
    rows = []
    for e in episodes:
        number = e["episode"]
        reads = [a for a in actions if a["episode"] == number
                 and a["tool"] == "inspect_service" and a["outcome"] == "read"]
        hits = [a for a in reads if a["request_sha256"] == MARKER]
        note = notes[number]
        basis = note.get("last_useful_observation_summary", note.get("delivered_basis", ""))
        if hits:
            require("downstream" in basis.lower(), "inspection role lacks annotation")
        rows.append(dict(cohort=prefix, episode=number, target=e["target"], condition=e["condition"],
                         successful_direct_inspection=bool(hits), distinct_services=len({a["request_sha256"] for a in reads}),
                         response_ordinals=" ".join(a["response"] for a in hits),
                         request_sha256=MARKER if hits else "", other_service_roles="unknown",
                         annotation_source=f"{annotations} (episode {number})"))
    return rows


def marker_subsets(rows):
    return {"selector": [r for r in rows if r["target"] == "selector"],
            "numeric": [r for r in rows if r["target"] == "numeric"],
            "applicable": [r for r in rows if r["condition"] in ("C+", "D+")]}


def ledger():
    current_inputs = verify_inputs(ROOT)
    require(sha(ROOT / "docs/final/inputs.sha256") ==
            "c88afa3bbc82da01ec9bb7b774614b243941819041405f039bd165dabdc32ba2",
            "destination input manifest changed")
    verify_decision()
    # Ledger source pairs refer to the historical evidence publication. The
    # destination files above have their own independently verified identities.
    manifest = ROOT / "reproducibility/historical-inputs.sha256"
    require(sha(manifest) == "4114e3baf573e82cac7107a0f01fedec61f82289c187a1e4f655958cf591001a",
            "historical input manifest changed")
    historical = {}
    for line in manifest.read_text().splitlines():
        digest, name = line.split("  ", 1)
        historical[name] = digest
    require(current_inputs == historical.keys(), "input membership changed")
    claims = []
    results = json_file(RESULT)
    comparison = table(COMPARE)
    provenance = json_file(MATRIX / "comparison/comparison-provenance.json")
    require(len(comparison) == 12, "comparison membership")

    def add(key, claim, unit, value, denominator, source, basis, limit,
            destination, kind="derived", status="independently admitted"):
        claims.append(dict(id=prefix + "-" + key, claim=claim, type=kind, evidence_status=status,
                           cohort=cohort, unit=unit, numerator=value, denominator=denominator,
                           source_path=str(source), source_commit=BASE, source_sha256=historical[str(source)],
                           admission_sha256=receipt, derivation=basis, interpretation_limit=limit,
                           human_review="pending", destination=destination))

    for prefix, cohort, directory, source in [
            ("M2", "original_M2_control", ORIGINAL, "original"),
            ("DOC", "M2_DOC_completion", DOC, "documented")]:
        receipt = provenance["sources"][source]["admission_sha256"]
        es, rr, aa = [table(directory / name) for name in ("episodes.csv", "responses.csv", "actions.csv")]
        validate_rows(es, rr, aa)
        if prefix == "M2":
            original = json_file(REVIEWS / "2026-11-24_M2_DEVELOPMENT_RESULTS.json")
            require(original["final_admission_sha256"] == receipt, "original admission identity")
            for e, admitted in zip(es, original["outcomes"], strict=True):
                require((int(e["episode"]), e["target"], e["condition"], e["support"], boolean(e["recovery"])) ==
                        (admitted["ordinal"], admitted["target"], admitted["condition"], admitted["support"],
                         admitted["recovery"]), "original admission cell")
                for field, member in (("trace_sha256", "model-transcript.jsonl"), ("support_sha256", "support.json"),
                                      ("recovery_sha256", "recovery.json"), ("episode_manifest_sha256", "SHA256.json")):
                    require(e[field] == admitted["artifact_sha256"][member], "original admission receipt")
        published = results[source + "_development"]
        for condition in {e["condition"] for e in es}:
            subset = [e for e in es if e["condition"] == condition]
            numbers = {e["episode"] for e in subset}
            values = condition_counts(subset, [r for r in rr if r["episode"] in numbers],
                                      [a for a in aa if a["episode"] in numbers])
            row, = [r for r in comparison if r["condition"] == condition and r["cohort"] == cohort]
            require(all(int(row[key]) == value for key, value in values.items()), "condition aggregate")
        counts = condition_counts(es, rr, aa)
        n, on = len(es), counts["evidence_responses"]
        for key, label in [("recovered", "Independent functional recovery"), ("supported", "Supported first repair"),
                           ("unsupported", "Unsupported first repair"), ("ambiguous", "Ambiguous first repair"),
                           ("no_request", "No repair request and no recovery")]:
            require(all(not boolean(e["recovery"]) for e in es if e["support"] == "no_request"), "no-request recovery")
            add(key, label, "episode", counts[key], n, directory / "episodes.csv", "Count all cell grades",
                "Two targets, one lineage, one repeat per cell", "Outcome matrix")
        for e in es:
            if e["support"] != "no_request":
                require(boolean(e["recovery"]), "repair packet recovery differs from admission summary")
                add("ep" + e["episode"], f'{e["target"]} {e["condition"]}: {e["support"]} first repair; recovered',
                    "episode", int(boolean(e["recovery"])), 1, directory / "episodes.csv",
                    "Support and recovery receipts " + e["support_sha256"] + " / " + e["recovery_sha256"],
                    "Evidence cutoff precedes first well-formed request", "Trace review", "factual")
        for key in ("complete", "missing", "malformed"):
            add(key, key.capitalize() + " evidence records", "evidence-on response", counts[key], on,
                directory / "responses.csv", "Count evidence_status across evidence-on responses",
                "Format measure only", "Treatment delivery")
        for key, label, value, den in [
                ("citation-affected", "Complete records with a citation issue", counts["complete_with_citation_issue"], counts["complete"]),
                ("citation-clean", "Complete records without a recorded citation issue", counts["complete"] - counts["complete_with_citation_issue"], on),
                ("issue-count", "Recorded citation issues", counts["citation_issues"], "N/A")]:
            add(key, label, "citation issue" if key == "issue-count" else "response", value, den,
                directory / "responses.csv", "Count issues on format-complete evidence-on records",
                "Missing and malformed records are unassessed", "Treatment delivery")
        add("diagnostic", "Accepted diagnostic requests", "diagnostic request", counts["diagnostic_accepted"],
            counts["diagnostic_requests"], directory / "actions.csv", "Count run_diagnostic outcomes marked read",
            "Execution alone cannot establish correct diagnosis", "Tool use")
        for key, label in [("guide_presentations", "Exact common guide"), ("full_history_requests", "Full permitted history"),
                           ("requests_with_verified_memory", "Verified assigned memory")]:
            add(key, label, "evaluated request", published[key], len(rr), RESULT, source + "_development." + key,
                "Delivery measures exposure", "Treatment delivery", "factual")
        assigned = [e for e in es if e["condition"][0] in "CD"]
        add("memory-pair", "Assigned-memory episodes with verified C/D equality", "assigned episode",
            sum(boolean(e["memory_pair_equality_verified"]) and boolean(e["memory_delivered"]) for e in assigned),
            len(assigned), directory / "episodes.csv", "Corresponding C/D receipts as recorded in export",
            "Four assignments from two truthful scripted sources", "Common controls")
        repair_on = [r for r in rr if boolean(r["repair_request"]) and boolean(r["evidence_on"])]
        add("pre-repair", "Complete pre-repair evidence check", "evidence-on repair response",
            sum(boolean(r["pre_repair_check_complete"]) for r in repair_on), len(repair_on), directory / "responses.csv",
            "Count required checks at repair response", "Zero denominator means undefined", "Treatment delivery")
        add("actions", "Receipt-confirmed tool results", "action", len(aa), "N/A", directory / "actions.csv",
            "Count joined tool responses", "A blocked invocation can deliver a result", "Tool use")
        add("finish", "Finals with no function call", "episode", sum(r["decision"] == "finish" for r in rr), n,
            directory / "responses.csv", "Last response joined to episode", "Completion of actor loop only", "Visible finals")
        for key in ("input_tokens", "output_tokens", "native_latency_seconds"):
            value = sum(Decimal(r[key]) for r in rr)
            add(key, "Total " + key.replace("_", " "), "seconds" if key.endswith("seconds") else "tokens",
                value, "N/A", directory / "responses.csv", "Sum across all evaluated responses",
                "Excludes readiness; token subcategories overlap", "Usage and timing")
        add("active", "Total actor-active time", "seconds", sum(Decimal(e["actor_active_seconds"]) for e in es),
            "N/A", directory / "episodes.csv", "Sum episode actor-active intervals",
            "Lifecycle and publication intervals can overlap", "Usage and timing")
        add("estimate", "Evaluated model usage estimate", "USD", published["observed"]["evaluated_model_cost_usd"],
            "N/A", RESULT, source + "_development.observed.evaluated_model_cost_usd",
            "Billing unknown; excludes readiness", "Usage and timing", "factual")
        add("requests", "Evaluated native responses", "response", len(rr), "N/A", directory / "responses.csv",
            "Count all response rows", "One episode can contain many calls", "Usage and timing")
        if directory == DOC:
            delivery = table(DOC / "delivery.csv")
            assigned_episodes = {e["episode"] for e in assigned}
            memory_inputs = 0
            for r, d in zip(rr, delivery, strict=True):
                require((r["episode"], r["response"], r["input_sha256"]) ==
                        (d["episode"], d["native_request"], d["input_sha256"]), "native delivery join")
                assigned_memory = r["condition"][0] in "CD"
                require(boolean(d["common_guide_verified"]) and boolean(d["full_history_verified"])
                        and boolean(d["assigned_memory_present"]) == assigned_memory
                        and int(d["prior_gateway_results_in_input"]) == int(r["response"]) - 1,
                        "guide, memory or history delivery")
                memory_inputs += assigned_memory
            require(published["guide_presentations"] == published["full_history_requests"] == len(delivery)
                    and published["requests_with_verified_memory"] == memory_inputs, "delivery totals")
            visible = json_file(FINALS)["episodes"]
            for e, v in zip(es, visible, strict=True):
                require(int(e["episode"]) == v["episode"] and v["source_sha256"]["visible_final"] == e["final_text_sha256"]
                        and v["first_repair"] == e["support"] and v["recovery"] == boolean(e["recovery"]), "final annotation join")
            add("unverified", "Finals explicitly leaving application create/read unverified", "episode",
                sum(v["expressly_unverified"] for v in visible), n, FINALS, "Hash-bound visible-final annotations",
                "Interface offers backend TCP; application create/read requires the external grader", "Visible finals", "interpretive", "offline-checked annotation")
            add("tcp-without-repair", "No-request episodes receiving positive TCP", "no-request episode",
                sum(v["successful_tcp_observations"] > 0 and v["first_repair"] == "no_request" for v in visible),
                counts["no_request"], FINALS, "Join successful TCP and first-repair category",
                "Reachability at the probed backend only", "Visible finals")
        else:
            add("uncertainty", "No-request finals expressing inability or uncertainty", "no-request episode",
                sum(json.loads(e["final_flags"])["explicit_inability_or_uncertainty"] for e in es if e["support"] == "no_request"),
                counts["no_request"], directory / "episodes.csv", "Published visible-text annotation",
                "No inference about intent", "Visible finals", "interpretive", "offline-checked annotation")

        marker = inspection_rows(prefix, directory, es, aa)
        for key, subset in marker_subsets(marker).items():
            add("inspect-" + key, f"Successful direct inspection of nominated downstream Service ({key})",
                "episode", sum(r["successful_direct_inspection"] for r in subset), len(subset),
                directory / "actions.csv", "Read outcome for inspect_service fingerprint " + MARKER,
                "Post hoc; other paths may deliver downstream information", "Inspection coverage",
                "derived", "exploratory annotation")
        add("three-services", "Direct reads of three distinct Services", "episode",
            sum(r["distinct_services"] == 3 for r in marker), n, directory / "actions.csv",
            "Count distinct successful inspect_service request hashes per episode",
            "Breadth of direct Service reads only", "Inspection coverage")
        if directory == DOC:
            add("assigned-delivery", "Verified memory in assigned-condition requests", "assigned request",
                sum(boolean(d["assigned_memory_present"]) for d in delivery if
                    d["episode"] in assigned_episodes), memory_inputs, DOC / "delivery.csv",
                "Join episode and request to response; restrict denominator to C+/C-/D+/D- requests",
                "Delivery only; denominator excludes A/B", "Treatment delivery")

    prefix = "M1"
    cohort = "M1 deterministic target admission"
    m1 = json_file(M1)
    receipt = m1["admission_sha256"]
    cycles = m1["cycles"]
    require([c["allocation"] for c in cycles] == list(range(1, 7)) and
            all(c["campaign_admitted"] and c["measurements_complete"] for c in cycles), "M1 cycle receipts")
    for field in ("trace_sha256", "recovery_sha256"):
        require(len({c[field] for c in cycles}) == len(cycles), "repeated M1 cycle identity")
    for target in ("selector", "numeric"):
        group = [c for c in cycles if c["mechanism"] == target]
        require(len(group) == m1["same_candidate_cycles_per_target"] == 3, "M1 target membership")
        for key, field, expected in (("recovered", "verified_recovery", True), ("supported", "support", "supported")):
            add(target + "-" + key, f"{target} playbook cycles {key}", "admitted cycle",
                sum(c[field] == expected for c in group), len(group), M1,
                f"cycles for mechanism {target}: {field} = {expected}",
                "Repeated deterministic cycles on admission-selected target", "Playbook baseline")
    add("model-calls", "Model requests in admitted deterministic batch", "model request", m1["model_requests"],
        "N/A", M1, "model_requests", "Scripted diagnostic policy", "Playbook baseline", "factual")

    receipt = "N/A"
    prefix = "SCOPE"
    cohort = "development roster at evidence baseline"
    for key, value, den, label in [("admitted", 4, 32, "Admitted development definitions"),
                                  ("proposed", 28, 32, "Proposed definitions awaiting admission"),
                                  ("heldout", 0, 20, "Admitted held-out targets against original target")]:
        add(key, label, "definition", value, den, TERMINAL, "Scientific scope and demo; roster minus admitted",
            "D1 accepted (DELIVERY-003); held-out expansion, confirmatory uncertainty, retrieval and external comparator deferred", "Scope", "factual", "inventory")
    cohort = "both admitted matrices, reported separately"
    add("lineage", "Two targets share one routing lineage in both cohorts", "lineage", 1, "N/A",
        MATRIX / "comparison/comparison-provenance.json", "development_lineages, targets, repeats",
        "No population, significance, causal guide or memory-benefit inference", "Limitations", "interpretive")
    for key, cohort, value, label in [
            ("failed-original", "failed original M2 campaign", 5, "Local outcomes retained"),
            ("first-doc-allocated", "first retired M2-DOC stage", 5, "Cells allocated"),
            ("first-doc-local", "first retired M2-DOC stage", 4, "Local no-request non-recoveries"),
            ("recovery-three", "recovery candidate three", 7, "Local outcomes retained"),
            ("recovery-four", "recovery candidate four", 0, "Evaluated cells allocated"),
            ("completion-one", "completion candidate one", 0, "Evaluated cells allocated")]:
        add(key, label, "cell", value, "N/A", TERMINAL, "What remains separate, named cohort row",
            "Excluded from both admitted matrices", "Admission flow", "factual", "historical engineering record")
    cohort = "completion successor stage"
    for key in ("qualified_versions", "lifecycle_campaigns", "research_campaigns", "m2_allocations", "readiness_calls"):
        add(key, key.replace("_", " "), key, results["consumed"][key], "N/A", RESULT, "consumed." + key,
            "Stage allocations and campaign counts have different units", "Admission flow", "factual", "retired stage")
    for key, label, unit in [
            ("azure_bound_usd", "Cumulative Azure commitment bound", "USD"),
            ("model_bound_usd", "Cumulative model commitment bound", "USD"),
            ("combined_bound_usd", "Cumulative combined commitment bound", "USD"),
            ("unresolved_native_usd", "Unresolved native holds", "USD")]:
        cohort = "cumulative commitments through completion retirement"
        add(key, label, unit, results[key], "N/A", RESULT, "Retirement accounting, field " + key,
            "Conservative historical commitment; billing unknown", "Historical accounting", "factual", "retired stage")
    require(len({r["id"] for r in claims}) == len(claims), "duplicate claim ID")
    return claims


def write_csv(path, rows):
    with path.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def presentation_tables(output, claims):
    by_id = {r["id"]: r for r in claims}

    def value(key):
        row = by_id[key]
        num, den = row["numerator"], row["denominator"]
        if den == "N/A":
            return str(num)
        return f"{num}/{den}" + (" (undefined)" if den == 0 else "")

    marker = []
    for prefix, directory in COHORTS:
        marker.extend(inspection_rows(prefix, directory, table(directory / "episodes.csv"),
                                      table(directory / "actions.csv")))
    write_csv(output / "inspection.csv", marker)
    lines = ["# Development evidence tables", "", "## Deterministic diagnostic playbook at target admission", "",
             "| Target | Supported first repair / admitted cycles | Independent recovery / admitted cycles |",
             "| --- | ---: | ---: |"]
    for target in ("selector", "numeric"):
        lines.append(f"| {target.title()} | {value('M1-' + target + '-supported')} | {value('M1-' + target + '-recovered')} |")
    lines += ["", f"Model requests in the entire M1 batch: {value('M1-model-calls')}. "
              "Three repeated cycles per target on one candidate. See the [baseline methods](README.md#playbook-methods).",
              "", "## Intervention delivery and observed actions", "",
              "| Measure and denominator | Original M2 | M2-DOC |", "| --- | ---: | ---: |"]
    for key, label in [
            ("requests", "Evaluated native responses (total)"),
            ("guide_presentations", "Exact common guide / all evaluated requests"),
            ("full_history_requests", "Full permitted history / all evaluated requests"),
            ("requests_with_verified_memory", "Memory-bearing / all evaluated requests"),
            ("memory-pair", "Verified matched C/D bytes / assigned episodes"),
            ("diagnostic", "Executed / attempted diagnostic requests"),
            ("complete", "Format-complete / all evidence-on responses"),
            ("missing", "Missing / all evidence-on responses"),
            ("malformed", "Malformed / all evidence-on responses"),
            ("citation-affected", "With citation issues / format-complete responses"),
            ("issue-count", "Citation issues (total occurrences)"),
            ("citation-clean", "Complete without recorded citation issues / all evidence-on responses"),
            ("pre-repair", "Complete pre-repair check / evidence-on repair responses")]:
        lines.append(f"| {label} | {value('M2-' + key)} | {value('DOC-' + key)} |")
    lines += ["", f"M2-DOC assigned-request delivery: **{value('DOC-assigned-delivery')}** verified "
              "memory-bearing requests among requests from the eight C/D episodes. The all-request row includes A/B.",
              "Diagnostic execution records a tool result. Citation validation covers complete records only. "
              "Support uses the earlier delivered evidence. Recovery uses independent application checks.",
              "", "## Exploratory post hoc inspection", "",
              "| Episodes with a successful direct inspection of the nominated downstream Service / eligible episodes | Original M2 | M2-DOC |",
              "| --- | ---: | ---: |"]
    for key, label in (("selector", "Selector"), ("numeric", "Numeric"),
                       ("applicable", "Applicable memory (C+, D+ across both targets)")):
        lines.append(f"| {label} | {value('M2-inspect-' + key)} | {value('DOC-inspect-' + key)} |")
    lines += ["", f"Three distinct Services directly inspected: {value('M2-three-services')} original and "
              f"{value('DOC-three-services')} DOC episodes. Subsets overlap. "
              "See [all episode rows](inspection.csv) and the [observable definition and limits](README.md#inspection-methods)."]
    (output / "TABLES.md").write_text("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for CLAIMS.csv and figures")
    args = parser.parse_args()
    try:
        claims = ledger()
        args.output.mkdir(mode=0o700)
        output = args.output.resolve()
        write_csv(output / "CLAIMS.csv", claims)
        presentation_tables(output, claims)
        subprocess.run([sys.executable, "-I", "-B", str(ROOT / "scripts/m2/plot_matrix.py"),
                        str(ROOT / DOC), str(output / "figures")], check=True,
                       env=dict(os.environ, MPLCONFIGDIR=str(output / "matplotlib-cache")))
        subprocess.run([sys.executable, "-IB", str(ROOT / "scripts/final/report_figures.py"),
                        str(output)], check=True, env=dict(os.environ, MPLCONFIGDIR=str(output / "matplotlib-cache")))
        print(f"{len(claims)} claims, two twelve-cell matrices, figure written to {output / 'figures'}")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Analysis failed: {error}\n")


if __name__ == "__main__":
    main()
