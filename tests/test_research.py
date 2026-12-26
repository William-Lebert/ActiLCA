import importlib.util
import shutil
import tempfile
import unittest
from fractions import Fraction as Q
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "research/baseline"
spec = importlib.util.spec_from_file_location("recompute", ROOT / "recompute.py")
model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model)


class ReferenceTest(unittest.TestCase):
    def test_frozen(self):
        data = model.compute(ROOT / "inputs")
        self.assertEqual([len(rows) for rows in data.values()], [60, 12, 161])
        model.check(data, ROOT / "expected")

    def test_blind_and_mutated(self):
        with tempfile.TemporaryDirectory() as d:
            blind = Path(d) / "inputs"
            shutil.copytree(ROOT / "inputs", blind)
            data = model.compute(blind)
            expected = Path(d) / "oracle"
            shutil.copytree(ROOT / "expected", expected)
            dest = expected / "expected.csv"
            dest.write_text(
                dest.read_text(encoding="utf-8-sig").replace("1430", "1431")
            )
            self.assertEqual(model.compute(blind), data)
            with self.assertRaisesRegex(ValueError, "kgCO2e_m3"):
                model.check(data, expected)

    def test_single_loss(self):
        b = model.load(ROOT / "inputs/volume-loss.json")
        t = b["observation_slots_min"][0]
        energy = Q(0)
        for state, prior in b["state_prior"].items():
            c = b["initial_mg_L"] * 2 ** (-t / b["half_life_min"][state])
            minutes = t if c <= b["criterion_mg_L"] else b["deadline_min"]
            energy += Q(prior) * (
                Q(minutes * b["processing_input_W"], 60) + b["observation_Wh"]
            )
        volume = b["initial_mL"] * (1 - Q(b["loss_fraction_per_observation"][2]))
        self.assertEqual((energy, volume), (74, Q(475, 2)))
        self.assertEqual(energy * 1000 / volume, Q(5920, 19))
