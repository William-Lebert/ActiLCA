import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import actilca

FIX = Path(__file__).resolve().parents[1] / "examples/review"


def read(p):
    return json.loads(p.read_bytes())


def write(p, obj):
    p.write_bytes(json.dumps(obj, ensure_ascii=False).encode())


class ReviewTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.src = self.root / "输入.json"
        self.spec = self.root / "review.json"
        self.n = 0
        self.load()

    def load(self, num=1):
        d = next(FIX.glob(f"{num:02}-*"))
        self.decl = read(d / "review.json")
        self.obj = read(d / "source.json")
        self.rows = self.obj["records"]
        self.b = self.decl["cases"][self.decl["target"]]
        self.a = self.decl["cases"][self.decl["reference"]]

    def run_case(self, invalid=False):
        write(self.src, self.obj)
        self.decl["input_sha256"] = hashlib.sha256(self.src.read_bytes()).hexdigest()
        write(self.spec, self.decl)
        self.n += 1
        self.dest = self.root / str(self.n)
        resp = actilca.review_file(self.src, spec=self.spec, output_dir=self.dest)
        if invalid:
            self.assertEqual(resp["status"], "invalid", resp)
            self.assertFalse(self.dest.exists())
            return resp["issues"][0]
        self.assertEqual(resp["status"], "reviewed", resp)
        self.sha = resp["manifest_sha256"]
        self.assertTrue(actilca.verify_package(self.dest, manifest_sha256=self.sha))
        return read(self.dest / "result.json")

    def test_C01_C02_C28(self):
        reports = []
        for i in (1, 2):
            d = next(FIX.glob(f"{i:02}-*"))
            src = next(d.glob("source.*"))
            dest = self.root / str(i)
            self.assertEqual(
                actilca.review_file(src, spec=d / "review.json", output_dir=dest)[
                    "status"
                ],
                "reviewed",
            )
            bad = actilca.review_file(
                src,
                spec=next(FIX.glob(f"{3 - i:02}-*/review.json")),
                output_dir=self.root / "bad",
            )
            self.assertEqual(bad["issues"][0]["code"], "digest_mismatch")
            reports.append(read(dest / "result.json"))
        self.assertNotEqual(reports[0]["input_sha256"], reports[1]["input_sha256"])
        for report, expected in zip(reports, ([0, 3, 2, 5], [2, 5, 4, 7]), strict=True):
            refs = (
                report["total_difference"]["source_refs"]
                + report["pairs"][1]["difference"]["source_refs"]
            )
            self.assertEqual(
                [r["raw"]["value"] for r in refs], ["10", "9500", "-2", "-500"]
            )
            self.assertEqual(
                [
                    r["locator"].get("pointer", r["locator"].get("csv_line"))
                    for r in refs
                ],
                [f"/records/{n}/value" for n in expected]
                if report is reports[0]
                else expected,
            )

    def test_C03_C04_C35_XC08(self):
        for patchdata in (
            {"provider": "ok"},
            {"schema_version": "piezolca.study-package/1"},
            {"target": "A"},
            {"study_id": "other"},
            {"scope": True},
            {"cases": []},
            {"status": "success"},
        ):
            self.load()
            self.decl.update(patchdata)
            self.assertEqual(self.run_case(True)["file"], "spec")
        self.load()
        del self.b["service"]
        self.assertEqual(self.run_case(True)["location"]["pointer"], "/cases/B/service")
        self.spec.write_bytes(b'{"a":1,"a":2}')
        self.assertEqual(
            actilca.review_file(self.src, spec=self.spec, output_dir=self.dest)[
                "issues"
            ][0]["code"],
            "duplicate_key",
        )
        self.load()
        self.rows[0]["unit"] = "Wh"
        self.assertEqual(self.run_case(True)["code"], "unit_incompatible")
        self.load()
        self.b["total_id"] = "p1"
        self.assertEqual(self.run_case(True)["code"], "invalid_selection")
        self.load(14)
        self.decl.update(profile="impact_per_fu", metric_id="climate_change")
        self.run_case(True)
        self.obj = {"time": [1], "power": [200]}
        self.assertEqual(self.run_case(True)["code"], "unsupported_schema")

    def test_C05_C31(self):
        self.assertEqual(
            actilca.review_file(self.src, spec=self.spec, output_dir=self.root)[
                "status"
            ],
            "io_error",
        )
        self.run_case()
        first = self.dest
        sha = self.sha
        self.assertEqual(
            actilca.review_file(self.src, spec=self.spec, output_dir=first)["status"],
            "io_error",
        )
        self.rows[0]["value"] = "42"
        self.run_case()
        (first / "totals.csv").write_bytes((self.dest / "totals.csv").read_bytes())
        self.assertFalse(actilca.verify_package(first, manifest_sha256=sha))
        (self.dest / "issues.csv").write_bytes(b"")
        self.assertFalse(actilca.verify_package(self.dest, manifest_sha256=self.sha))
        f = self.root / "retry"
        with patch.object(Path, "write_bytes", side_effect=OSError("disk full")):
            self.assertEqual(
                actilca.review_file(self.src, spec=self.spec, output_dir=f)["status"],
                "io_error",
            )
        self.assertFalse(f.exists())
        # Interrupt the real publication at the final rename in a separate interpreter.
        code = "import sys,runpy;sys.addaudithook(lambda event,args: (_ for _ in ()).throw(KeyboardInterrupt()) if event=='os.rename' else None);runpy.run_module('actilca',run_name='__main__')"
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                code,
                "review",
                self.src,
                "--spec",
                self.spec,
                "--output-dir",
                f,
            ],
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 130, proc.stderr)
        self.assertFalse(f.exists())
        self.assertEqual(
            actilca.review_file(self.src, spec=self.spec, output_dir=f)["status"],
            "reviewed",
        )

    def test_C07_C13_C21_C22(self):
        x = self.run_case()
        a, b = x["sides"]
        self.assertEqual(
            [a[k]["value"] for k in ("positive", "negative", "subtotal", "residual")],
            ["12", "-2", "10", "0"],
        )
        self.assertEqual(
            [r["share"]["display"] for s in (a, b) for r in s["details"]],
            ["120", "-20", "105.2632", "-5.2632"],
        )
        self.assertEqual(b["total"]["factor"], "0.001")
        self.assertEqual([p["difference"]["value"] for p in x["pairs"]], ["-2", "1.5"])
        self.decl.update(reference="B", target="A")
        for _ in range(2):
            self.rows.reverse()
            x = self.run_case()
            self.assertEqual(x["total_difference"]["value"], "0.5")
            self.assertEqual(x["relative_change"]["value"], "100/19")
            self.assertEqual(
                [p["difference"]["value"] for p in x["pairs"]], ["2", "-1.5"]
            )

    def test_C08_C09_C10_XC04_XC06_XC08(self):
        for k in (
            "service",
            "reference_flow",
            "quality",
            "boundary",
            "system_model",
            "period",
            "geography",
            "allocation",
            "database",
            "database_version",
        ):
            for v, status in [
                ("other", "not_comparable"),
                (None, "insufficient_evidence"),
            ]:
                self.load()
                self.b[k] = v
                x = self.run_case()
                self.assertEqual(x["comparison"], status, k)
                self.assertIsNone(x["total_difference"]["value"])
                self.assertEqual(x["sides"][1]["closure"], "closed")
                self.assertTrue(
                    any(c["field"] == k and c["target"] == v for c in x["conditions"])
                )
        for k, v in (
            ("fu_value", "2"),
            ("basis", "per_batch"),
            ("service_id", "other"),
            ("boundary_id", "other"),
            ("method_version", "v2"),
        ):
            self.load(10)
            for r in self.rows[3:]:
                r[k] = v
            x = self.run_case()
            self.assertEqual(x["comparison"], "not_comparable")
            self.assertIn("unknown:database_version", x["reasons"])

    def test_C11_C14_C15_C16_C23(self):
        for n in (1, 3, 6, 8, 9, 12):
            self.load(n)
            x = self.run_case()
            b = x["sides"][1]
            if n in (3, 6, 8, 12):
                self.assertEqual(x["relative_change"]["value"], "-5")
                self.assertFalse(any(r["share"]["value"] for r in b["details"]))
            if n == 9:
                self.assertEqual(b["subtotal"]["value"], "9.5")
            if n == 8:
                self.assertIsNone(b["residual"]["value"])
            if n == 12:
                self.assertEqual(b["residual"]["value"], "1")
            for origin in ["unknown", "derived_from_detail", None]:
                self.b["total_origin"] = origin
                self.assertIsNone(self.run_case()["total_difference"]["value"])
        self.load()
        self.b["coverage"] = "unknown"
        self.assertEqual(self.run_case()["sides"][1]["coverage"], "unknown")
        self.b["source_ref"] = None
        self.assertEqual(self.run_case()["comparison"], "insufficient_evidence")

    def test_C12_C18_C19(self):
        for state in ("below_lod", "below_loq", "excluded", "not_evaluated", "missing"):
            self.load()
            self.rows[-1].update(
                state=state,
                value=None,
                limit="20" if state.startswith("below") else None,
            )
            x = self.run_case()
            self.assertEqual(x["sides"][1]["subtotal"]["value"], "10")
            self.assertEqual(x["sides"][1]["details"][1]["state"], state)
            self.assertNotEqual(x["attribution"], "complete")
        self.load()
        self.rows[1]["process_id"] = "process-2"
        self.assertIsNone(self.run_case()["sides"][0]["subtotal"]["value"])
        self.load()
        self.a["processes"][1]["stage"] = None
        self.assertIsNone(self.run_case()["sides"][0]["subtotal"]["value"])
        self.load()
        self.rows[2]["parent_id"] = "p1"
        self.run_case(True)
        self.load()
        self.rows[-1]["method_version"] = "v2"
        self.run_case(True)

    def test_C17_C19_C20_C24_C26(self):
        self.load(5)
        x = self.run_case()
        self.assertEqual(x["sides"][0]["subtotal"]["value"], "0")
        self.assertIsNone(x["relative_change"]["value"])
        self.assertEqual(x["attribution"], "complete")
        self.rows[1]["value"] = "2.000000000001"
        self.assertEqual(self.run_case()["sides"][0]["closure"], "open")
        self.rows[1]["value"] = "1"
        self.rows[0]["value"] = "-1"
        x = self.run_case()
        self.assertEqual(x["sides"][0]["closure"], "closed")
        self.assertIsNone(x["relative_change"]["value"])
        self.rows[0]["value"] = "1000000"
        for v, expected in (("1000001", "closed"), ("1000000", "open")):
            self.rows[1]["value"] = v
            self.assertEqual(self.run_case()["sides"][0]["closure"], expected)
        self.b["closed"] = True
        self.run_case(True)
        self.load(11)
        x = self.run_case()
        self.assertEqual(x["attribution_check"]["value"], "0.000005")
        self.assertEqual(x["attribution_check"]["threshold"], "0.0000005")
        self.rows[0]["value"] = "9.5"
        self.rows[1]["value"] = "11.5"
        x = self.run_case()
        self.assertEqual(x["relative_change"]["value"], "0")
        self.assertEqual(x["attribution"], "delta_mismatch")
        self.assertIsNone(x["pairs"][0]["difference"]["value"])

    def test_C25_C27_C30(self):
        self.b["processes"][0]["stage"] = "other"
        self.assertEqual(self.run_case()["attribution"], "stage_mismatch")
        self.load()
        self.rows.append(
            dict(self.rows[-1], record_id="z", process_id="third", value="0")
        )
        self.assertEqual(self.run_case()["sides"][1]["extra"], ["third"])
        self.load()
        self.a["processes"][0]["name"] = '=<script>"中文"</script>'
        self.rows[2]["source_ref"] = "+中文"
        x = self.run_case()
        html = (self.dest / "report.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>", html)
        self.assertNotIn(str(self.root), html)
        with (self.dest / "contributions.csv").open(
            encoding="utf-8-sig", newline=""
        ) as f:
            rows = list(csv.DictReader(f))
        self.assertTrue(rows[0]["name"].startswith("'="))
        self.assertEqual(rows[1]["source_ref"], "'+中文")
        self.assertEqual(rows[1]["value"], "-2")
        self.assertEqual(x["sides"][0]["details"][1]["source_ref"], "+中文")
        self.rows[2]["source_ref"] = "bad\nref"
        self.run_case(True)

    def test_C32_C33_C34_XC01_XC02(self):
        self.load(14)
        x = self.run_case()
        self.assertEqual([s["intensity"]["value"] for s in x["sides"]], ["1.2", "1.25"])
        self.assertEqual(x["batch_energy_difference"]["value"], "-0.2")
        self.assertEqual(x["total_difference"]["value"], "0.05")
        for changes in [
            {"mass_basis": "salt"},
            {"location": "upstream"},
            {"metering": "incomplete"},
            {"qc": "invalid"},
            {"window_min": "150", "threshold_mg_L": "2"},
            {"separation": "incomplete"},
            {"net_m3": "1"},
            {"sample_mg_L": "3.1"},
            {
                "sample_state": "below_loq",
                "sample_mg_L": None,
                "sample_limit_mg_L": "1",
            },
        ]:
            self.load(14)
            self.b.update(changes)
            self.assertIsNone(self.run_case()["total_difference"]["value"], changes)
        self.load(14)
        self.rows[-1].update(value=None, state="missing")
        self.b["net_m3"] = None
        self.assertEqual(self.run_case()["comparison"], "insufficient_evidence")
        self.load(14)
        self.rows.append(dict(self.rows[-1], record_id="V2"))
        self.assertIsNone(self.run_case()["sides"][1]["intensity"]["value"])
        self.load(14)
        self.a["sample_min"] = self.b["sample_min"] = "131"
        self.assertEqual(self.run_case()["comparison"], "not_comparable")

    def test_XC03_XC04_XC07_XC08(self):
        for left, right, delta in [
            ("4", "4", "0"),
            ("3.4", "3.8", "0.4"),
            ("5", "4", "-1"),
        ]:
            self.load(8)
            for c in (self.a, self.b):
                c.update(
                    service="one item", reference_flow="one service", quality="design-5"
                )
            for row, value in zip(self.rows, [left, right], strict=True):
                row.update(value=value, unit="kg CO2e", fu_unit="item")
            x = self.run_case()
            self.assertEqual(x["total_difference"]["value"], delta)
            self.assertFalse(x["attribution_check"]["complete"])
            if left == "5":
                self.assertEqual(x["relative_change"]["value"], "-20")
            for k, v, state in [
                ("quality", "design-3", "not_comparable"),
                ("quality", None, "insufficient_evidence"),
                ("reference_flow", "alternate", "not_comparable"),
            ]:
                self.b[k] = v
                self.assertEqual(self.run_case()["comparison"], state)
                self.b[k] = self.a[k]

    def test_XC05_XC06(self):
        for r, v in zip(self.rows, ["8", "6", "2", "7", "4", "3"], strict=True):
            r.update(value=v, unit="kg CO2e")
        for c in (self.a, self.b):
            c["quality"] = "99%"
        x = self.run_case()
        self.assertEqual(x["total_difference"]["value"], "-1")
        self.assertEqual(x["relative_change"]["value"], "-12.5")
        self.assertEqual([p["difference"]["value"] for p in x["pairs"]], ["-2", "1"])
        self.b["quality"] = "98%"
        self.assertEqual(self.run_case()["comparison"], "not_comparable")
        self.b.update(quality="99%", allocation=None)
        self.assertEqual(self.run_case()["comparison"], "insufficient_evidence")
        self.b.update(
            allocation=self.a["allocation"], total_origin="derived_from_detail"
        )
        self.rows.pop()
        self.assertIsNone(self.run_case()["total_difference"]["value"])

    def test_C18_C19_XC02_identity(self):
        self.load(5)
        x = self.run_case()
        self.assertTrue(all(r["tied_magnitude"] for r in x["sides"][0]["details"]))
        self.assertTrue(all(r["rank"] is None for r in x["sides"][0]["details"]))
        self.load()
        self.a["processes"].append(dict(self.a["processes"][0]))
        self.assertIsNone(self.run_case()["sides"][0]["subtotal"]["value"])
        self.load(14)
        self.b["sample_id"] = self.a["sample_id"]
        x = self.run_case()
        self.assertEqual(x["comparison"], "insufficient_evidence")
        self.assertIsNone(x["total_difference"]["value"])

    def test_C26_C27_signed_residual_and_conflict_projections(self):
        for n in (1, 3, 4, 11, 14, 15):
            self.load(n)
            result = self.run_case()
            with (self.dest / "differences.csv").open(
                encoding="utf-8-sig", newline=""
            ) as f:
                rows = list(csv.DictReader(f))
            for key in ("total_difference", "relative_change", "attribution_check"):
                x = next(r for r in rows if r["claim_id"] == key)
                self.assertEqual(x["value"], result[key]["value"] or "")
                self.assertEqual(x["status"], result[key]["status"])
                self.assertEqual(x["unit"], result[key]["unit"])
                self.assertEqual(
                    json.loads(x["source_refs"]), result[key]["source_refs"]
                )
            if n != 1:
                self.assertTrue(
                    all(
                        not row["value"]
                        for row in rows
                        if row["claim_id"].startswith("process_difference")
                    )
                )
            html = (self.dest / "report.html").read_text(encoding="utf-8")
            self.assertIn(result["comparison"], html)
            self.assertIn(result["spec_sha256"], html)
            self.assertNotIn("<script", html)
        self.load(11)
        from actilca.analysis import close

        def inconsistent(s, t):
            state, residual, threshold = close(s, t)
            return (state, residual + 1 if t < 0 else residual, threshold)

        with patch("actilca.analysis.close", side_effect=inconsistent):
            write(self.src, self.obj)
            self.decl["input_sha256"] = hashlib.sha256(
                self.src.read_bytes()
            ).hexdigest()
            write(self.spec, self.decl)
            dest = self.root / "inconsistent"
            reply = actilca.review_file(self.src, spec=self.spec, output_dir=dest)
            self.assertEqual(reply["status"], "internal_error")
            self.assertFalse(dest.exists())

    def test_C03_C34_C35_separate_inputs(self):
        self.load(14)
        self.b.update(net_m3="0.75")
        x = self.run_case()
        self.assertIn("volume_conflict", x["sides"][1]["conflicts"])
        self.assertIsNone(x["sides"][1]["intensity"]["value"])
        self.load()
        self.rows.append(dict(self.rows[0], case_id="extra"))
        self.assertEqual(len(self.run_case()["unselected"]), 1)
        self.obj = {"schema_version": "piezolca.study-package/1", "verified": True}
        self.assertEqual(self.run_case(True)["code"], "unsupported_schema")
        self.load()
        self.b.update(source_ref="unknown")
        self.assertEqual(self.run_case()["comparison"], "insufficient_evidence")

    def test_M05_reserved_process_identity(self):
        for token in ("unknown", "missing", "missing-1", "UNKNOWN"):
            self.load()
            for c in (self.a, self.b):
                c["processes"][0]["id"] = token
            for r in self.rows:
                if r["process_id"] == "process-1":
                    r["process_id"] = token
            x = self.run_case()
            self.assertEqual(x["total_difference"]["value"], "-0.5")
            self.assertEqual(x["sides"][0]["subtotal"]["value"], "10")
            if token in ("unknown", "missing"):
                self.assertIn("unknown_process_id", x["sides"][0]["gaps"])
                self.assertFalse(x["attribution_check"]["complete"])
                self.assertTrue(
                    all(p["difference"]["value"] is None for p in x["pairs"])
                )
                self.assertIn("unknown_process_id", [p["match"] for p in x["pairs"]])
                self.assertTrue(
                    all(r["rank"] is None for r in x["sides"][1]["details"])
                )
            else:
                self.assertEqual(x["attribution"], "complete")

    def test_M06_missing_sample(self):
        for token in (None, "unknown", "missing", "missing-1", "Missing"):
            self.load(14)
            self.b["sample_id"] = token
            x = self.run_case()
            self.assertEqual(x["batch_energy_difference"]["value"], "-0.2")
            self.assertEqual(x["sides"][0]["intensity"]["value"], "1.2")
            if token in (None, "unknown", "missing"):
                self.assertEqual(x["comparison"], "insufficient_evidence")
                self.assertIsNone(x["sides"][1]["intensity"]["value"])
                self.assertIsNone(x["total_difference"]["value"])
            else:
                self.assertEqual(x["total_difference"]["value"], "0.05")

    def test_M07_shared_sample(self):
        self.load(14)
        self.b["sample_id"] = self.a["sample_id"]
        x = self.run_case()
        self.assertEqual(x["comparison"], "insufficient_evidence")
        self.assertEqual(x["batch_energy_difference"]["value"], "-0.2")
        for side in x["sides"]:
            self.assertIsNone(side["intensity"]["value"])
            self.assertIn(
                "ambiguous_sample_identity", side["intensity"]["reason_codes"]
            )
        self.assertIn("ambiguous_sample_identity", x["reasons"])
        self.b["sample_min"] = "131"
        self.assertEqual(self.run_case()["comparison"], "not_comparable")

    def test_M08_context(self):
        for token in ("unknown", "missing", None):
            self.load()
            self.a["database_version"] = self.b["database_version"] = token
            x = self.run_case()
            self.assertEqual(x["comparison"], "insufficient_evidence")
            self.assertIsNone(x["total_difference"]["value"])
            self.b["quality"] = "other"
            x = self.run_case()
            self.assertEqual(x["comparison"], "not_comparable")
            self.assertIn("unknown:database_version", x["reasons"])
        self.load()
        self.a["database_version"] = "missing"
        self.assertEqual(self.run_case()["comparison"], "insufficient_evidence")

    def test_M08_evidence(self):
        for n in (1, 14):
            self.load(n)
            self.decl["scope"] = "measured"
            self.rows[0]["evidence"] = "measured"
            x = self.run_case()
            self.assertEqual(x["evidence_classes"], ["measured", "scenario"])
            self.assertIn("scope_evidence_mismatch", [i["code"] for i in x["issues"]])
            self.assertIn(
                "scope_evidence_mismatch",
                (self.dest / "issues.csv").read_text(encoding="utf-8"),
            )
            page = (self.dest / "report.html").read_text(encoding="utf-8")
            self.assertIn("声明与输入证据不一致", page)
            self.assertIn("Scope differs from input evidence", page)
            self.assertEqual(x["comparison"], "comparable")

    def test_M09_M10_water_boundaries(self):
        self.load(14)
        self.b.update(sample_min="130", sample_mg_L="3")
        for value, want in (
            ("0.95999", "-0.0000125"),
            ("0.96", "0"),
            ("0.96001", "0.0000125"),
        ):
            self.rows[-2].update(value=value, unit="kWh")
            x = self.run_case()
            self.assertEqual(x["total_difference"]["value"], want)
            self.assertEqual(x["total_difference"]["display"], want)
        for change in (
            {"sample_min": "130.001"},
            {"sample_mg_L": "3.0001"},
            {"qc": "invalid"},
            {"separation": "incomplete"},
            {"metering": "incomplete"},
            {"net_m3": "1"},
        ):
            self.load(14)
            self.b.update(change)
            self.assertIsNone(self.run_case()["total_difference"]["value"])

    def test_M16_self_contained_files(self):
        self.run_case()

        def verified():
            return actilca.verify_package(self.dest, manifest_sha256=self.sha)

        extra = self.dest / "extra"
        extra.write_bytes(b"")
        self.assertFalse(verified())
        extra.unlink()
        for f in sorted(self.dest.iterdir()):
            old = f.read_bytes()
            f.unlink()
            self.assertFalse(verified())
            f.write_bytes(old + b" ")
            self.assertFalse(verified())
            f.write_bytes(old)
            self.assertTrue(verified())

    def test_M16_links(self):
        self.run_case()
        for f in sorted(self.dest.iterdir()):
            external = f.rename(self.root / f.name)
            try:
                f.symlink_to(external)
            except OSError as err:
                if sys.platform == "win32" and getattr(err, "winerror", None) == 1314:
                    self.skipTest("Windows symlink privilege unavailable")
                raise
            self.assertFalse(
                actilca.verify_package(self.dest, manifest_sha256=self.sha), f.name
            )
            f.unlink()
            external.rename(f)
