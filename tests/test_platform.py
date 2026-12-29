"""Test the acceptance gate independently from the package version it checks."""

import contextlib
import io
import runpy
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
gate = runpy.run_path(str(TOOLS / "accept_platform.py"))


class PlatformAcceptance(unittest.TestCase):
    def setUp(self):
        self.reports = []
        for system, version in sorted(gate["MATRIX"]):
            report = {key: {} for key in gate["RECORDS"]}
            report.update(
                system=system,
                python=version + ".1",
                sha256="digest",
                commit="head",
                status="PASS",
                provider=gate["PIN"],
                tree=gate["TREE"],
                denials=[13, 13],
                science={},
                checks={},
                test_names=[],
                scripts={},
                fixture={},
                skips=[],
                reviews={
                    str(i): {str(k): "original" for k in range(7)} for i in range(17)
                },
            )
            self.reports.append(report)

    def check(self):
        with contextlib.redirect_stdout(io.StringIO()):
            gate["compare"](self.reports, "head", "digest")

    def test_matching_receivers(self):
        self.check()

    def test_duplicate_receiver(self):
        self.reports[1] = self.reports[0]
        with self.assertRaisesRegex(ValueError, "matrix"):
            self.check()

    def test_wrong_build(self):
        for report in self.reports:
            report["sha256"] = "other"
        with self.assertRaisesRegex(ValueError, "candidate"):
            self.check()

    def test_wrong_artifact(self):
        self.reports[1]["reviews"]["1"]["2"] = "replaced"
        with self.assertRaisesRegex(ValueError, "reviews"):
            self.check()

    def test_missing_offline_test(self):
        self.reports[2]["denials"].pop()
        with self.assertRaisesRegex(ValueError, "offline"):
            self.check()

    def test_minimal_receiver(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gate["bundle"](root)
            self.assertEqual({"tools", "examples"}, {f.name for f in root.iterdir()})
            self.assertEqual(17, len(list(root.glob("examples/review/*/review.json"))))
            self.assertFalse(list(root.rglob("expected.json")))
            self.assertFalse((root / "examples/reference").exists())
