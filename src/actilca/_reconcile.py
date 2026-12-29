"""Reconcile a sealed local water calculation with the verified provider files."""

import json
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from ._water import (
    ATTEMPT,
    BATCH,
    CONTEXT,
    SERVICE,
    numeric,
    recompute,
    transform,
)
from .analysis import number
from .exchange import digest
from .provider import Stopped
from .records import unique

ABS = Fraction(1, 10**12)
REL = Fraction(1, 10**9)
DELTA = "ppc_minus_pc_kwh_per_m3"


def direction(value):
    return 1 if value > ABS else -1 if value < -ABS else 0


def agreement(native, exact, unit, *, signed=False):
    """Compare without display rounding. A direction decision is a separate check."""
    x = numeric(native)
    row = {"original": str(native), "local": exact, "unit": unit, "match": False}
    if x is None or exact is None:
        return row
    y = Fraction(exact)
    error = abs(x - y)
    limit = max(ABS, REL * max(abs(x), abs(y)))
    row.update(error=number(error), limit=number(limit), match=error <= limit)
    if signed:
        row.update(native_direction=direction(x), local_direction=direction(y))
        row["match"] &= direction(x) == direction(y)
    return row


def equal(left, right):
    if isinstance(right, dict):
        return (
            isinstance(left, dict)
            and left.keys() == right.keys()
            and all(equal(left[k], v) for k, v in right.items())
        )
    if isinstance(right, list):
        return (
            isinstance(left, list)
            and len(left) == len(right)
            and all(equal(a, b) for a, b in zip(left, right))
        )
    if type(right) in (Fraction, Decimal, int):
        return numeric(left) == right
    return type(left) is type(right) and left == right


def compare_case(src, fg, route, case_index, cid, facts, intensity):
    """Check physical inputs and terminal lineage independently of the ratio."""
    mismatches = []
    checks = {}
    prefix = "summary.json#/cases/" + str(case_index) + "/route"
    file = cid + "/foreground-report.json#"

    def check(origin, base, fields):
        for k, want in fields.items():
            if k not in origin or not equal(origin[k], want):
                mismatches.append(
                    {
                        "pointer": base + "/" + k,
                        "original": origin.get(k),
                        "expected": want,
                        "absent": k not in origin,
                    }
                )

    def ratio(origin, base, key):
        checks[base + "/" + key] = agreement(origin.get(key), intensity, "kWh/m3")

    b, d = src["water_batches"][0], src["terminal_deliveries"][0]
    a = b["attempts"][0]
    meter = a["activities"][0]
    reading = d["sample"]
    e = Fraction(facts["recorded_kwh"])
    volume = Fraction(facts["qualified_m3"])
    service = src["service"]
    context = {k: service[k] for k in SERVICE}
    context.update({k: src[k] for k in CONTEXT})
    context.update(
        criterion_mg_per_l=str(Fraction(service["criterion"]["value"])),
        observation_window_min=service["observation_window_min"],
    )
    common = {
        "mode": src["mode"],
        "run_id": src["run_id"],
        "qualifying_water_m3": volume,
        "functional_unit": {"kind": service["kind"], "value": 1, "unit": "m3"},
        "normalization_unavailable_reason": None,
    }
    check(
        route,
        prefix,
        dict(
            **common,
            context=context,
            operating_metering_status="complete",
            operating_electricity_kwh=e,
            preparation_electricity_kwh_per_m3=None,
            water_batches=[
                {
                    "water_batch_id": b["water_batch_id"],
                    "qualifying_water_m3": volume,
                    "terminal_reason": "qualified_delivery",
                    "qualified_sample_elapsed_min": reading["time_min"]
                    - a["start_min"],
                    "qualified_sample_evidence_class": "scenario",
                    "actual_stops_min": [a["stop_min"]],
                }
            ],
        ),
    )
    check(
        fg,
        file,
        dict(
            **common,
            service=service,
            boundary=src["boundary"],
            preparation_batch_id=src["preparation_batch_id"],
            influent_stock_id=src["influent_stock_id"],
            lcia_status="NOT_RUN",
            known_qualifying_water_m3=volume,
            recorded_operating_electricity_kwh=e,
            operating_metering={
                "status": "complete",
                "attempts_without_device_scope": [],
                "known_electricity_kwh": e,
            },
        ),
    )
    ratio(route, prefix, "operating_electricity_kwh_per_m3")
    ratio(fg, file, "recorded_operating_electricity_kwh_per_m3")
    if (
        len(fg["water_batches"]) != 1
        or len(fg["water_batches"][0]["attempts"]) != 1
        or len(fg["functional_unit_flows"]) != 1
    ):
        mismatches.append(
            {"pointer": file, "reason": "unaccounted_batch_attempt_or_flow"}
        )
        return mismatches, checks
    batch = fg["water_batches"][0]
    check(
        batch,
        file + BATCH,
        {
            "water_batch_id": b["water_batch_id"],
            "initial_influent": b["initial_influent"],
        },
    )
    attempt = batch["attempts"][0]
    check(
        attempt,
        file + ATTEMPT,
        {
            **{
                k: a[k]
                for k in (
                    "attempt_id",
                    "previous_attempt_id",
                    "start_min",
                    "stop_min",
                    "post_treatment_end_min",
                )
            },
            "recorded_electricity_kwh": e,
            "metering": {
                "status": "complete",
                "required_devices": sorted(a["required_metering_devices"]),
                "devices_without_counted_reading": [],
                "overlaps": [],
                "counted_meter_ids": [meter["activity_id"]],
                "known_electricity_kwh": e,
            },
        },
    )
    terminal = batch["terminal"]
    tp = file + BATCH + "/terminal"
    check(
        terminal,
        tp,
        {
            "delivery_id": d["delivery_id"],
            "terminal_attempt_id": d["terminal_attempt_id"],
            "time_min": d["time_min"],
            "status": "delivered",
            "net_delivery": d["net_delivery"],
            "net_delivery_m3": volume,
            "qualifying_water_m3": volume,
            "reason": "qualified_delivery",
        },
    )
    check(
        terminal["sample"],
        tp + "/sample",
        {
            "observation": reading,
            "time_min": reading["time_min"],
            "status": "meets_declared_criterion",
        },
    )
    flow = fg["functional_unit_flows"][0]
    fp = file + "/functional_unit_flows/0"
    check(
        flow,
        fp,
        {
            "kind": "energy",
            "unit": "kWh",
            "direction": "input",
            "included": True,
            "activity_id": meter["activity_id"],
            "cycle": a["attempt_id"],
            "covers": sorted(meter["covers"]),
            "campaign_unit": "kWh",
            "campaign_value": e,
            "evidence_class": "scenario",
        },
    )
    ratio(flow, fp, "amount")
    return mismatches, checks


