import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import actilca
from actilca._run_report import independent_report, numbers
from actilca.exchange import digest, encoded
from actilca.preview import _summary, preview
from actilca.provider import Stopped

WATER = Path(__file__).resolve().parents[1] / "examples/review/14-water"


class RunPackage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = WATER / "source.json"
        self.spec = WATER / "review.json"

    def test_review_bytes(self):
        out = self.root / "out"
        op = actilca.review_file(self.source, spec=self.spec, output_dir=out)
        self.assertEqual(op["status"], "reviewed")
        files = {k: (WATER / k).read_bytes() for k in ("source.json", "review.json")}
        self.assertEqual(
            independent_report(files),
            {"review/" + p.name: p.read_bytes() for p in out.iterdir()},
        )
        self.assertEqual(len(list(out.iterdir())), 7)
        self.assertEqual(actilca.verify_run(out)["status"], "invalid")

    def test_no_implicit_execution(self):
        for name in ("prepared.json", "failure.json"):
            run = self.root / name[:-5]
            run.mkdir()
            (run / ".actilca-run").touch()
            (run / name).write_text("{}")
            result = actilca.verify_run(run)
            self.assertEqual(result["status"], "invalid")
            self.assertFalse(result["native_executed"])
            self.assertIsNone(result["service_difference_kwh_per_m3"])

    def test_bad_parameter_or_missing(self):
        gone = self.root / "missing"
        self.assertEqual(actilca.verify_run(gone)["status"], "missing")
        for h in ["", 0, "_" * 64, "1" * 63]:
            self.assertEqual(
                actilca.verify_run(gone, expected_sha256=h)["status"], "invalid"
            )
        self.assertFalse(gone.exists())

    def test_parent_requires_both_arguments(self):
        for options in [
            {"parent_run": self.root},
            {"parent_sha256": "1" * 64},
            {"parent_run": self.root, "parent_sha256": "1" * 64, "prepare_only": True},
        ]:
            op = actilca.run_study(
                "absent", config="absent", output_dir=self.root / "never", **options
            )
            self.assertEqual(op["issues"][0]["code"], "invalid_parent_options")
            self.assertFalse(op["steps"])

    def test_unknown_format_or_invalid_bytes(self):
        (self.root / ".actilca-run").touch()
        (self.root / "native.json").write_text("{}")
        root = self.root / "run.json"
        root.write_bytes(
            encoded(
                {"schema_version": "actilca.run-manifest/90", "software_version": "new"}
            )
        )
        self.assertEqual(actilca.verify_run(self.root)["status"], "invalid")
        for bad in [b'{"a":1,"a":2}', b'{"a":NaN}', b"[]", b"{}", b"\xff"]:
            root.write_bytes(bad)
            self.assertEqual(actilca.verify_run(self.root)["status"], "io_error")

    def test_external_anchor_first(self):
        for name in ("run.json", "native.json", ".actilca-run"):
            (self.root / name).write_bytes(b"{}")
        result = actilca.verify_run(self.root, expected_sha256=digest(b"old"))
        self.assertEqual(result["root_match"], "mismatch")
        self.assertEqual(result["issues"][0]["code"], "external_root_mismatch")
        self.assertEqual(len(result["blocked_claims"]), 2)

    def test_guard_protects_import_review(self):
        for sentinel in [".actilca-run", "run.json", "share-manifest.json"]:
            p = self.root / sentinel
            p.touch()
            dest = self.root / "no"
            self.assertEqual(
                actilca.import_file(self.source, output_dir=dest)["status"], "io_error"
            )
            self.assertEqual(
                actilca.review_file(self.source, spec=self.spec, output_dir=dest)[
                    "status"
                ],
                "io_error",
            )
            self.assertFalse(dest.exists())
            p.unlink()

    @unittest.skipUnless(os.name == "posix", "special entries")
    def test_special_member(self):
        (self.root / "run.json").touch()
        trap = self.root / "trap"
        trap.symlink_to("missing")
        self.assertEqual(
            actilca.verify_run(self.root)["issues"][0]["code"],
            "linked_or_special_member",
        )
        trap.unlink()
        os.mkfifo(trap)
        self.assertEqual(
            actilca.verify_run(self.root)["issues"][0]["code"],
            "linked_or_special_member",
        )

    def test_preview_requires_permission(self):
        op = preview(
            self.root, expected_sha256="1" * 64, output_dir=self.root / "share"
        )
        self.assertEqual(op["status"], "missing")
        self.assertFalse(list(self.root.iterdir()))

    def test_preview_omission(self):
        invalid = {
            "local_status": "not_comparable",
            "service_difference_kwh_per_m3": None,
            "batch_difference_kwh": "-0.2",
        }
        self.assertNotIn("-0.2", numbers(invalid))
        self.assertNotIn(b"0.2", _summary(invalid, "notice"))
        with self.assertRaises(Stopped):
            _summary(invalid, "synthetic")
        invalid.update(
            local_status="comparable", service_difference_kwh_per_m3="<script>"
        )
        with self.assertRaises(Stopped):
            _summary(invalid, "synthetic")

    def test_module_cli(self):
        args = [sys.executable, "-B", "-m", "actilca", "verify-run", str(self.root)]
        op = subprocess.run(args, check=False, capture_output=True)
        self.assertEqual(op.returncode, 2)
        self.assertEqual(json.loads(op.stdout)["status"], "invalid")
        op = subprocess.run(
            args + (["--expected-sha256", "0" * 64] * 2),
            check=False,
            capture_output=True,
        )
        self.assertEqual(op.returncode, 2)
        self.assertFalse(op.stdout)
