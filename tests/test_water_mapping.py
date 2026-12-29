"""Provider-free synthetic mapping, calculation, and consistency checks."""

import copy
import json
import unittest
from decimal import Decimal as D

from actilca import _water as water
from actilca._reconcile import DELTA, agreement, compare_pair
from actilca.exchange import digest, encoded
from actilca.records import Invalid


def make_case(cid, energy, volume):
    def quantity(value, unit):
        return {
            "value": value,
            "unit": unit,
            "evidence_class": "scenario",
            "source": "synthetic",
        }

    meter = {
        "activity_id": cid + "-meter",
        "direction": "input",
        "kind": "energy",
        "quantity": quantity(energy, "Wh"),
        "covers": ["treatment", "separation"],
    }
    attempt = {
        "attempt_id": cid,
        "activities": [meter],
        "required_metering_devices": list(meter["covers"]),
        "start_min": 0,
        "stop_min": 120,
        "post_treatment_end_min": 128,
        "samples": [],
    }
    sample = {
        **quantity(3, "mg/L"),
        "qualifier": "exact",
        "quality_control": "valid",
        "time_min": 130,
        "sample_id": cid + "-end",
    }
    return {
        **water.CONTEXT,
        "schema_version": "piezolca.treated-water-foreground/1",
        "run_id": cid,
        "mode": cid,
        "service": {
            **water.SERVICE,
            "criterion": quantity(3, "mg/L"),
            "observation_window_min": 130,
        },
        "water_batches": [{"water_batch_id": cid, "attempts": [attempt]}],
        "terminal_deliveries": [
            {
                "delivery_id": cid,
                "water_batch_id": cid,
                "terminal_attempt_id": cid,
                "sample": sample,
                "time_min": 130,
                "status": "delivered",
                "net_delivery": quantity(volume, "L"),
            }
        ],
    }


class WaterMapping(unittest.TestCase):
    def setUp(self):
        self.src = {"PC": make_case("PC", 700, 500), "PPC": make_case("PPC", 600, 600)}
        self.right = self.src["PPC"]
        self.end = self.right["terminal_deliveries"][0]
        self.attempt = self.right["water_batches"][0]["attempts"][0]
        self.refs = {"PC": "pc.json", "PPC": "ppc.json"}

    def calculate(self, variant="original"):
        audit, source, spec = water.transform(self.src, self.refs, variant)
        self.assertEqual(json.loads(spec)["input_sha256"], digest(source))
        self.assertEqual(len(audit["records"]), 4)
        return water.recompute(source, spec)

    def test_only_raw_values_decide(self):
        r = self.calculate()
        self.assertEqual((r["service"]["value"], r["batch"]["value"]), ("-0.4", "-0.1"))
        self.end["net_delivery"]["value"] = 300
        self.assertEqual(self.calculate()["service"]["value"], "0.6")

    def test_sealed_but_renamed_inputs(self):
        _, source, spec = water.transform(self.src, self.refs, "original")
        with self.assertRaises(Invalid):
            water.recompute(source + b" ", spec)
        with self.assertRaises(Invalid):
            water.recompute(source, encoded({**json.loads(spec), "provider": "other"}))

    def test_unknown_or_zero_is_not_a_denominator(self):
        for value, status in [(None, "insufficient_evidence"), (0, "not_comparable")]:
            self.end["net_delivery"]["value"] = value
            r = self.calculate()
            self.assertEqual(r["comparison"], status)
            self.assertIsNone(r["service"]["value"])
            self.assertEqual(r["intensities"]["PC"]["value"], "1.4")

    def test_terminal_pointer_and_sample_identity(self):
        s = self.end["sample"]
        self.attempt["samples"].append({**s, "time_min": 120})
        self.assertIsNone(self.calculate()["service"]["value"])
        self.attempt["samples"].clear()
        self.end.update(terminal_attempt_id="wrong")
        self.assertIsNone(self.calculate()["intensities"]["PPC"]["value"])

    def test_censored_sample(self):
        self.end["sample"].update(qualifier="below_loq", limit=2, value=None)
        audit, _, spec = water.transform(self.src, self.refs, "original")
        self.assertEqual(audit["status"], "restricted")
        self.assertEqual(json.loads(spec)["cases"]["PPC"]["sample_limit_mg_L"], "2")
        self.assertIsNone(self.calculate()["service"]["value"])

    def test_incomplete_metering(self):
        self.attempt["activities"][0]["covers"].remove("separation")
        r = self.calculate()
        self.assertIsNone(r["batch"]["value"])
        self.assertIsNone(r["service"]["value"])

    def test_both_unknown_and_known_conflict(self):
        for x in self.src.values():
            x.pop("influent_stock_id")
        self.assertEqual(self.calculate()["comparison"], "insufficient_evidence")
        self.right["preparation_batch_id"] = "other"
        r = self.calculate()
        self.assertEqual(r["comparison"], "not_comparable")
        self.assertTrue(
            {"unknown:water_stock", "conflict:preparation_batch"} <= set(r["reasons"])
        )

    def test_retries_and_unsupported_material_are_all_listed(self):
        self.right["water_batches"][0]["attempts"].append(copy.deepcopy(self.attempt))
        self.attempt["activities"].append(
            {"kind": "material", "quantity": {"value": 9, "unit": "g"}}
        )
        audit, data, spec = water.transform(self.src, self.refs, "original")
        self.assertIsNone(data)
        self.assertIsNone(spec)
        detail = audit["coverage"]["PPC"]
        self.assertEqual(len(detail["activities"]), 3)
        self.assertIn("unsupported_activity", {e["reason"] for e in detail["unmapped"]})

    def test_threshold_conflict_is_not_a_result(self):
        self.right["service"]["criterion"]["value"] = D("3.1")
        r = self.calculate("criterion")
        self.assertEqual(r["comparison"], "not_comparable")
        self.assertIsNone(r["service"]["value"])
        self.assertEqual(r["batch"]["value"], "-0.1")  # Internal diagnosis only.
        pair = {
            "evidence_scope": None,
            DELTA: None,
            "status": "not_comparable",
            "measured_savings_claim_permitted": False,
            "environmental_ranking_permitted": False,
            "issues": [
                {
                    "field": "criterion_mg_per_l",
                    "status": "mismatch",
                    "pc": "3",
                    "ppc": "31/10",
                }
            ],
        }
        self.assertEqual(compare_pair(pair, "", r, {}), ([], {}))
        pair["issues"][0]["ppc"] = "3"
        self.assertTrue(compare_pair(pair, "", r, {})[0])

    def test_wrong_direction_and_permission(self):
        pair = {
            "status": "operating_difference_evaluated",
            "issues": [],
            "evidence_scope": "synthetic",
            "measured_savings_claim_permitted": False,
            "environmental_ranking_permitted": True,
            DELTA: D("0.4"),
        }
        conflicts, checks = compare_pair(pair, "", self.calculate(), {})
        self.assertEqual(conflicts[0]["pointer"], "/environmental_ranking_permitted")
        self.assertFalse(checks["/" + DELTA]["match"])

    def test_tolerance_and_near_zero_sign(self):
        for x, y, expected in [
            ("0.050000000000000044", "0.05", True),
            ("0.050000001", "0.05", False),
            ("0.000000000001", "0", True),
            ("0.0000000000011", "0.0000000000009", False),
        ]:
            self.assertEqual(
                agreement(D(x), y, "kWh/m3", signed=True)["match"], expected
            )
        for x in (D("Infinity"), D("NaN"), None, True, "1/0"):
            self.assertFalse(agreement(x, "1", "kWh/m3")["match"])