def compare_pair(pair, base, local, decl):
    """Only the two certified A13 outcomes can authorize a successful match."""
    failures = []
    checks = {}
    allowed = local["comparison"] == "comparable"
    expected = {
        **decl,
        "measured_savings_claim_permitted": False,
        "environmental_ranking_permitted": False,
    }
    if allowed:
        expected.update(
            status="operating_difference_evaluated",
            issues=[],
            evidence_scope="synthetic",
        )
        checks[base + "/" + DELTA] = agreement(
            pair.get(DELTA), local["service"]["value"], "kWh/m3", signed=True
        )
    else:
        conflicts = {
            c["field"]: c for c in local["conditions"] if c["status"] != "match"
        }
        criterion = conflicts.get("threshold_mg_L")
        expected[DELTA] = None
        if (
            criterion
            and criterion["status"] == "conflict"
            and set(conflicts) <= {"threshold_mg_L", "service_id"}
        ):
            expected.update(
                status="not_comparable",
                evidence_scope=None,
                issues=[
                    {
                        "field": "criterion_mg_per_l",
                        "status": "mismatch",
                        "pc": str(Fraction(criterion["reference"])),
                        "ppc": str(Fraction(criterion["target"])),
                    }
                ],
            )
        else:
            failures.append({"pointer": base, "reason": "different_restriction"})
    for k, val in expected.items():
        if k not in pair or not equal(pair[k], val):
            failures.append(
                {
                    "pointer": base + "/" + k,
                    "original": pair.get(k),
                    "expected": val,
                    "absent": k not in pair,
                }
            )
    for key in pair.keys() - expected.keys() - {DELTA}:
        failures.append(
            {"pointer": base + "/" + key, "reason": "unexpected_pair_field"}
        )
    return failures, checks


def read_verified(root, name, hashes):
    path = root / name
    data = path.read_bytes()
    if path.is_symlink() or digest(data) != hashes[name]:
        raise Stopped("water_evidence_changed", "io_error")
    return json.loads(data, parse_float=Decimal, object_pairs_hook=unique)


def save(put, name, content):
    raw = (
        json.dumps(content, ensure_ascii=False, indent=2, default=str, allow_nan=False)
        + "\n"
    ).encode()
    put(name, raw)
    return digest(raw)


def reconcile(work, manifest, batch, report):
    """Preserve provenance and diagnostics separately from the original native receipt."""
    folder = work / "water"
    folder.mkdir()

    def put(name, blob):
        with (folder / name).open("xb") as f:
            f.write(blob)

    return rebuild(work, manifest, batch, report, put)


