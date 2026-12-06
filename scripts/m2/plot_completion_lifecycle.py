"""Plot the nine overlapping measured intervals in the first normal lifecycle."""
import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker

LABELS = [
    "Launcher dispatch to return", "Gate A collection", "Campaign start to publication",
    "Settled compute exposure", "Stop intent to power proof", "Power proof to settlement record",
    "Power proof to first audit slot", "Audit collection to evaluation", "Audit slot to final result",
]


def plot(csv_path, svg_path, preview):
    if svg_path.exists() or (preview and preview.exists()):
        raise FileExistsError("choose a new figure destination")
    with csv_path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != len(LABELS):
        raise ValueError("unexpected lifecycle intervals")
    plt.rcParams.update({"svg.hashsalt": "m2-doc-completion-normal-v1", "svg.fonttype": "none",
                         "font.family": "DejaVu Sans", "font.size": 10, "axes.unicode_minus": False})
    fig, ax = plt.subplots(figsize=(10.4, 5.6))
    fig.subplots_adjust(left=0.32, right=0.955, top=0.83, bottom=0.15)
    color = ["#40566e", "#637f91", "#637f91", "#138073", "#637f91", "#637f91",
             "#637f91", "#637f91", "#637f91"]
    for i, (r, c) in enumerate(zip(rows, color)):
        start = float(r["start_seconds_from_launcher"]) / 60
        finish = float(r["finish_seconds_from_launcher"]) / 60
        ax.barh(i, finish-start, left=start, height=0.58, color=c, zorder=2)
        ax.text(finish+0.12, i, f"{float(r['elapsed_seconds']):,.1f} s", va="center",
                ha="left", color="#334155", fontsize=9)
    ax.set_title("First normal lifecycle", loc="left", x=-0.497, pad=31, fontsize=18, fontweight="bold")
    fig.text(0.005, 0.866, "November 25–26, 2026 UTC   •   All intervals use the same elapsed-time axis.",
             horizontalalignment="left", color="#465365", fontsize=10)
    ax.set_yticks(range(len(rows)), labels=LABELS)
    ax.tick_params(axis="y", length=0, pad=9)
    ax.set_xlim(0, 21.7)
    ax.set_ylim(len(rows)-0.45,-0.6)
    ax.xaxis.set_major_locator(ticker.MultipleLocator(3))
    ax.set_xlabel("Minutes since launcher dispatch", labelpad=11)
    ax.tick_params(axis="x", length=0)
    ax.grid(axis="x", color="#e4e8ec", linewidth=0.85)
    for spine in ax.spines.values():
        spine.set_visible(False)
    fig.savefig(svg_path, format="svg", metadata={"Date": None})
    svg_path.write_text("\n".join(line.rstrip() for line in svg_path.read_text().splitlines()) + "\n")
    if preview:
        fig.savefig(preview, dpi=128, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("intervals", type=Path)
    parser.add_argument("svg", type=Path)
    parser.add_argument("--preview", type=Path)
    args = parser.parse_args()
    plot(args.intervals, args.svg, args.preview)
