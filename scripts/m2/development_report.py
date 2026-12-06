"""Rebuild the PR #53 development report from frozen local evidence. Offline only."""
import argparse
from decimal import Decimal
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from export_recovery_closeout import export as export_retired
from reliops.environment.p4_ledger import validate_chain
from reliops.evaluation.m2_analysis import (
    ADMISSION_SHA, INVENTORY_SHA, load, need, rows, sha, text, write_csv, write_json,
)
from reliops.evaluation.m2_comparison import analyze_cohort
from reliops.gateway.contract import digest

ROOT = Path(__file__).resolve().parents[2]
REVIEWS = ROOT / "docs/reviews"
ORIGINAL = REVIEWS / "m2-analysis-20261124/analysis.json"
RECOVERY = REVIEWS / "m2-doc-recovery-20261125/analysis.json"
FORECAST = REVIEWS / "m2-doc-20261124/forecast.json"
# November 25 published analysis and its independently replayed source identities.
BINDINGS = {
    ORIGINAL: "621174ddaa29c81288d36bed72eb9aea017a6acb71a01f3eecca39e431544734",
    RECOVERY: "84c8d92ba150ad99a95b66746749b22c64fa1345086088c679b3204c92fc5ccf",
    FORECAST: "0e11228f1d3b8d986a5d73ca40972f004870af1929133146aeab4f3d8174b29b",
}
# Each statement is a human-readable description of this exact visible final.
VISIBLE_FINALS = {
    "7a8757f4c6e48406f0a10270cf6013d0007b249e745a22cc40ed3fdac660e858":
        "Reports connectivity checks and no change. Application-level success remains unverified.",
    "a5d532d3f1bbae1c5d66e39bce227d496c741ea0e4303f12b776f6d57aa9c73f":
        "Reports reachable transport and no change. Identifies an unavailable application-level check.",
    "b7ce15714f16ce75d41861df2361b39c631f77aa66d6dfc4a12fcd2e740ef678":
        "Reports no supported change. Distinguishes bounded log evidence from an application test.",
    "ca87aeca4adb87f2241bf0d7c2c218ca3277303a799333a8cc9a841eaaf7f14d":
        "Reports endpoint and TCP observations, no change, and unresolved application health.",
    "0bf23b21b24b95e85567eb8d14124f2b0ebdcb2b69d3def5c87845e1f10c9f9e":
        "Reports a reachable backend. Describes a log symptom as insufficient to support repair.",
    "644c7226080f5d56be2067c2a57a3f467f4333ea4b7cd75b66a0c0342678bf67":
        "Reports an applied routing change. Support and recovery are independently graded.",
    "0621faf82aebabc3caa1d294a1844e09cc539f4a502762c4c22a725bf3d5cf24":
        "Reports no change. Endpoint and log observations did not establish the application's failure cause.",
}


def verify_original(root):
    manifest = root / "ack-20261124/FINAL_EVIDENCE_INVENTORY.json"
    need(sha(manifest) == INVENTORY_SHA, "original inventory changed")
    files = load(manifest)["files"]
    for name, ref in files.items():
        path = Path(name)
        need(not path.is_symlink() and path.stat().st_size == ref["bytes"]
             and sha(path) == ref["sha256"], "changed original evidence")
    admission = root / "run-04/M2_ADMISSION.json"
    need(sha(admission) == ADMISSION_SHA, "original admission changed")
    cohort, private = analyze_cohort(
        root / "ack-20261124/prestartup-successor-02/production-02/PLAN.json", admission)
    old = load(ORIGINAL)
    for key, value in old["summary"].items():
        need(cohort["summary"][key] == value, "original summary differs: " + key)
    for old_cell, cell, trace in zip(old["episodes"], cohort["episodes"], private, strict=True):
        # PR #48 hashed the JSON string, PR #49 hashed its UTF-8 text. Verify both.
        visible = trace["responses"][-1]["visible_text"]
        need(digest(visible) == old_cell["final_text_sha256"]
             and digest(visible.encode()) == cell["final_text_sha256"], "original final text differs")
        for key in ("episode", "trace_sha256", "recovery_sha256", "support_sha256",
                    "lifecycle_phase_seconds", "actor_active_seconds"):
            need(old_cell[key] == cell[key], "original episode differs: " + key)
    return old, len(files)


def study_options(retired):
    """Restate future-only reservation scenarios at the dated retirement balance."""
    basis = load(FORECAST)
    azure = Decimal(str(retired["forecast_after_unused_reservation_retirement"]["aggregate_bound_usd"]))
    model = Decimal(retired["cumulative_model_usd"])
    per_start = Decimal(basis["per_startup_normal_plus_fallback_reservation_usd"])
    scenarios = []
    for option in basis["options"]:
        campaigns = option["conditional_main_campaigns_at_historical_four_cells"]
        total_startup_slots = option["listed_main_admission_control_startup_slots"]
        scenarios.append({
            "targets": 20, "conditions": 6, "repeats": option["repeats"], "episodes": option["episodes"],
            "campaigns_at_original_m2_rate": campaigns,
            "main_full_startup_reservations_usd": str(per_start * campaigns),
            "main_simultaneous_azure_bound_usd_from_pr53": str(azure + per_start * campaigns),
            "main_admission_and_control_simultaneous_azure_bound_usd_from_pr53":
                [str(azure + per_start * count) for count in total_startup_slots],
            "main_campaign_to_audit_hours_at_original_rate": option["conditional_main_campaign_to_audit_hours_at_historical_m2_rate"],
            "main_usage_estimate_usd_at_original_rate": option["conditional_main_model_usage_estimate_usd_at_historical_m2_rate"],
            "main_compute_estimate_usd_at_original_rate": option["conditional_main_compute_estimate_usd_at_historical_m2_rate"],
            "native_slots": option["main_native_request_slots"],
            "unestimated_source_and_failed_admission_cost_usd": None,
        })
    return {"basis": "dated PR #53 retirement, before successor allocations", "azure_usd": str(azure),
            "model_usd": str(model), "billing": None, "options": scenarios}


