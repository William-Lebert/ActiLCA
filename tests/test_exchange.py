import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import actilca

FIX = Path(__file__).resolve().parents[1] / "examples"
EXPECTED = json.loads((FIX / "reference/expected.json").read_bytes())


class ExchangeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="科研 data ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_equivalence_and_receipts(self):
        for name, spec in EXPECTED["valid"].items():
            records = []
            for ext in ("csv", "json"):
                src = FIX / "valid" / f"{name}.{ext}"
                dest = self.root / src.name
                info = actilca.inspect_file(src)
                self.assertEqual(info["status"], "valid", info)
                self.assertEqual(info["counts"]["records"], spec["count"])
                self.assertEqual(
                    actilca.import_file(src, output_dir=dest)["status"], "imported"
                )
                data = json.loads((dest / "records.json").read_bytes())["records"]
                records.append(data)
                self.assertEqual([r["value"] for r in data], spec["values"])
                for field in ("limit", "state"):
                    if field in spec:
                        self.assertEqual([r[field] for r in data], spec[field])
                receipt = json.loads((dest / "receipt.json").read_bytes())
                self.assertEqual(
                    receipt["input_sha256"],
                    hashlib.sha256(src.read_bytes()).hexdigest(),
                )
                for f, digest in receipt["artifacts"].items():
                    output = dest / f
                    self.assertEqual(
                        digest, hashlib.sha256(output.read_bytes()).hexdigest()
                    )
                    out = self.root / (dest.name + f)
                    second = actilca.import_file(output, output_dir=out)
                    self.assertEqual(second["counts"]["conversions"], 0)
                    self.assertEqual(
                        (out / "records.json").read_bytes(),
                        (dest / "records.json").read_bytes(),
                    )
                if name == "generic":
                    self.assertEqual(info["counts"]["conversions"], 3)
                    self.assertEqual(receipt["trace"][3]["raw"]["value"], "9500")
                    self.assertEqual(receipt["trace"][3]["normalized"]["value"], "9.5")
            self.assertEqual(*records)

    def test_fault_locations(self):
        for item in EXPECTED["invalid"]:
            src = FIX / item["file"]
            out = self.root / "never"
            for result in (
                actilca.inspect_file(src),
                actilca.import_file(src, output_dir=out),
            ):
                self.assertEqual(result["status"], "invalid", (src, result))
                issue = result["issues"][0]
                self.assertEqual(issue["code"], item["code"], src)
                self.assertEqual(issue["location"], item["location"], src)
                self.assertFalse(out.exists())

    def test_collision(self):
        src = FIX / "valid/generic.csv"
        self.assertEqual(
            actilca.import_file(src, output_dir=self.root)["status"], "io_error"
        )
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(actilca.inspect_file(self.root / "none")["status"], "io_error")

    def test_exact_long_decimal(self):
        text = (FIX / "valid/generic.json").read_text()
        src = self.root / "x.json"
        n = "1234567890" * 8
        src.write_text(text.replace('"9500"', '"9500.' + n + '"'))
        out = self.root / "long"
        self.assertEqual(actilca.import_file(src, output_dir=out)["status"], "imported")
        self.assertEqual(
            json.loads((out / "records.json").read_bytes())["records"][3]["value"],
            "9.500" + n[:-1],
        )

    def test_reject_unknown_and_duplicate(self):
        text = (FIX / "valid/generic.json").read_text()
        src = self.root / "x.json"
        for s in [
            text.replace('"records":', '"records":[], "records":'),
            text.replace('"9500"', "9500"),
            text.replace('"9500"', '"1e3"'),
            text.replace('"9500"', "NaN"),
            text.replace('"9500"', '"' + ("9" * 400) + '"'),
            text.replace('"9500"', '""'),
            text.replace('"records":', '"extra":1,"records":'),
        ]:
            src.write_text(s)
            self.assertEqual(actilca.inspect_file(src)["status"], "invalid")

    def test_csv_shape(self):
        text = (FIX / "valid/water.csv").read_text(encoding="utf-8-sig")
        src = self.root / "data.csv"
        for bad in [
            text.replace("metric_id", "study_id"),
            text.replace("Wh,", "W,"),
            text.replace("1200", "-1"),
            text.replace("1200", '"12\n00"'),
            text + ",\n",
            "",
        ]:
            src.write_text(bad)
            self.assertEqual(actilca.inspect_file(src)["status"], "invalid")
        with src.open("w", newline="") as f:
            csv.writer(f).writerows(row[::-1] for row in csv.reader(text.splitlines()))
        self.assertEqual(actilca.inspect_file(src)["status"], "valid")

    def test_cli(self):
        cmd = [sys.executable, "-I", "-m", "actilca"]
        for name, rc in [
            ("valid/water.csv", 0),
            ("invalid/wrong-unit.csv", 2),
            ("missing.json", 1),
        ]:
            p = subprocess.run(
                cmd + ["inspect", str(FIX / name)],
                cwd=self.root,
                capture_output=True,
                check=False,
            )
            self.assertEqual(p.returncode, rc, p.stderr)
            self.assertEqual(json.loads(p.stdout), actilca.inspect_file(FIX / name))

    def test_domain_boundaries(self):
        for i, (base, fields, value) in enumerate(
            [
                ("water", {"value": "0"}, "0"),
                ("water", {"value": None, "state": "missing"}, None),
                ("generic", {"fu_unit": "item", "fu_value": "5", "value": "17"}, "17"),
                ("generic", {"fu_unit": "item", "fu_value": "5", "value": "19"}, "19"),
                (
                    "generic",
                    {"fu_unit": "item", "fu_value": "1", "value": "3.4"},
                    "3.4",
                ),
                (
                    "generic",
                    {"fu_unit": "item", "fu_value": "1", "value": "3.8"},
                    "3.8",
                ),
                ("generic", {"unit": "g CO2e", "value": "8000"}, "8"),
                ("water", {"value": "100"}, "0.1"),
            ]
        ):
            obj = json.loads((FIX / "valid" / f"{base}.json").read_bytes())
            row = obj["records"][1 if i < 2 else 0]
            row.update(fields)
            obj["records"] = [row]
            src = self.root / "x.json"
            dest = self.root / str(i)
            src.write_text(json.dumps(obj))
            self.assertEqual(
                actilca.import_file(src, output_dir=dest)["status"], "imported"
            )
            record = json.loads((dest / "records.json").read_bytes())["records"][0]
            self.assertEqual(record["value"], value)
            self.assertEqual(record["fu_value"], row["fu_value"])
            self.assertEqual(record["evidence"], "scenario")
        for patch in [
            {"fu_unit": "cycle"},
            {"lifetime": "5"},
            {"unit": "kg"},
            {"metric_id": "solvent_mass"},
            {"unit": "W"},
            {"time": "1", "power": "200"},
        ]:
            src.write_text(json.dumps(dict(obj, records=[dict(row, **patch)])))
            self.assertEqual(actilca.inspect_file(src)["status"], "invalid")

    def test_partial_write_then_retry(self):
        from unittest.mock import patch

        real = Path.write_bytes
        dest = self.root / "attempt"
        src = FIX / "valid/states.csv"

        def write(path, data):
            if path.name == "records.json":
                raise OSError("injected interruption")
            return real(path, data)

        with patch.object(Path, "write_bytes", write):
            self.assertEqual(
                actilca.import_file(src, output_dir=dest)["status"], "io_error"
            )
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(
            actilca.import_file(src, output_dir=dest)["status"], "imported"
        )
