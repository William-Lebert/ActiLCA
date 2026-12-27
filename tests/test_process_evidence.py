"""An independent synthetic ledger for process identity and stage checks."""

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import actilca


class ProcessEvidence(unittest.TestCase):
    def setUp(self):
        self.rows = []
        self.cases = {}
        for case, total in (("before", "7"), ("after", "9")):
            for record, value in (("sum", total), ("step", total)):
                detail = record == "step"
                self.rows.append(
                    dict(
                        study_id="ledger",
                        case_id=case,
                        record_id=record,
                        kind="contribution" if detail else "total",
                        metric_id="climate_change",
                        parent_id="sum" if detail else None,
                        process_id="mix" if detail else None,
                        service_id="one-unit",
                        fu_value="1",
                        fu_unit="item",
                        basis="per_fu",
                        boundary_id="gate",
                        method_id="test",
                        method_version="1",
                        state="exact",
                        value=value,
                        limit=None,
                        unit="kg CO2e",
                        evidence="scenario",
                        source_ref=case + "/" + record,
                    )
                )
            self.cases[case] = dict(
                total_id="sum",
                total_origin="separate_report",
                source_ref=case + "/context",
                service="test",
                reference_flow="unit",
                quality="same",
                boundary="gate",
                database="test",
                database_version="1",
                system_model="test",
                allocation="none",
                geography="example",
                period="same",
                coverage="complete",
                processes=[dict(id="mix", name="Mixer", stage="plant")],
            )

    def review(self):
        with tempfile.TemporaryDirectory() as home:
            root = Path(home)
            source, spec, out = root / "data.json", root / "spec.json", root / "out"
            source.write_text(
                json.dumps(dict(schema_version="actilca.exchange/1", records=self.rows))
            )
            spec.write_text(
                json.dumps(
                    dict(
                        schema_version="actilca.review-spec/1",
                        input_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                        scope="scenario",
                        study_id="ledger",
                        reference="before",
                        target="after",
                        profile="impact_per_fu",
                        metric_id="climate_change",
                        cases=self.cases,
                    )
                )
            )
            receipt = actilca.review_file(source, spec=spec, output_dir=out)
            self.assertEqual(receipt["status"], "reviewed", receipt)
            self.assertTrue(
                actilca.verify_package(out, manifest_sha256=receipt["manifest_sha256"])
            )
            result = json.loads((out / "result.json").read_bytes())
            with (out / "differences.csv").open(encoding="utf-8-sig") as fp:
                entry = next(r for r in csv.DictReader(fp) if r["process_id"] == "mix")
            self.assertEqual(result["total_difference"]["value"], "2")
            pair = result["pairs"][0]
            self.assertEqual(json.loads(entry["source_refs"]), pair["source_refs"])
            self.assertEqual(entry["match"], pair["match"])
            html = (out / "report.html").read_text(encoding="utf-8")
            self.assertIn("mix · " + pair["match"] + "　", html)
            return result

    def test_repeated_contributions_keep_all_sources(self):
        self.rows[1]["value"] = "3"
        self.rows.append(
            dict(self.rows[1], record_id="extra", value="4", source_ref="before/extra")
        )
        for _ in range(2):
            r = self.review()
            pair = r["pairs"][0]
            self.assertEqual(pair["match"], "duplicate_process")
            self.assertIsNone(pair["difference"]["value"])
            self.assertCountEqual(
                [v["source_ref"] for v in pair["source_refs"]],
                ["before/extra", "before/step", "after/step"],
            )
            self.assertIsNone(pair["keys"][0])
            self.assertEqual(pair["keys"][1], ["ledger", "after", "step"])
            self.rows.reverse()

    def test_repeated_declarations_do_not_assign_a_stage(self):
        declarations = self.cases["before"]["processes"]
        declarations.append(dict(id="mix", name="Other", stage="transport"))
        for _ in range(2):
            r = self.review()
            self.assertIsNone(r["sides"][0]["details"][0]["process"])
            self.assertEqual(r["pairs"][0]["match"], "duplicate_process")
            self.assertIsNone(r["pairs"][0]["difference"]["value"])
            declarations.reverse()

    def test_same_identifier_in_distinct_cases_is_valid(self):
        pair = self.review()["pairs"][0]
        self.assertEqual(pair["match"], "matched")
        self.assertEqual(pair["difference"]["value"], "2")
        self.assertEqual(len(pair["source_refs"]), 2)

    def test_unknown_stages_cannot_establish_a_match_or_a_conflict(self):
        for left, right in (
            (None, None),
            ("unknown", "unknown"),
            (None, "unknown"),
            ("plant", None),
            ("unknown", "plant"),
        ):
            with self.subTest(left=left, right=right):
                self.cases["before"]["processes"][0]["stage"] = left
                self.cases["after"]["processes"][0]["stage"] = right
                pair = self.review()["pairs"][0]
                self.assertEqual(pair["match"], "unknown_stage")
                self.assertIsNone(pair["difference"]["value"])

    def test_missing_declaration_is_not_a_known_stage_conflict(self):
        self.cases["after"]["processes"] = []
        pair = self.review()["pairs"][0]
        self.assertEqual(pair["match"], "undeclared_process")
        self.assertIsNone(pair["difference"]["value"])

    def test_distinct_known_stages_are_a_conflict(self):
        self.cases["after"]["processes"][0]["stage"] = "shipping"
        pair = self.review()["pairs"][0]
        self.assertEqual(pair["match"], "stage_mismatch")
        self.assertIsNone(pair["difference"]["value"])
