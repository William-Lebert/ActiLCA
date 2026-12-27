"""Independent arithmetic fixture: two tanks, integer volumes and a small meter increment."""

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import actilca


class WaterEvidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.rows = []
        self.cases = {}
        # These values are constructed to test decimal rounding and equal intensity.
        for name, e, v in (("left", "6", "2"), ("right", "12.000017", "4")):
            for key, metric, value, unit in (
                ("E", "operating_electricity", e, "kWh"),
                ("V", "qualifying_water", v, "m3"),
            ):
                self.rows.append(
                    {
                        "study_id": "tanks",
                        "case_id": name,
                        "record_id": key,
                        "kind": "activity",
                        "metric_id": metric,
                        "parent_id": None,
                        "process_id": None,
                        "service_id": "demo",
                        "fu_value": "1",
                        "fu_unit": "m3",
                        "basis": "per_batch",
                        "boundary_id": "all",
                        "method_id": None,
                        "method_version": None,
                        "state": "exact",
                        "value": value,
                        "limit": None,
                        "unit": unit,
                        "evidence": "scenario",
                        "source_ref": name + "/" + key,
                    }
                )
            self.cases[name] = {
                "source_ref": name + "/end",
                "energy_id": "E",
                "water_id": "V",
                "pollutant": "X",
                "mass_basis": "mass",
                "matrix": "virtual",
                "influent": "stock",
                "water_stock": "w",
                "preparation_batch": "p",
                "boundary": "whole",
                "sample_id": name + "-sample",
                "location": "after separation and before delivery",
                "rule": "direct_lte",
                "threshold_mg_L": "1",
                "window_min": "8",
                "sample_min": "8",
                "sample_mg_L": "1",
                "sample_state": "exact",
                "qc": "valid",
                "separation": "complete",
                "metering": "complete",
                "delivery": "delivered",
                "net_m3": v,
                "evidence": "scenario",
            }
        self.right = self.cases["right"]

    def review(self, name="run", invalid=False):
        src, spec, out = (
            self.root / "source.json",
            self.root / "spec.json",
            self.root / name,
        )
        src.write_text(
            json.dumps({"schema_version": "actilca.exchange/1", "records": self.rows})
        )
        spec.write_text(
            json.dumps(
                {
                    "schema_version": "actilca.review-spec/1",
                    "study_id": "tanks",
                    "scope": "scenario",
                    "input_sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
                    "reference": "left",
                    "target": "right",
                    "profile": "qualified_water",
                    "metric_id": "operating_electricity",
                    "cases": self.cases,
                }
            )
        )
        receipt = actilca.review_file(src, spec=spec, output_dir=out)
        if invalid:
            self.assertEqual(receipt["status"], "invalid")
            self.assertFalse(out.exists())
            return
        self.assertEqual(receipt["status"], "reviewed", receipt)
        self.assertTrue(
            actilca.verify_package(out, manifest_sha256=receipt["manifest_sha256"])
        )
        result = json.loads((out / "result.json").read_bytes())
        self.page = (out / "report.html").read_text(encoding="utf-8")
        with (out / "differences.csv").open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                if row["claim_id"] in ("total_difference", "batch_energy_difference"):
                    claim = result[row["claim_id"]]
                    self.assertEqual(row["value"], claim["value"] or "")
                    self.assertEqual(row["status"], claim["status"])
        return result

    def test_exact_batch_difference(self):
        result = self.review()
        self.assertEqual(result["total_difference"]["value"], "0.00000425")
        self.assertEqual(result["batch_energy_difference"]["value"], "6.000017")
        self.assertIn("<td>batch_energy_difference</td><td>6.000017</td>", self.page)

    def test_zero_and_conflicting_declaration(self):
        self.rows[-1]["value"] = "0"
        result = self.review()
        self.assertIsNone(result["total_difference"]["value"])
        self.assertEqual(result["batch_energy_difference"]["value"], "6.000017")
        self.assertIn("zero_volume", result["sides"][1]["conflicts"])
        self.assertIn("volume_conflict", result["sides"][1]["conflicts"])
        self.right["net_m3"] = "0"
        self.assertEqual(self.review("zero")["sides"][1]["conflicts"], ["zero_volume"])

    def test_terminal_and_meter_evidence(self):
        original = self.right.copy()
        for field, changes in (
            ("late", {"sample_min": "8.01"}),
            ("position", {"location": "inlet"}),
            ("reused", {"sample_id": "left-sample"}),
            ("qc", {"qc": "invalid"}),
            ("separation", {"separation": "incomplete"}),
            ("metering", {"metering": "incomplete"}),
            ("nominal", {"metering": None}),
            ("net", {"net_m3": None}),
            ("gross", {"net_m3": "5"}),
            (
                "censored",
                {
                    "sample_mg_L": None,
                    "sample_state": "below_loq",
                    "sample_limit_mg_L": "1",
                },
            ),
        ):
            with self.subTest(field=field):
                self.cases["right"] = {**original, **changes}
                result = self.review(field)
                self.assertIsNone(result["total_difference"]["value"])
                self.assertIsNone(result["sides"][1]["intensity"]["value"])
                self.assertEqual(
                    result["sides"][0]["intensity"]["value"],
                    None if field == "reused" else "3",
                )
                batch = field not in ("separation", "metering", "nominal")
                self.assertEqual(
                    result["batch_energy_difference"]["value"],
                    "6.000017" if batch else None,
                )
                self.assertEqual(
                    result["comparison"],
                    "insufficient_evidence"
                    if field in ("reused", "nominal", "net", "censored")
                    else "not_comparable",
                )

    def test_separate_missing_conflict_and_invalid(self):
        self.right["net_m3"] = None
        self.rows[-1].update(state="missing", value=None)
        self.assertEqual(self.review("missing")["comparison"], "insufficient_evidence")
        self.right["sample_min"] = "9"
        r = self.review("conflict")
        self.assertEqual(r["comparison"], "not_comparable")
        self.assertIn("right:missing_volume", r["reasons"])
        del self.right["sample_min"]
        self.review("invalid", invalid=True)

    def test_declared_zero_with_unresolved_or_positive_record(self):
        self.right["net_m3"] = "0.000"
        for state, value, limit in (
            ("missing", None, None),
            ("below_loq", None, "0.08"),
            ("exact", "4", None),
        ):
            with self.subTest(state=state):
                self.rows[-1].update(state=state, value=value, limit=limit)
                r = self.review(state)
                side = r["sides"][1]
                self.assertIn("zero_declared_volume", side["conflicts"])
                self.assertNotIn("zero_volume", side["conflicts"])
                self.assertEqual(r["comparison"], "not_comparable")
                if value is None:
                    self.assertIn("missing_volume", side["unknown"])
                    self.assertNotIn("volume_conflict", side["conflicts"])
                else:
                    self.assertIn("volume_conflict", side["conflicts"])
                self.assertEqual(side["water"]["state"], state)
                self.assertEqual(side["water"]["limit"], limit)
                self.assertIsNone(side["intensity"]["value"])
                self.assertIsNone(r["total_difference"]["value"])
                self.assertEqual(r["batch_energy_difference"]["value"], "6.000017")
                self.assertIn("zero_declared_volume", self.page)

    def test_positive_declaration_cannot_replace_missing_record(self):
        self.rows[-1].update(state="missing", value=None)
        r = self.review()
        self.assertEqual(r["comparison"], "insufficient_evidence")
        self.assertEqual(r["sides"][1]["conflicts"], [])
        self.assertIsNone(r["sides"][1]["intensity"]["value"])
