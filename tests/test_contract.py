"""Acceptance cases for the installed distribution. Only the test side reads answers."""

import csv
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import actilca

EX = Path(__file__).resolve().parents[1] / "examples"


def fixture(name="generic"):
    return json.loads((EX / "valid" / (name + ".json")).read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Contract(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="批次 with spaces ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "样本.json"

    def inspect(self, obj):
        self.src.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        return actilca.inspect_file(self.src)

    def accept(self, obj, folder):
        self.assertEqual(self.inspect(obj)["status"], "valid")
        dest = self.root / folder
        self.assertEqual(
            actilca.import_file(self.src, output_dir=dest)["status"], "imported"
        )
        return json.loads((dest / "records.json").read_bytes())["records"]

    def test_B13_B17_no_unstructured_failures(self):
        text = json.dumps(fixture())
        for token in [
            "9" * 5000,
            "1.2e9999",
            "true",
            "NaN",
            "-Infinity",
            '"9e3"',
            '"-"',
            '"1,000"',
        ]:
            with self.subTest(token=token[:10]):
                self.src.write_text(text.replace('"9500"', token), encoding="utf-8")
                result = actilca.inspect_file(self.src)
                self.assertEqual(result["status"], "invalid")
                self.assertEqual(
                    result["issues"][0]["location"], {"pointer": "/records/3/value"}
                )
        for patch in [
            {"fu_value": "0"},
            {"value": "-1"},
            {"fu_value": 1},
            {"source_ref": None},
            {"limit": "5"},
            {"unit": "Wh"},
            {"value": "1" * 257},
        ]:
            obj = fixture("water")
            obj["records"][1].update(patch)
            self.assertEqual(self.inspect(obj)["status"], "invalid", patch)
        obj = fixture("states")
        obj["records"][2]["limit"] = "0." + "8" * 254
        self.assertEqual(
            self.inspect(obj)["issues"][0]["location"]["pointer"], "/records/2/limit"
        )

    def test_B12_B13_csv_dialect(self):
        src = self.root / "study.csv"
        text = (EX / "valid/generic.csv").read_text(encoding="utf-8-sig")
        for bad in [
            text.replace(",", ";"),
            text.replace(",source_ref", ""),
            text.replace("generic/A/0", 'bad"quote'),
            text.replace("generic/A/0", '"a\nb"'),
            text.replace("source_ref", "unused"),
            text.replace(",source_ref", ",study_id"),
            text.replace("actilca.exchange/1", "actilca.exchange/2"),
            text.replace(",total,", ",", 1),
            "\n",
            text + "\n",
        ]:
            src.write_bytes(bad.encode())
            self.assertEqual(actilca.inspect_file(src)["status"], "invalid", bad[:50])
        rows = list(csv.reader(io.StringIO(text)))
        rows[1][-1] = '中文, "A"'
        for i, (end, encoding) in enumerate([("\n", "utf-8"), ("\r\n", "utf-8-sig")]):
            with src.open("w", newline="", encoding=encoding) as f:
                csv.writer(f, lineterminator=end).writerows(r[::-1] for r in rows)
            dest = self.root / str(i)
            self.assertEqual(
                actilca.import_file(src, output_dir=dest)["status"], "imported"
            )
            self.assertEqual(
                json.loads((dest / "records.json").read_bytes())["records"][0][
                    "source_ref"
                ],
                rows[1][-1],
            )
        self.assertEqual(
            (self.root / "0/records.json").read_bytes(),
            (self.root / "1/records.json").read_bytes(),
        )

    def test_B14_B27_identity_and_binding(self):
        obj = fixture()
        obj["records"].reverse()
        self.assertEqual(self.inspect(obj)["counts"]["cases"], 2)
        for row in obj["records"]:
            row["study_id"] = "other"
        self.assertEqual(self.inspect(obj)["status"], "valid")
        obj["records"][0]["study_id"] = "GEN"
        self.assertEqual(self.inspect(obj)["status"], "invalid")
        for field, value in [
            ("fu_value", "2"),
            ("boundary_id", "other"),
            ("service_id", "other"),
            ("fu_unit", "item"),
        ]:
            obj = fixture()
            obj["records"][1][field] = value
            self.assertEqual(
                self.inspect(obj)["issues"][0]["location"]["pointer"],
                f"/records/1/{field}",
            )
        for patch in [
            {"parent_id": "p1"},
            {"parent_id": "p2"},
            {"method_version": "2"},
            {"basis": "per_batch"},
        ]:
            obj = fixture()
            obj["records"][1].update(patch)
            self.assertEqual(self.inspect(obj)["status"], "invalid")
        obj = fixture()
        obj["records"][3]["record_id"] = "other"
        obj["records"][1]["parent_id"] = "other"
        self.assertEqual(self.inspect(obj)["issues"][0]["code"], "missing_parent")
        result = actilca.inspect_file(EX / "invalid/duplicate.csv")
        self.assertEqual(result["issues"][0]["previous"]["csv_line"], 5)

    def test_B18_B19_B22_B23_ancestry(self):
        obj = fixture()
        first = self.inspect(obj)
        self.assertEqual(list(self.root.iterdir()), [self.src])
        self.assertEqual(sha(self.src), first["input_sha256"])
        obj["records"][3]["value"] = "5000.0"
        self.src.write_bytes(json.dumps(obj).encode())
        dest = self.root / "new"
        report = actilca.import_file(self.src, output_dir=dest)
        self.assertEqual(report["input_sha256"], sha(self.src))
        self.assertNotEqual(report["input_sha256"], first["input_sha256"])
        receipt = json.loads((dest / "receipt.json").read_bytes())
        self.assertNotIn(str(self.root), json.dumps(receipt, ensure_ascii=False))
        self.assertEqual(receipt["trace"][3]["locator"]["pointer"], "/records/3/value")
        self.assertEqual(receipt["trace"][3]["raw"]["value"], "5000.0")
        self.assertEqual(receipt["trace"][3]["normalized"]["value"], "5")
        self.assertEqual(
            set(report["artifacts"]), {"receipt.json", "records.json", "records.csv"}
        )
        self.assertTrue(all(sha(dest / f) == h for f, h in report["artifacts"].items()))
        self.assertEqual(
            actilca.import_file(self.src, output_dir=dest)["status"], "io_error"
        )
        self.assertTrue(all(sha(dest / f) == h for f, h in report["artifacts"].items()))
        self.assertEqual(
            actilca.import_file(self.src, output_dir=self.src)["status"], "io_error"
        )
        self.assertEqual(sha(self.src), report["input_sha256"])
        self.accept(fixture(), "other")
        other = self.root / "other/records.csv"
        self.assertNotEqual(receipt["artifacts"]["records.csv"], sha(other))
        single = self.root / "single.csv"
        single.write_bytes(other.read_bytes())
        self.assertEqual(
            actilca.import_file(single, output_dir=self.root / "copy")["status"],
            "imported",
        )
        new = json.loads((self.root / "copy/receipt.json").read_bytes())
        self.assertEqual(new["input_sha256"], sha(single))
        self.assertEqual(new["trace"][3]["locator"], {"csv_line": 5, "column": "value"})
        self.assertEqual(new["trace"][3]["raw"]["value"], "9.5")
        del obj["records"][3]["source_ref"]
        self.assertEqual(self.inspect(obj)["status"], "invalid")

    def test_B22_interrupt_and_retry(self):
        # Stop inside the actual staging write, before a destination can be published.
        src = EX / "valid/generic.csv"
        dest = self.root / "retry"
        code = """import actilca,sys
def interrupt(event,args):
    if event=='open' and str(args[0]).endswith('records.json'):
        raise KeyboardInterrupt()
sys.addaudithook(interrupt)
from actilca.cli import main
sys.exit(main())
"""
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                code,
                "import",
                str(src),
                "--output-dir",
                str(dest),
            ],
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 130, result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(
            actilca.import_file(src, output_dir=dest)["status"], "imported"
        )

    def test_B24_B25_XB01_XB02(self):
        for case, value, state in [
            ("base", "800", "exact"),
            ("zero", "0", "exact"),
            ("unknown", None, "missing"),
        ]:
            obj = fixture("water")
            obj["records"][3].update(value=value, state=state)
            rows = self.accept(obj, case)
            self.assertEqual(
                [r["value"] for r in rows],
                ["1.2", "1", "1", ("0.8" if case == "base" else value)],
            )
            self.assertTrue(
                all(
                    r["fu_value"] == "1"
                    and r["basis"] == "per_batch"
                    and r["evidence"] == "scenario"
                    for r in rows
                )
            )
            self.assertEqual(rows[3]["state"], state)

    def test_XB03_to_XB08(self):
        for fu, values in [("5", ["17", "19"]), ("1", ["3.4", "3.8"])]:
            obj = fixture()
            obj["records"] = obj["records"][::3]
            for row, value in zip(obj["records"], values, strict=True):
                row.update(value=value, unit="kg CO2e", fu_value=fu, fu_unit="item")
            result = self.accept(obj, "material" + fu)
            self.assertEqual([r["value"] for r in result], values)
            self.assertTrue(
                all(r["fu_value"] == fu and r["evidence"] == "scenario" for r in result)
            )
        for patch in [{"fu_unit": "cycle"}, {"lifetime": "5"}]:
            sample = fixture()
            sample["records"][0].update(patch)
            self.assertEqual(self.inspect(sample)["status"], "invalid")
        obj = fixture()
        obj["records"] = obj["records"][:1]
        obj["records"][0].update(value="8000", unit="g CO2e", evidence="reported")
        row = self.accept(obj, "chemical")[0]
        self.assertEqual(
            (row["value"], row["fu_value"], row["fu_unit"], row["method_id"]),
            ("8", "1", "kg", "synthetic-method"),
        )
        old = json.loads((self.root / "chemical/receipt.json").read_bytes())
        self.assertEqual(old["trace"][0]["raw"]["value"], "8000")
        obj = fixture()
        obj["records"][1].update(value="8", unit="kg", source_ref="solvent")
        self.assertEqual(self.inspect(obj)["issues"][0]["code"], "unit_incompatible")
        obj = fixture("water")
        obj["records"] = obj["records"][:1]
        obj["records"][0].update(metric_id="solvent_mass", unit="kg", value="8")
        self.assertEqual(self.inspect(obj)["issues"][0]["code"], "unsupported_metric")
        obj["records"][0].update(
            metric_id="operating_electricity", unit="Wh", value="100"
        )
        self.assertEqual(self.accept(obj, "device")[0]["value"], "0.1")
        trace = json.loads((self.root / "device/receipt.json").read_bytes())["trace"][0]
        self.assertEqual(
            (trace["raw"]["value"], trace["evidence"]), ("100", "scenario")
        )
        obj["records"][0].update(unit="W", value="200")
        self.assertEqual(self.inspect(obj)["issues"][0]["code"], "unit_incompatible")
        src = self.root / "power.csv"
        src.write_bytes(b"time,power\r\n0,0\r\n1,200\r\n")
        self.assertEqual(
            actilca.inspect_file(src)["issues"][0]["code"], "invalid_header"
        )
