"""Protocol and rejection tests without the optional local provider."""

import copy
import sys
import tempfile
import unittest
from pathlib import Path

from actilca import _native as native
from actilca import provider
from actilca._process import capture
from actilca.provider import Stopped


class Protocol(unittest.TestCase):
    def setUp(self):
        self.pair = {"id": "second", "pc": "control", "ppc": "b"}
        self.batch = {
            "cases": [{"id": key, "sha256": key * 3} for key in ["b", "control", "a"]],
            "pairs": [self.pair, dict(self.pair, id="first", ppc="a")],
        }

    def test_D12_confirm_case_order_counts_and_types(self):
        expected = {
            "manifest_sha256": "m",
            "schema_version": "piezolca.foreground-batch-preflight/1",
            "cases": [
                {"id": c["id"], "status": "pass", "input_sha256": c["sha256"]}
                for c in self.batch["cases"]
            ],
            "case_count": 3,
            "failure_count": 0,
        }
        native.preflight(expected, self.batch, "m")
        for key, value in [
            ("failure_count", False),
            ("case_count", 3.0),
            ("case_count", 2),
            ("manifest_sha256", "other"),
            ("cases", expected["cases"][::-1]),
        ]:
            with self.assertRaises(Stopped):
                native.preflight(dict(expected, **{key: value}), self.batch, "m")
        for key in ("id", "input_sha256", "status"):
            bad = copy.deepcopy(expected)
            bad["cases"][1][key] = "different"
            with self.assertRaises(Stopped):
                native.preflight(bad, self.batch, "m")

    def test_D13_D15_process_preserves_failure_streams(self):
        with tempfile.TemporaryDirectory() as temp:
            for rc, text in [(1, ""), (2, '{"failure_count":1}')]:
                step = {}
                cwd = Path(temp) / str(rc)
                raw = capture(
                    [
                        sys.executable,
                        "-I",
                        "-c",
                        "import sys;sys.stderr.write('problem');sys.stdout.write(sys.argv[1]);sys.exit(int(sys.argv[2]))",
                        text,
                        str(rc),
                    ],
                    cwd,
                    10,
                    step,
                )
                self.assertEqual(step["exit_code"], rc)
                self.assertEqual(raw, text.encode())
                self.assertEqual((cwd / "stderr.bin").read_bytes(), b"problem")

    def test_D15_wrong_result_dialect_or_partial_failure(self):
        wanted = {
            "schema_version": "piezolca.foreground-batch-result/2",
            "manifest_sha256": "m",
            "lcia_status": "NOT_RUN",
            "failure_count": 0,
            "cases": [{}, {}, {}],
            "comparability": {},
        }
        for change in (
            {"schema_version": "piezolca.foreground-batch-result/1"},
            {"cases": []},
            {"failure_count": 1},
            {"lcia_status": "complete"},
            {"failure_count": False},
            {"case_count": 3},
            {"manifest_sha256": "other"},
        ):
            with self.assertRaises(Stopped):
                native.summary({**wanted, **change}, None, None, self.batch, "m")

    def test_D16_qualified_receipt(self):
        reply = {"status": "hashes_match", "verified_files": 5}
        self.assertTrue(native.verified(reply))
        for value in (False, 5.0, 4, "5"):
            self.assertFalse(native.verified(dict(reply, verified_files=value)))
        self.assertFalse(native.verified(dict(reply, status="review_required")))

    def test_D17_full_evidence_and_strict_equivalence(self):
        result = {"manifest_sha256": "m", "cases": [{"id": "a", "permission": False}]}
        outer = {
            "manifest_sha256": "m",
            "case_count": 1,
            "failure_count": 0,
            "status": "complete",
        }
        native.evidence(dict(outer, summary=result), result)
        for change in (
            {},
            {"summary": {}},
            {"summary": dict(result, cases=[{"id": "a", "permission": 0}])},
            {"summary": result, "case_count": True},
            {"summary": result, "status": "complete_with_failures"},
        ):
            with self.assertRaises(Stopped):
                native.evidence({**outer, **change}, result)

    def test_D19_unique_id_and_explicit_shared_control(self):
        for order in (self.batch["pairs"], self.batch["pairs"][::-1]):
            for pair in order:
                self.assertEqual(
                    native.select(dict(self.batch, pairs=order), pair["id"]), pair
                )
        for target in ("unknown", None, []):
            with self.assertRaises(Stopped):
                native.select(self.batch, target)
        for changes in (
            {"pc": None},
            {"pc": "b"},
            {"ppc": "missing"},
            {"id": "first"},
            {"ppc": "a"},
        ):
            with self.assertRaises(Stopped):
                native.select(
                    dict(
                        self.batch,
                        pairs=[dict(self.pair, **changes), self.batch["pairs"][1]],
                    ),
                    "first",
                )
        with self.assertRaises(Stopped):
            native.select(
                dict(self.batch, cases=[*self.batch["cases"], {"id": "A"}]), "second"
            )

    def test_D19_wrong_direction_or_relaxed_permissions(self):
        route = {
            "context": {},
            "functional_unit": {},
            "operating_metering_status": "complete",
            "qualifying_water_m3": 1.0,
            "operating_electricity_kwh": 1.0,
            "operating_electricity_kwh_per_m3": 1.0,
        }
        rows = {
            key: {"route": dict(route, run_id=key, mode=mode)}
            for key, mode in [("control", "PC"), ("b", "PPC")]
        }
        result = dict(
            self.pair,
            status="operating_difference_evaluated",
            issues=[],
            evidence_scope="synthetic",
            measured_savings_claim_permitted=False,
            environmental_ranking_permitted=False,
            ppc_minus_pc_kwh_per_m3=0.0,
        )
        native.check_pair(self.pair, result, rows)
        for key, value in (
            ("pc", "b"),
            ("evidence_scope", "observed"),
            ("measured_savings_claim_permitted", True),
            ("environmental_ranking_permitted", 0),
            ("status", "not_comparable"),
            (native.DIFFERENCE, False),
            (native.DIFFERENCE, float("nan")),
        ):
            with self.assertRaises(Stopped):
                native.check_pair(self.pair, dict(result, **{key: value}), rows)
        for key, value in (
            ("mode", "PC"),
            ("run_id", "control"),
            ("context", {"threshold": 3.1}),
        ):
            bad = copy.deepcopy(rows)
            bad["b"]["route"][key] = value
            with self.assertRaises(Stopped):
                native.check_pair(self.pair, result, bad)
        blocked = dict(
            result,
            status="not_comparable",
            issues=[{"field": "mode"}],
            evidence_scope=None,
            ppc_minus_pc_kwh_per_m3=None,
        )
        native.check_pair(self.pair, blocked, rows)
        self.assertFalse(provider.receipt("run")["native_executed"])
