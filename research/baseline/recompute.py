"""R0 exact reference arithmetic for the frozen synthetic cases. No policy training."""

import argparse
import csv
import json
import math
from fractions import Fraction as Q
from pathlib import Path


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def load(path):
    return json.loads(path.read_bytes(), parse_float=Q)


def decide(policy, first_slot, history):
    if first_slot:
        return policy in ("D1", "D12", "N", "L")
    return (
        policy in ("D2", "D12")
        or (policy == "N" and history == "near")
        or (policy == "L" and history == "far")
    )


def reached(spec, kind, minute):
    if spec["case"] == "C0":
        return minute >= spec["threshold_time_min_by_state"][kind]
    rate = spec["nominal_k_min_inv"] * spec["rate_multipliers"][kind]
    return spec["initial_mg_L"] * math.exp(-rate * minute) <= spec["criterion_mg_L"]


def simulate(spec, policy, branch):
    state = branch["state"]
    t = spec["deadline_min"]
    signals = ["-", "-"]
    for i, minute in enumerate(spec["observation_slots_min"]):
        if not decide(policy, i == 0, signals[0]):
            continue
        if reached(spec, state, minute):
            signals[i] = "pass"
            t = minute
            break
        signals[i] = branch["first_if_queried"] if i == 0 else "unmet"
        if signals[i] not in spec["signal_sets"][i] or signals[i] == "pass":
            raise ValueError("Invalid signal")
    if not reached(spec, state, t):
        raise ValueError("Frozen service requirement violated")
    tests = 2 - signals.count("-")
    processing = Q(spec["processing_input_W"] * t, 60)
    total = processing + tests * spec["observation_Wh"]
    climate = (
        total * spec["electricity_gCO2e_kWh"] / 1000
        + tests * spec["observation_non_electric_gCO2e"]
    )
    return {
        "case": spec["case"],
        "policy": policy,
        "branch_id": branch["branch_id"],
        "weight_in_20": int(branch["weight_in_20"]),
        "first_visible": signals[0],
        "second_visible": signals[1],
        "stop_min": t,
        "observations": tests,
        "process_Wh": processing,
        "all_Wh": total,
        "climate_gCO2e": climate,
        "net_mL": spec["initial_mL"],
    }


def aggregate(spec, rows):
    def total(field):
        return sum(row[field] * row["weight_in_20"] for row in rows)

    def stops(t):
        return sum(row["weight_in_20"] for row in rows if row["stop_min"] == t)

    t1, t2 = spec["observation_slots_min"]
    count = sum(row["weight_in_20"] for row in rows)
    if count != 20:
        raise ValueError("Branch weight mismatch")
    result = {
        "case": spec["case"],
        "policy": rows[0]["policy"],
        "stops_1": stops(t1),
        "stops_2": stops(t2),
        "stops_deadline": stops(spec["deadline_min"]),
        "total_observations_in_20": total("observations"),
        "mean_time_min": Q(total("stop_min"), count),
    }
    for key in ("process_Wh", "all_Wh", "climate_gCO2e"):
        result[key] = total(key) / count
    result["kWh_m3"] = total("all_Wh") * 1000 / total("net_mL")
    result["kgCO2e_m3"] = total("climate_gCO2e") * 1000 / total("net_mL")
    return result


def scan(spec, summaries):
    result = []
    for i in range(161):
        q = Q(i, 10)
        costs = {
            s["policy"]: s["process_Wh"] * spec["electricity_gCO2e_kWh"] / 1000
            + q * s["total_observations_in_20"] / 20
            for s in summaries
        }
        best = min(costs.values())
        fixed = min(costs[k] for k in ("F150", "D1", "D2", "D12"))
        result.append(
            {
                "q_gCO2e": q,
                "optimal_set": "|".join(k for k, v in costs.items() if v == best),
                "optimum_gCO2e_per_batch": best,
                "gain_gCO2e_per_batch": fixed - best,
                "scope": "formula_only" if q < 1 else "scenario",
            }
        )
    return result


def compute(inputs):
    branches = read_csv(inputs / "branches.csv")
    paths, summaries = [], []
    tc = load(inputs / "branching-biocl-tc.json")
    for spec in (tc, load(inputs / "branching.json")):
        for policy in ("F" + str(spec["deadline_min"]), "D1", "D2", "D12", "N", "L"):
            rows = [simulate(spec, policy, b) for b in branches]
            paths.extend(rows)
            summaries.append(aggregate(spec, rows))
    return {
        "branches-expected.csv": paths,
        "expected.csv": summaries,
        "q-scan.csv": scan(tc, summaries[:6]),
    }


def check(data, reference):
    for name, rows in data.items():
        keys = {
            "branches-expected.csv": ("case", "policy", "branch_id"),
            "expected.csv": ("case", "policy"),
            "q-scan.csv": ("q_gCO2e",),
        }[name]

        def index(values, keys=keys):
            return {
                tuple(Q(r[c]) if c == "q_gCO2e" else r[c] for c in keys): r
                for r in values
            }

        expected = read_csv(reference / name)
        left, right = index(rows), index(expected)
        if (
            len(left) != len(rows)
            or len(right) != len(expected)
            or left.keys() != right.keys()
        ):
            raise ValueError(f"{name} missing, duplicate or unexpected keys")
        for key, row in left.items():
            target = right[key]
            if target.keys() != row.keys():
                raise ValueError(f"{name} field mismatch")
            for col, value in row.items():
                other = target[col] if isinstance(value, str) else Q(target[col])
                if value != other:
                    raise ValueError(f"{name} {key} {col}: {value} vs {other}")
        print(f"{name} {len(rows)} matched")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    base = Path(__file__).resolve().parent
    data = compute(base / "inputs")
    args.out.mkdir()
    for name, rows in data.items():
        with (
            args.out / name.replace("-expected", "").replace("expected", "summaries")
        ).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    if args.compare:
        check(data, base / "expected")
