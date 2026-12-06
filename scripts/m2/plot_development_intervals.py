"""Plot measured intervals from the admitted original M2 rehearsal."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D


def plot(directory, output):
    provenance = json.loads((directory / "provenance.json").read_bytes())
    summary = directory / "phase-summary.csv"
    if hashlib.sha256(summary.read_bytes()).hexdigest() != provenance["outputs"][summary.name]:
        raise ValueError("phase table differs from report provenance")
    with summary.open() as file:
        episode = {r["interval"]: r for r in csv.DictReader(file) if r["group"] == "original_m2_admitted"}
    phases = [("install", "Install"), ("seed", "Seed"), ("healthy_preflight", "Healthy preflight"),
              ("fault_activation", "Fault activation"), ("agent_diagnostic", "Agent diagnostic"),
              ("actor_active", "Actor active"), ("final_grade", "Final grade"), ("reset", "Reset")]
    episode_data = [(label, *[float(episode[key][stat]) for stat in ("min", "median", "max")])
                    for key, label in phases]
    stages = [("management_entry_startup_publication", "Entry to publication"),
              ("final_witness", "Healthy witness"), ("witness_clean_to_power_proof", "Witness to power proof"),
              ("power_proof_to_first_audit_slot", "Proof to audit slot"), ("audit_slot_to_result", "Audit slot to result")]
    campaign_data = []
    for key, label in stages:
        values = [c[key] for c in provenance["original_campaign_intervals_seconds"]]
        campaign_data.append((label, min(values), median(values), max(values)))

    plt.rcParams.update({"svg.hashsalt": "reliops-original-intervals-20261125", "font.size": 10,
                         "axes.spines.top": False, "axes.spines.left": False, "axes.spines.right": False})
    fig, axes = plt.subplots(1, 2, figsize=(10.8, 4.9))
    fig.suptitle("Elapsed time in the original M2 development rehearsal", x=.06, y=.96,
                 ha="left", fontsize=16, weight="bold")
    for ax, data, title in zip(axes, [episode_data, campaign_data],
                               ["Within episodes (12 observations)", "Across campaigns (3 observations)"], strict=True):
        ax.set_title(title, loc="left", pad=12, fontsize=11)
        for i, (_, lo, mid, hi) in enumerate(data):
            ax.hlines(i, lo, hi, color="#57849a", linewidth=3, zorder=3)
            ax.scatter(mid, i, s=27, color="#153f55", zorder=4)
        ax.set_yticks(range(len(data)), [d[0] for d in data], fontsize=9)
        ax.set_ylim(len(data) - .45, -.6)
        ax.set_xlim(left=0)
        ax.tick_params(axis="y", length=0, pad=5)
        ax.grid(axis="x", linewidth=.6, color="#d2d9dc", zorder=0)
        ax.set_xlabel("Elapsed seconds")
    fig.legend([Line2D([], [], color="#57849a", linewidth=3),
                Line2D([], [], marker="o", linestyle="", color="#153f55")],
               ["Observed range", "Median"], loc="lower left", bbox_to_anchor=(.05, .045),
               ncol=2, frameon=False, fontsize=9)
    fig.text(.06, .025, "Actor time falls within the diagnostic interval. Episode and campaign clocks overlap.", fontsize=9)
    fig.subplots_adjust(top=.79, bottom=.23, left=.18, right=.97, wspace=.94)
    if output.exists():
        raise ValueError("new figure output required")
    fig.savefig(output, format="svg", metadata={"Date": None})
    plt.close(fig)
    output.write_text("\n".join(line.rstrip() for line in output.read_text().splitlines()) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    plot(args.directory, args.output)