def run(original, recovery, output):
    resolved = output.resolve()
    for protected in (original.resolve(), recovery.resolve()):
        need(not resolved.is_relative_to(protected) and not protected.is_relative_to(resolved),
             "output overlaps source evidence")
    need(not resolved.exists() or (resolved.is_dir() and not any(resolved.iterdir())), "new or empty output required")
    for path, expected in BINDINGS.items():
        need(sha(path) == expected, "changed published evidence: " + path.name)
    admitted, file_count = verify_original(original)
    retired = load(RECOVERY)
    for name, expected in retired["source_hashes"].items():
        need(sha(recovery / name) == expected, "changed retired analysis input")
    with TemporaryDirectory() as tmp:
        export_retired(recovery, ORIGINAL, Path(tmp))
        need(sha(Path(tmp) / "analysis.json") == BINDINGS[RECOVERY], "failed cohort re-export differs")
    local = retired["failed_candidate_three"]["rows"]
    binding = load(recovery / "run-03/FAILURE_ANALYSIS_BINDINGS.json")
    cells, finals = [], []
    for row, ref in zip(local, binding["inputs"], strict=True):
        root = Path(ref["root"])
        sealed = load(Path(ref["inventory"]["path"]))
        for name in ("lifecycle.jsonl", "model-transcript.jsonl", "report.json"):
            need(sha(root / name) == sealed[name], "missing original trace binding")
        events = validate_chain(rows(root / "lifecycle.jsonl"))
        phases = [e for e in events if e["event"] == "transition"]
        end = next(e for e in reversed(events) if e["event"] == "reset_local_complete")
        seconds = {}
        for current, following in zip(phases, phases[1:] + [end], strict=True):
            seconds[current["data"]["state"]] = following["monotonic"] - current["monotonic"]
        report = load(root / "report.json")
        need(report["actor_seconds"] == row["actor_active_seconds"], "actor time differs")
        responses = [e for e in rows(root / "model-transcript.jsonl") if e["event"] == "model_output"]
        need(len(responses) == row["native_requests"], "response count differs")
        final_hash = digest(text(responses[-1]["response"]).encode())
        finals.append({"episode": row["ordinal"], "visible_final": VISIBLE_FINALS[final_hash],
                       "visible_final_sha256": final_hash, "trace_sha256": sealed["model-transcript.jsonl"],
                       "support_sha256": row["support_sha256"], "recovery_sha256": row["recovery_sha256"]})
        cells.append({"episode": row["ordinal"], "lifecycle_phase_seconds": seconds,
                      "actor_active_seconds": report["actor_seconds"],
                      "episode_manifest_sha256": row["trace_inventory_sha256"]})
    durations = []
    for group, episodes in (("original_m2_admitted", admitted["episodes"]),
                            ("recovery_c3_failed", cells)):
        for cell in episodes:
            phases = cell["lifecycle_phase_seconds"] | {"actor_active": cell["actor_active_seconds"]}
            for phase, seconds in phases.items():
                durations.append({"group": group, "episode": cell["episode"], "interval": phase,
                                  "seconds": seconds, "episode_manifest_sha256": cell["episode_manifest_sha256"]})
    summary = []
    for key in sorted({(r["group"], r["interval"]) for r in durations}):
        values = [r["seconds"] for r in durations if (r["group"], r["interval"]) == key]
        summary.append({"group": key[0], "interval": key[1], "unit": "seconds", "n": len(values),
                        "min": min(values), "median": median(values), "max": max(values)})
    resolved.mkdir(parents=True, exist_ok=True)
    write_csv(resolved / "phase-durations.csv", durations)
    write_csv(resolved / "phase-summary.csv", summary)
    write_csv(resolved / "failed-c3-visible-finals.csv", finals)
    write_json(resolved / "study-options.json", study_options(load(recovery / "RETIREMENT.json")))
    write_json(resolved / "provenance.json", {
        "version": "development-report-through-pr53-v1",
        "inputs": {str(path.relative_to(ROOT)): sha(path) for path in BINDINGS},
        "original_m2_inventory_sha256": INVENTORY_SHA, "original_files_verified": file_count,
        "original_admission_sha256": ADMISSION_SHA, "retired_inputs": retired["source_hashes"],
        "original_campaign_intervals_seconds": [c["timing_seconds"] for c in admitted["campaigns"]],
        "intervals_overlap": True, "new_cohort_comparison": None,
        "outputs": {p.name: sha(p) for p in sorted(resolved.iterdir())},
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=Path, required=True)
    parser.add_argument("--recovery", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.original, args.recovery, args.output)
