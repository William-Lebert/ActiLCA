"""Domain regressions exercise the public, provider-free review path."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import actilca

DATA = Path(__file__).resolve().parents[1] / "examples/domains"


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class DomainTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.seq = 0

    def load(self, name):
        self.source = read(DATA / name / "source.json")
        self.spec = read(DATA / name / "review.json")

    def review(self, status="reviewed"):
        self.seq += 1
        self.out = self.root / str(self.seq)
        src, spec = self.root / "data.json", self.root / "spec.json"
        src.write_text(json.dumps(self.source), encoding="utf8")
        self.spec["input_sha256"] = digest(src)
        spec.write_text(json.dumps(self.spec), encoding="utf8")
        r = actilca.review_file(src, spec=spec, output_dir=self.out)
        self.assertEqual(r["status"], status, r)
        if status != "reviewed":
            self.assertFalse(self.out.exists())
            return r
        self.anchor = r["manifest_sha256"]
        self.assertTrue(actilca.verify_package(self.out, manifest_sha256=self.anchor))
        result = read(self.out / "result.json")
        self.assertEqual(result["spec_sha256"], digest(spec))
        self.assertEqual(result["input_sha256"], digest(src))
        return result

    def test_material_zero_and_unknown(self):
        self.load("material-4")
        result = self.review()
        self.assertEqual(result["total_difference"]["value"], "0")
        self.assertEqual(result["relative_change"]["value"], "0")
        for side in self.spec["cases"].values():
            side["quality"] = None
        result = self.review()
        self.assertEqual(result["comparison"], "insufficient_evidence")
        self.assertIsNone(result["total_difference"]["value"])

    def test_material_reverse_and_capacity(self):
        self.load("material-5")
        result = self.review()
        self.assertEqual(result["relative_change"]["value"], "200/17")
        self.spec.update(reference="B", target="A")
        result = self.review()
        self.assertEqual(result["relative_change"]["value"], "-200/19")
        self.assertEqual(result["total_difference"]["value"], "-0.4")
        self.spec["cases"]["B"]["quality"] = "guaranteed 3 cycles"
        self.assertEqual(self.review()["comparison"], "not_comparable")

    def test_chemical_discrepancy_leaves_separate_total(self):
        self.load("chemical")
        self.source["records"][-1]["value"] = "3.1"
        result = self.review()
        self.assertEqual(result["sides"][1]["residual"]["value"], "0.1")
        self.assertEqual(result["total_difference"]["value"], "-1")
        self.assertTrue(all(p["difference"]["value"] is None for p in result["pairs"]))
        self.spec["cases"]["B"]["total_origin"] = "derived_from_detail"
        self.assertIsNone(self.review()["total_difference"]["value"])

    def test_equal_delta_different_service(self):
        for name, unit, pct, parts in (
            ("chemical", "kg", "-12.5", ["-2", "1"]),
            ("design", "item", "-20", []),
        ):
            self.load(name)
            result = self.review()
            self.assertEqual(result["sides"][0]["total"]["fu_unit"], unit)
            self.assertEqual(result["total_difference"]["value"], "-1")
            self.assertEqual(result["relative_change"]["value"], pct)
            self.assertEqual([p["difference"]["value"] for p in result["pairs"]], parts)

    def test_independent_bracket_reordered(self):
        self.load("bracket")
        self.source["records"].reverse()
        result = self.review()
        self.assertEqual(result["total_difference"]["value"], "-0.6")
        self.assertEqual(result["relative_change"]["value"], "-10")
        self.assertEqual(
            {p["process_id"]: p["difference"]["value"] for p in result["pairs"]},
            {"fabrication": "-0.8", "operation": "0.2"},
        )
        self.assertEqual(result["native_verification"], "NOT_RUN")

    def test_missing_key_then_new_study(self):
        self.load("chemical")
        del self.spec["cases"]["B"]["allocation"]
        self.review("invalid")
        self.load("design")
        self.assertEqual(self.review()["attribution"], "no_detail")

    def test_activity_only(self):
        src = DATA / "energy.json"
        dest = self.root / "import"
        receipt = actilca.import_file(src, output_dir=dest)
        self.assertEqual(receipt["status"], "imported")
        (row,) = read(dest / "records.json")["records"]
        self.assertEqual((row["value"], row["unit"]), ("0.1", "kWh"))
        self.assertEqual(row["kind"], "activity")
        self.assertFalse((dest / "result.json").exists())

    def test_peak_rejection_and_recovery(self):
        data = read(DATA / "energy.json")
        data["records"][0]["unit"] = "W"
        data["records"][0]["value"] = "200"
        src = self.root / "peak.json"
        src.write_text(json.dumps(data), encoding="utf8")
        r = actilca.import_file(src, output_dir=self.root / "invalid")
        self.assertEqual(r["issues"][0]["code"], "unit_incompatible")
        self.assertFalse((self.root / "invalid").exists())
        self.assertEqual(actilca.inspect_file(DATA / "energy.json")["status"], "valid")

    def test_receipt_loss_no_overwrite(self):
        self.load("design")
        self.review()
        old, original = self.out, self.anchor
        src = DATA / "chemical"
        refused = actilca.review_file(
            src / "source.json", spec=src / "review.json", output_dir=old
        )
        self.assertEqual(refused["status"], "io_error")
        self.load("chemical")
        self.review()
        self.assertFalse(actilca.verify_package(old, manifest_sha256=self.anchor))
        self.assertTrue(actilca.verify_package(old, manifest_sha256=original))

    def test_malformed_manifest_does_not_abort_next_check(self):
        self.load("bracket")
        self.review()
        corrupt = self.out
        self.review()
        manifest = corrupt / "manifest.json"
        manifest.write_bytes(b"[" * 2000 + b"]" * 2000)
        self.assertFalse(
            actilca.verify_package(corrupt, manifest_sha256=digest(manifest))
        )
        self.assertTrue(actilca.verify_package(self.out, manifest_sha256=self.anchor))