def rebuild(work, manifest, batch, report, put):
    """Compute from sealed sources first, then reconcile with historical evidence."""
    report["stage"] = "water_mapping"
    try:
        selected = next(p for p in batch["pairs"] if p["id"] == report["pair_id"])
        inputs = {
            c["id"]: (Path(manifest).parent / c["input"]).as_posix()
            for c in batch["cases"]
        }
        refs = {selected[k]: inputs[selected[k]] for k in ("pc", "ppc")}
        sources = {
            cid: read_verified(work / "source", name, report["snapshot"])
            for cid, name in refs.items()
        }
        audit, source, spec = transform(sources, refs, report["variant"])
        audit.update(
            run_id=report["run_id"],
            pair=selected,
            manifest_sha256=report["manifest_sha256"],
            sources={k: report["snapshot"][k] for k in refs.values()},
        )
        for row in audit["records"]:
            row["sha256"] = audit["sources"][row["from_file"]]
        mapped = save(put, "origins.json", audit)
        if source is None:
            raise Stopped("unsupported_water_scope", "missing")
        report["stage"] = "independent_calculation"
        local = recompute(source, spec)
        local.update(
            run_id=report["run_id"],
            input_sha256=digest(source),
            spec_sha256=digest(spec),
        )
        seal = save(put, "calculation.json", local)
        report["stage"] = "reconciliation"
        output = work / "batch-output"
        hashes = report["native_files"]
        summary = read_verified(output, "summary.json", hashes)
        pairs = summary["comparability"]["pairs"]
        idx = next(i for i, p in enumerate(pairs) if p["id"] == selected["id"])
        pair = pairs[idx]
        base = f"summary.json#/comparability/pairs/{idx}"
        failures, checks = compare_pair(pair, base, local, selected)
        if audit["status"] != "mapped":
            failures.append(
                {"pointer": "origins.json#/sides", "reason": "incomplete_mapping"}
            )
        else:
            for cid, src in sources.items():
                i = next(i for i, c in enumerate(summary["cases"]) if c["id"] == cid)
                c = summary["cases"][i]
                fg = read_verified(output, cid + "/foreground-report.json", hashes)
                if (
                    c["delivery_status"] != "review_required"
                    or fg["input_sha256"] != report["snapshot"][refs[cid]]
                ):
                    failures.append({"pointer": cid, "reason": "delivery_or_identity"})
                mismatch, ratios = compare_case(
                    src,
                    fg,
                    c["route"],
                    i,
                    cid,
                    audit["sides"][cid],
                    local["intensities"][cid]["value"],
                )
                failures.extend(mismatch)
                checks.update(ratios)
        for path, row in checks.items():
            if not row["match"]:
                failures.append(
                    {"pointer": path, "reason": "numeric_or_direction_mismatch"}
                )
        if (
            summary["lcia_status"] != "NOT_RUN"
            or summary["manifest_sha256"] != report["manifest_sha256"]
        ):
            failures.append({"pointer": "summary.json", "reason": "scope_or_identity"})
        available = not failures and local["comparison"] == "comparable"
        decision = {
            "run_id": report["run_id"],
            "pair_id": selected["id"],
            "rule": audit["rule"],
            "native_source": "batch-output/" + base,
            "manifest_sha256": report["manifest_sha256"],
            "summary_sha256": hashes["summary.json"],
            "origin_constraints": {
                "scope": pair.get("evidence_scope"),
                "difference": str(pair[DELTA]) if pair.get(DELTA) is not None else None,
            },
            "direction": "PPC - PC",
            "origins_sha256": mapped,
            "calculation_sha256": seal,
            "consistent": not failures,
            "native_status": pair["status"],
            "local_status": local["comparison"],
            "issues": pair["issues"],
            "service_difference_kwh_per_m3": local["service"]["value"]
            if available
            else None,
            "batch_difference_kwh": local["batch"]["value"] if available else None,
            "measured_savings_claim_permitted": False,
            "environmental_ranking_permitted": False,
            "delivery_status": "review_required",
            "lcia_status": "NOT_RUN",
        }
        checksum = save(
            put,
            "comparison.json",
            dict(**decision, checks=checks, conflicts=failures),
        )
        if failures:
            raise Stopped("water_reconciliation_failed", "io_error")
        if available:
            for name, blob in (("source.json", source), ("review.json", spec)):
                put(name, blob)
        return dict(**decision, comparison_sha256=checksum)
    except (
        KeyError,
        TypeError,
        ValueError,
        ArithmeticError,
        IndexError,
        StopIteration,
        AttributeError,
        RecursionError,
    ) as exc:
        raise Stopped("invalid_water_evidence", "io_error") from exc
