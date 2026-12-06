"""Record only reader measurements and the five selected figures from a hosted run."""
import csv
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import zlib

from matplotlib import ft2font


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def comparisons(manifest, analysis):
    rows = {}
    for line in manifest.read_text().splitlines():
        expected, name = line.split("  ", 1)
        actual = checksum(analysis / name)
        rows[name] = {"expected": expected, "actual": actual, "match": expected == actual}
    return rows


def main():
    results, destination = map(Path, sys.argv[1:])
    root = Path(__file__).resolve().parents[1]
    analysis = results / "analysis"
    report = {
        "checkout": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "pr_head": os.environ["PR_HEAD"],
        "run_url": f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}",
        "attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
        "architecture": platform.machine(), "os": platform.freedesktop_os_release()["PRETTY_NAME"],
        "kernel": platform.release(), "python": platform.python_version(),
        "packages": {p: version(p) for p in ("matplotlib", "numpy", "pillow", "fonttools")},
        "freetype": ft2font.__freetype_version__, "zlib": zlib.ZLIB_RUNTIME_VERSION,
    }
    expected_cases = {"probe-before-repair": ["supported", True],
                      "probe-after-repair": ["unsupported", True],
                      "finish-without-repair": ["no_request", False]}
    cases = {}
    for name in expected_cases:
        case = json.loads((results / "example" / name / "result.json").read_text())
        cases[name] = [case["first_request_support"]["classification"],
                       case["recovery_fixture_grade"]["verified_recovery"]]
    report["examples"] = cases
    counts = {}
    for name in ("CLAIMS.csv", "inspection.csv"):
        with (analysis / name).open(newline="") as stream:
            counts[name] = sum(1 for _ in csv.DictReader(stream))
    report["row_counts"] = counts
    report["reader"] = comparisons(root / "docs/final/READER_OUTPUTS.sha256", analysis)
    report["historical"] = comparisons(root / "docs/final/FD3_OUTPUTS.sha256", analysis)
    report["matrix_binary_matches"] = {
        name: (analysis / "figures" / name).read_bytes() ==
              (root / "docs/reviews/completion-matrix/figures" / name).read_bytes()
        for name in ("matrix.png", "matrix.pdf")
    }
    destination.mkdir()
    (destination / "results.json").write_text(json.dumps(report, indent=2) + "\n")
    for name in ("panels/original.pdf", "panels/documented.pdf", "panels/system.pdf",
                 "figures/matrix.pdf", "figures/matrix.png"):
        shutil.copyfile(analysis / name, destination / Path(name).name)
    shutil.copyfile(root / "reproducibility/notices/LICENSE_DEJAVU", destination / "LICENSE_DEJAVU")
    shutil.copyfile(root / "LICENSES/CC-BY-4.0.txt", destination / "CC-BY-4.0.txt")
    source = f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/tree/{report['checkout']}"
    (destination / "ATTRIBUTION.txt").write_text(
        "Amulya Parthasarathy, ReliOps. Original figures and eligible curation: CC BY 4.0.\n"
        "Preserve attribution, link the license and identify changes.\n"
        "https://creativecommons.org/licenses/by/4.0/\n"
        "Embedded DejaVu subsets carry the accompanying LICENSE_DEJAVU.\n"
        f"Source: {source}\nWorkflow: {report['run_url']} (attempt {report['attempt']})\n"
    )
    print(json.dumps(report, indent=2))
    if cases != expected_cases or counts != {"CLAIMS.csv": 89, "inspection.csv": 24}:
        raise ValueError("installed example outcomes or research row counts differ")


if __name__ == "__main__":
    main()
