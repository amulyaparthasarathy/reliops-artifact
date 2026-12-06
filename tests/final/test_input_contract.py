"""Exercise the installed reader's integrity gates on disposable input copies."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
MANIFEST = Path("docs/final/inputs.sha256")
ORIGINAL = Path("reproducibility/historical-inputs.sha256")
DECISION = Path("docs/DECISIONS.md")
ENTRY = Path("scripts/final/reproduce.py")
PROJECTED = Path("docs/reviews/2026-11-23_M1_TARGET_ADMISSION_RESULTS.json")


class InputContractTest(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.checkout = Path(self.work.name) / "checkout"
        names = [Path(line.split("  ", 1)[1]) for line in (ROOT / MANIFEST).read_text().splitlines()]
        for path in [ENTRY, MANIFEST, ORIGINAL, DECISION, *names]:
            target = self.checkout / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / path, target)

    def rejected(self, expected):
        output = Path(self.work.name) / "result"
        run = subprocess.run([sys.executable, "-IB", self.checkout / ENTRY, output],
                             cwd=self.checkout, capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 1)
        self.assertIn(expected, run.stderr)
        self.assertFalse(output.exists())

    def test_missing_projected_input(self):
        (self.checkout / PROJECTED).unlink()
        self.rejected(str(PROJECTED))

    def test_changed_projected_input(self):
        with (self.checkout / PROJECTED).open("ab") as stream:
            stream.write(b"\n")
        self.rejected("changed input")

    def test_removed_manifest_entry(self):
        manifest = self.checkout / MANIFEST
        manifest.write_text("".join(line for line in manifest.read_text().splitlines(keepends=True)
                                    if not line.endswith(f"  {PROJECTED}\n")))
        self.rejected("destination input manifest changed")

    def test_changed_historical_identity(self):
        with (self.checkout / ORIGINAL).open("ab") as stream:
            stream.write(b"\n")
        self.rejected("historical input manifest changed")

    def test_changed_decision(self):
        path = self.checkout / DECISION
        path.write_text(path.read_text().replace("D1 is accepted.", "D1 was accepted."))
        self.rejected("D1 decision changed")

    def test_missing_decision_boundary(self):
        path = self.checkout / DECISION
        path.write_text(path.read_text().split("## Export boundary")[0])
        self.rejected("substring not found")
