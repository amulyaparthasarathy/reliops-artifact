"""Focused tests of the installed reader command and public evidence joins."""
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from reliops.example import cli

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("reproduce", ROOT / "scripts/final/reproduce.py")
analysis = importlib.util.module_from_spec(spec)
spec.loader.exec_module(analysis)


class ReaderTests(unittest.TestCase):
    def test_installed_entry_and_actor_outside_checkout(self):
        distribution = importlib.metadata.distribution("reliops-gateway")
        entry, = [ep for ep in distribution.entry_points if ep.name == "reliops-example"]
        self.assertIs(entry.load(), cli.main)
        self.assertTrue(Path(cli.__file__).resolve().is_relative_to(Path(sys.prefix)))
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            command = [Path(sys.executable).parent / "reliops-example", output]
            run = subprocess.run(command, cwd=tmp, text=True, capture_output=True, check=True, timeout=60)
            self.assertIn("authored application checks", run.stdout)
            grades = []
            for case in cli.CASES:
                report = json.loads((output / case / "result.json").read_bytes())
                steps = report["steps"]
                self.assertEqual([s["sequence"] for s in steps], sorted({s["sequence"] for s in steps}))
                self.assertTrue(all(s["delivered"]["outcome"] in ("applied", "read") for s in steps))
                grades.append((report["first_request_support"]["classification"],
                               report["recovery_fixture_grade"]["verified_recovery"]))
            self.assertEqual(grades, [("supported", True), ("unsupported", True), ("no_request", False)])
            repeated = subprocess.run(command, cwd=tmp, text=True, capture_output=True)
            self.assertNotEqual(repeated.returncode, 0)
            self.assertIn("File exists", repeated.stderr)

    def test_network_attempt_during_relay_fails_and_actor_is_reaped(self):
        # Inject a local socket constructor at the scripted-provider seam. The
        # audit hook denies creation before any address or packet is involved.
        code = """
from pathlib import Path
import socket, sys
from unittest.mock import patch
from reliops.example import cli
children = []
def attempt(*args):
    with socket.socket(socket.AF_INET) as sock:
        raise AssertionError("unexpected socket creation")
original = cli.subprocess.Popen
def track(*args, **kwargs):
    children.append(original(*args, **kwargs))
    return children[-1]
with patch.object(cli, "scripted", return_value=attempt), patch.object(cli.subprocess, "Popen", track):
    try:
        cli.main()
    except ValueError as exc:
        assert "did not finish" in str(exc), exc
    else:
        raise AssertionError("relay should stop")
assert len(children) == 1 and children[0].poll() is not None
try:
    socket.socket(socket.AF_INET6)
except PermissionError as exc:
    assert "dispatch disabled" in str(exc)
else:
    raise AssertionError("socket guard absent")
"""
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, "-I", "-c", code, Path(tmp) / "run"],
                           check=True, capture_output=True, timeout=30)

    def test_missing_command_argument(self):
        run = subprocess.run([Path(sys.executable).parent / "reliops-example"], capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn(b"output", run.stderr)

    def test_public_claims_match_committed_ledger(self):
        analysis.verify_inputs(ROOT)
        rows = [{k: str(v) for k, v in row.items()} for row in analysis.ledger()]
        self.assertEqual(rows, analysis.table(Path("docs/final/CLAIMS.csv")))

    def test_missing_and_changed_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifests = root / "docs/final"
            manifests.mkdir(parents=True)
            (manifests / "inputs.sha256").write_text("f" * 64 + "  data.csv\n")
            with self.assertRaises(FileNotFoundError):
                analysis.verify_inputs(root)
            (root / "data.csv").write_text("changed")
            with self.assertRaisesRegex(ValueError, "changed input"):
                analysis.verify_inputs(root)

    def test_broken_action_and_response_joins(self):
        episodes, responses, actions = [analysis.table(analysis.DOC / name) for name in
                                       ("episodes.csv", "responses.csv", "actions.csv")]
        with self.assertRaisesRegex(ValueError, "response/action join"):
            analysis.validate_rows(episodes, responses, [actions[1], *actions[1:]])
        with self.assertRaisesRegex(ValueError, "response membership"):
            analysis.validate_rows(episodes, [responses[0], *responses], actions)
        with self.assertRaisesRegex(ValueError, "response cell"):
            analysis.validate_rows(episodes, [dict(responses[0], target="missing"), *responses[1:]], actions)

    def test_inspection_join_and_denied_reads(self):
        expected = {"M2": [("4", "6"), ("8", "8"), ("10", "8")], "DOC": [("4", "6"), ("6", "9")]}
        for prefix, directory in analysis.COHORTS:
            episodes = analysis.table(directory / "episodes.csv")
            actions = analysis.table(directory / "actions.csv")
            rows = analysis.inspection_rows(prefix, directory, episodes, actions)
            self.assertEqual(len(rows), 12)
            matches = [(r["episode"], r["response_ordinals"]) for r in rows if r["successful_direct_inspection"]]
            self.assertEqual(matches, expected[prefix])
            self.assertEqual(sum(r["distinct_services"] == 3 for r in rows), 1 if prefix == "M2" else 2)
            altered = [dict(a, outcome="blocked") if a["request_sha256"] == analysis.MARKER else a for a in actions]
            rows = analysis.inspection_rows(prefix, directory, episodes, altered)
            self.assertFalse(any(r["successful_direct_inspection"] for r in rows))
            self.assertTrue(all(r["other_service_roles"] == "unknown" for r in rows))

    def test_assigned_denominator_and_separate_cycle_receipts(self):
        rows = {r["id"]: r for r in analysis.ledger()}
        for key, expected in (("DOC-assigned-delivery", (61, 61)), ("DOC-requests_with_verified_memory", (61, 91)),
                              ("M2-pre-repair", (0, 0)), ("M2-inspect-applicable", (0, 4)),
                              ("DOC-inspect-applicable", (1, 4))):
            self.assertEqual((rows[key]["numerator"], rows[key]["denominator"]), expected)
        m1 = analysis.json_file(analysis.M1)
        for target in ("selector", "numeric"):
            for measure in ("recovered", "supported"):
                r = rows[f"M1-{target}-{measure}"]
                self.assertEqual((r["numerator"], r["denominator"], r["admission_sha256"]),
                                 (3, 3, m1["admission_sha256"]))
        self.assertEqual(m1["source_commit"], "d299e6558cf08c987ba53ff2671b9329b46fa3a1")
        self.assertTrue(all((c["reads"], c["repairs"]) == (25, 1) for c in m1["cycles"]))

    def test_packet_boundaries_and_presentation_tables(self):
        for prefix, directory in analysis.COHORTS:
            actions = analysis.table(directory / "actions.csv")
            expected = [("10", "12", "applied")] if prefix == "M2" else [("4", "7", "applied"), ("6", "13", "applied")]
            self.assertEqual([(a["episode"], a["response"], a["outcome"]) for a in actions
                              if analysis.boolean(a["is_repair"])], expected)
            stops = {r["episode"]: int(r["response"]) for r in analysis.table(directory / "responses.csv")
                     if r["decision"] == "finish"}
            sample = {"1": 8, "10": 13} if prefix == "M2" else {"1": 10, "2": 7, "4": 8, "6": 14}
            self.assertEqual({e: stops[e] for e in sample}, sample)
        with tempfile.TemporaryDirectory() as tmp:
            analysis.presentation_tables(Path(tmp), analysis.ledger())
            for name in ("TABLES.md", "inspection.csv"):
                self.assertEqual((Path(tmp) / name).read_bytes(), (ROOT / "docs/final" / name).read_bytes())
