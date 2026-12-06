"""Compact full-width report figures, using the published matrix cell order."""
import csv
from pathlib import Path
import sys
from xml.sax.saxutils import escape

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle

ROOT = Path(__file__).resolve().parents[2]
INK = "#173043"
BLUE = "#d9eaf4"
GRAY = "#edf1f3"
matplotlib.rcParams.update({"font.family": "DejaVu Sans", "svg.fonttype": "none",
                            "pdf.fonttype": 42, "svg.hashsalt": "reliops-fd3"})


def canvas(height):
    fig = plt.figure(figsize=(5.5, height))
    ax = fig.add_axes([0, 0, 1, 1], xlim=(0, 5.5), ylim=(0, height))
    ax.axis("off")
    return fig, ax


def label(ax, x, y, text, *, size=8.4, bold=False, align="left"):
    ax.text(x, y, text, fontsize=size, color=INK, ha=align, va="center",
            fontweight="bold" if bold else "normal")


def save(fig, dest, title, description):
    svg = dest.with_suffix(".svg")
    fig.savefig(svg, metadata={"Title": title, "Description": description, "Date": None})
    # Expose the accessible name and description on the SVG itself as well as in RDF.
    markup = svg.read_text().replace("<svg ", '<svg role="img" aria-labelledby="title description" ', 1)
    start = markup.index(">", markup.index("<svg ")) + 1
    accessible = f'\n <title id="title">{escape(title)}</title>\n <desc id="description">{escape(description)}</desc>'
    markup = markup[:start] + accessible + markup[start:]
    svg.write_text("\n".join(line.rstrip() for line in markup.splitlines()) + "\n")
    fig.savefig(dest.with_suffix(".pdf"), metadata={"Title": title, "Subject": description, "CreationDate": None})
    plt.close(fig)


def outcome_panel(directory, title, dest):
    with (ROOT / "docs/reviews" / directory / "episodes.csv").open(newline="") as stream:
        cells = {(e["target"], e["condition"]): e for e in csv.DictReader(stream)}
    fig, ax = canvas(1.73)
    label(ax, .04, 1.59, title, size=12, bold=True)
    label(ax, .04, 1.35, "Each cell: independent recovery (top) and first-request support (bottom).")
    for col, condition in enumerate(("A", "B", "C+", "C-", "D+", "D-")):
        x = .65 + .805 * col
        label(ax, x + .39, 1.12, condition, bold=True, align="center")
        for row, target in enumerate(("selector", "numeric")):
            y = .72 - .42 * row
            episode = cells[target, condition]
            recovered = episode["recovery"].lower() == "true"
            ax.add_patch(Rectangle((x, y - .12), .79, .39, facecolor=BLUE if recovered else GRAY, lw=0))
            label(ax, x + .395, y + .16, "Recovered" if recovered else "No recovery",
                  align="center", size=7.7, bold=recovered)
            label(ax, x + .395, y - .015, episode["support"].replace("_", " "), size=7.7, align="center")
            if col == 0:
                label(ax, .04, y + .07, target.title(), size=8.2)
    label(ax, .04, .065, "One episode per cell · two development targets in one routing lineage", size=8)
    details = [f"{target} {condition}: recovery {e['recovery'].lower()}, first repair {e['support'].replace('_', ' ')}."
               for (target, condition), e in cells.items()]
    save(fig, dest, title, "One episode per cell. " + " ".join(details))


def system(dest):
    fig, ax = canvas(3.94)
    title = "Evaluated system and grading boundaries"
    label(ax, .04, 3.77, title, size=12, bold=True)
    # The relay mediates the actor protocol, native worker and gateway.
    def node(x, y, w, h, heading, body, color):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=.045",
                                    linewidth=.7, edgecolor="#8298a5", facecolor=color))
        label(ax, x+.08, y+h-.17, heading, bold=True, size=9.1)
        label(ax, x+.08, y+.19, body, size=7.8)

    def arrow(x, y, x2, y2, both=False):
        ax.annotate("", xy=(x2,y2), xytext=(x,y),
                    arrowprops=dict(arrowstyle="<->" if both else "->", color=INK,
                                    lw=.9, shrinkA=0, shrinkB=0, mutation_scale=8))

    node(.07, 2.83, 1.67, .61, "Isolated actor", "Parses model output;\nreceipts for observations", BLUE)
    node(2.00, 2.83, 1.67, .61, "Trusted relay", "Builds model history;\nchecks selected action", GRAY)
    node(3.94, 2.83, 1.49, .61, "Provider worker", "Native model request\nand response", GRAY)
    arrow(1.78, 3.14, 1.96, 3.14, both=True)
    arrow(3.71, 3.14, 3.90, 3.14, both=True)
    node(2.00, 1.94, 1.67, .61, "Restricted gateway", "Bound reads, probes\nand Service changes", GRAY)
    node(3.94, 1.94, 1.49, .61, "Application", "Kubernetes workloads\nand posting service", GRAY)
    arrow(2.86, 2.79, 2.86, 2.59, both=True)
    arrow(3.71, 2.25, 3.90, 2.25, both=True)
    label(ax, .07, 2.33, "Actor-visible results", bold=True, size=8.6)
    label(ax, .07, 2.05, "Task, catalog, tool results\nand assigned memory", size=7.9)
    ax.plot([.05,5.45],[1.70,1.70],color="#68818e",lw=.9,ls="--")
    label(ax, .07, 1.54, "Trusted controller and private evaluation", bold=True, size=9.7)
    node(.07, .63, 1.59, .72, "Controller", "Inject, grade, reset;\ncheck access denial", "#f7efe2")
    node(1.92, .63, 1.69, .72, "Support grader", "Delivered prefix before\nfirst repair request", "#f7efe2")
    node(3.80, .63, 1.63, .72, "Recovery grader", "Create/read, preservation\nand write effects", "#f7efe2")
    label(ax, .07, .36, "Support uses receipt-confirmed tool evidence. Recovery uses private application and store checks.", size=7.65)
    label(ax, .07, .14, "Actors receive neither grade during investigation. TCP tests reachability at the probed backend.", size=7.65)
    save(fig, dest, title, "Actor exchanges frames with a trusted relay. The relay uses a provider worker and "
         "the restricted gateway to the application. Graders operate outside the actor boundary.")


def main():
    dest = Path(sys.argv[1]) / "panels"
    dest.mkdir()
    outcome_panel("m2-analysis-20261124", "Original M2 · development outcomes", dest / "original")
    outcome_panel("completion-matrix/data", "M2-DOC · development outcomes", dest / "documented")
    system(dest / "system")


if __name__ == "__main__":
    main()
