"""A13 evidence to exchange/1. Deliberately takes no provider results."""

from decimal import Decimal
from fractions import Fraction

from .analysis import analyze, number
from .exchange import digest, encoded
from .records import parse
from .spec import WATER_CONTEXT, bind

BATCH = "/water_batches/0"
ATTEMPT = BATCH + "/attempts/0"
METER = ATTEMPT + "/activities/0"
TERMINAL = "/terminal_deliveries/0"
SERVICE = {
    "kind": "treated_water_to_threshold",
    "pollutant": "tetracycline",
    "water_matrix": "fictional laboratory water",
    "decision_rule": "direct",
    "concentration_mass_basis": "tetracycline free compound",
    "terminal_sample_location": "after separation and before final delivery",
    "influent_conditions": "Synthetic 20 mg/L before dark adsorption; 18 mg/L after",
    "confirmation_rule": "Direct threshold check on the post-separation terminal sample",
    "evidence_scope": "synthetic",
}
CONTEXT = {
    "boundary": "treatment from reactor start through in-boundary separation",
    "preparation_batch_id": "SYN-CAT-01",
    "influent_stock_id": "SYN-WATER-01",
}
DEVICES = {"treatment", "separation"}
MISSING = (None, "", "missing", "unknown")


def numeric(x):
    """Native JSON numbers decoded from their original decimal tokens."""
    if type(x) not in (int, Decimal) or not Decimal(x).is_finite():
        return None
    if abs(Decimal(x).adjusted()) > 255:
        return None
    return Fraction(x)


def scope(src):
    """Account for every activity even when the case cannot be flattened."""
    gaps, activities = [], []

    def gap(path, reason, value):
        gaps.append({"pointer": path, "reason": reason, "original": value})

    def fields(path, obj, words):
        for k in sorted(obj.keys() - set(words.split())):
            gap(
                path + "/" + k.replace("~", "~0").replace("/", "~1"),
                "unsupported_field",
                obj[k],
            )

    def one(path, items):
        if not isinstance(items, list) or len(items) != 1:
            gap(path, "requires_one", items)
        return enumerate(items if isinstance(items, list) else [])

    fields(
        "",
        src,
        "schema_version system run_id mode boundary preparation_batch_id influent_stock_id service water_batches terminal_deliveries",
    )
    if src.get("schema_version") != "piezolca.treated-water-foreground/1":
        gap("/schema_version", "unsupported_input", src.get("schema_version"))
    service = src["service"]
    fields("/service", service, " ".join(SERVICE) + " observation_window_min criterion")
    if service.get("kind") != SERVICE["kind"]:
        gap("/service/kind", "unsupported_service", service.get("kind"))
    quantity = "unit value source evidence_class"
    sample = (
        quantity
        + " sample_id time_min quality_control qualifier limit limit_applies_to_original"
    )
    fields("/service/criterion", service.get("criterion") or {}, quantity)
    for i, b in one("/water_batches", src.get("water_batches")):
        bp = f"/water_batches/{i}"
        fields(bp, b, "water_batch_id initial_influent attempts")
        fields(bp + "/initial_influent", b.get("initial_influent") or {}, quantity)
        for j, a in one(bp + "/attempts", b.get("attempts")):
            ap = f"{bp}/attempts/{j}"
            fields(
                ap,
                a,
                "attempt_id previous_attempt_id start_min stop_min post_treatment_end_min samples activities required_metering_devices",
            )
            if a.get("previous_attempt_id") is not None:
                gap(
                    ap + "/previous_attempt_id",
                    "prior_attempt",
                    a["previous_attempt_id"],
                )
            for k, s in enumerate(a.get("samples", [])):
                fields(f"{ap}/samples/{k}", s, sample)
            for k, m in one(ap + "/activities", a.get("activities")):
                mp = f"{ap}/activities/{k}"
                fields(mp, m, "activity_id flow_name direction kind quantity covers")
                fields(mp + "/quantity", m.get("quantity") or {}, quantity)
                activities.append({"pointer": mp, "original": m})
                if (m.get("kind"), m.get("direction")) != ("energy", "input"):
                    gap(mp, "unsupported_activity", m)
    for i, d in one("/terminal_deliveries", src.get("terminal_deliveries")):
        dp = f"/terminal_deliveries/{i}"
        fields(
            dp,
            d,
            "delivery_id water_batch_id terminal_attempt_id time_min status net_delivery sample",
        )
        fields(dp + "/net_delivery", d.get("net_delivery") or {}, quantity)
        fields(dp + "/sample", d.get("sample") or {}, sample)
    return {"unmapped": gaps, "activities": activities}


def side(cid, src, mode, variant, ref):
    """Check the declared treatment service before assigning a qualified V."""
    b, d = src["water_batches"][0], src["terminal_deliveries"][0]
    a = b["attempts"][0]
    m = a["activities"][0]
    s = src["service"]
    sample = d.get("sample") or {}
    required = a.get("required_metering_devices") or []
    covered = m.get("covers") or []
    problems = []

    def problem(field, reason):
        problems.append({"field": field, "reason": reason})

    def quantity(obj, units, path):
        obj = obj or {}
        n = numeric(obj.get("value"))
        if (
            n is None
            or n < 0
            or obj.get("unit") not in units
            or obj.get("evidence_class") != "scenario"
        ):
            problem(path, "missing" if obj.get("value") is None else "invalid_quantity")
            return None
        return n / units[obj["unit"]]

    energy = quantity(m.get("quantity"), {"kWh": 1, "Wh": 1000}, METER + "/quantity")
    net = quantity(
        d.get("net_delivery"), {"m3": 1, "L": 1000}, TERMINAL + "/net_delivery"
    )
    threshold = quantity(s.get("criterion"), {"mg/L": 1}, "/service/criterion")
    qualifier = sample.get("qualifier")
    concentration = (
        quantity(sample, {"mg/L": 1}, TERMINAL + "/sample")
        if qualifier == "exact"
        else None
    )
    if qualifier != "exact":
        problem(TERMINAL + "/sample/qualifier", qualifier or "missing")
    times = [
        numeric(x)
        for x in (
            a.get("start_min"),
            a.get("stop_min"),
            a.get("post_treatment_end_min"),
            sample.get("time_min"),
            d.get("time_min"),
        )
    ]
    start, stop, end, at, delivery = times
    window = numeric(s.get("observation_window_min"))
    clock_ok = None not in times and 0 == start <= stop <= end <= at <= delivery
    metered = (
        len(required) == len(covered) == 2
        and set(required) == set(covered) == DEVICES
        and m.get("activity_id") not in MISSING
    )
    if not metered:
        problem(METER + "/covers", "incomplete_or_overlapping")
    if not clock_ok:
        problem(
            TERMINAL + "/sample/time_min",
            "missing" if None in times else "invalid_order",
        )
    if (
        src["mode"] != mode
        or src.get("run_id") in MISSING
        or src["run_id"] != a["attempt_id"]
    ):
        problem("/run_id", "wrong_run_or_mode")
    for k, expected in (
        ("water_batch_id", b.get("water_batch_id")),
        ("terminal_attempt_id", a.get("attempt_id")),
    ):
        if not expected or d.get(k) != expected:
            problem(TERMINAL + "/" + k, "broken_link")
    if d.get("delivery_id") in MISSING:
        problem(TERMINAL + "/delivery_id", "missing")
    sid = sample.get("sample_id")
    if sid in MISSING or any(p.get("sample_id") == sid for p in a.get("samples", [])):
        problem(TERMINAL + "/sample/sample_id", "invalid_terminal_identity")
    for obj, expected, prefix in ((s, SERVICE, "/service/"), (src, CONTEXT, "/")):
        for k, value in expected.items():
            if obj.get(k) != value:
                problem(
                    prefix + k, "missing" if obj.get(k) in MISSING else "outside_A13"
                )
    target = (
        Fraction(31, 10) if variant == "criterion" and mode == "PPC" else Fraction(3)
    )
    if threshold != target or window != 130:
        problem("/service", "wrong_target_or_window")
    location = s.get("terminal_sample_location") == SERVICE["terminal_sample_location"]
    if sample.get("quality_control") != "valid":
        problem(TERMINAL + "/sample/quality_control", "invalid_or_unknown_qc")
    if d.get("status") != "delivered":
        problem(TERMINAL + "/status", "undelivered_or_unknown")
    if at is not None and window is not None and at > window:
        problem(TERMINAL + "/sample/time_min", "late_sample")
    if (
        concentration is not None
        and threshold is not None
        and concentration > threshold
    ):
        problem(TERMINAL + "/sample/value", "above_threshold")
    if net == 0:
        problem(TERMINAL + "/net_delivery", "zero_volume")

    def mapped(key, value):
        return value if s.get(key) == SERVICE[key] else s.get(key)

    decl = {
        "source_ref": ref + "#" + TERMINAL + "/sample",
        "energy_id": "E",
        "water_id": "V",
        "pollutant": s.get("pollutant"),
        "mass_basis": mapped("concentration_mass_basis", "free compound"),
        "matrix": s.get("water_matrix"),
        "influent": mapped(
            "influent_conditions", "20 mg/L before dark adsorption, 18 mg/L after"
        ),
        "water_stock": src.get("influent_stock_id"),
        "preparation_batch": src.get("preparation_batch_id"),
        "boundary": "reactor start through separation"
        if src.get("boundary") == CONTEXT["boundary"]
        else src.get("boundary"),
        "location": mapped(
            "terminal_sample_location", "after separation and before delivery"
        ),
        "rule": mapped("decision_rule", "direct_lte"),
        "threshold_mg_L": number(threshold),
        "window_min": number(window),
        "sample_id": sid,
        "sample_mg_L": number(concentration),
        "sample_min": number(at),
        "sample_state": qualifier,
        "qc": sample.get("quality_control"),
        "separation": "complete"
        if clock_ok and location and d.get("status") == "delivered"
        else "unknown",
        "metering": "complete" if metered else "unknown",
        "delivery": d.get("status"),
        "net_m3": number(net),
        "evidence": sample.get("evidence_class"),
    }
    if qualifier in ("below_lod", "below_loq"):
        limit = numeric(sample.get("limit"))
        if limit and limit > 0 and sample.get("unit") == "mg/L":
            decl["sample_limit_mg_L"] = number(limit)
    facts = {
        "source_conditions": {**{k: src.get(k) for k in CONTEXT}, "service": s},
        "terminal_pointer": TERMINAL + "/sample",
        "case_id": cid,
        "run_id": src.get("run_id"),
        "water_batch_id": b.get("water_batch_id"),
        "attempt_id": a.get("attempt_id"),
        "delivery_id": d.get("delivery_id"),
        "terminal_sample": sample,
        "sample_id": sid,
        "timeline_min": [number(t) for t in times],
        "required": required,
        "covered": covered,
        "recorded_kwh": number(energy),
        "net_m3": number(net),
        "problems": problems,
    }
    return decl, facts


def transform(sources, refs, variant):
    """Only the two selected, sealed inputs are used to construct the neutral data."""
    coverage = {cid: scope(src) for cid, src in sources.items()}
    audit = {"rule": "A13-water/1", "coverage": coverage, "sides": {}, "records": []}
    for detail in coverage.values():
        detail["review_only"] = [
            "/water_batches/*/initial_influent",
            "/water_batches/*/attempts/*/samples",
            "/service",
            "/terminal_deliveries/*/sample",
        ]
        for activity in detail["activities"]:
            activity["disposition"] = "unsupported" if detail["unmapped"] else "E"
    if any(x["unmapped"] for x in coverage.values()):
        audit["status"] = "unsupported"
        return audit, None, None
    ref, target = sources
    cases = {}
    rows = []
    for mode, (cid, src) in zip(("PC", "PPC"), sources.items(), strict=True):
        cases[cid], audit["sides"][cid] = side(cid, src, mode, variant, refs[cid])
    sides = list(audit["sides"].values())
    for field in ("run_id", "delivery_id", "water_batch_id", "sample_id"):
        if sides[0][field] not in MISSING and sides[0][field] == sides[1][field]:
            for info in sides:
                info["problems"].append({"field": field, "reason": "not_unique"})
    for cid, src in sources.items():
        path, decl, facts = refs[cid], cases[cid], audit["sides"][cid]
        water_errors = [
            p for p in facts["problems"] if not p["field"].startswith(METER)
        ]
        qualified = not water_errors
        facts["qualified_m3"] = (
            facts["net_m3"] if qualified or facts["net_m3"] == "0" else None
        )
        e = coverage[cid]["activities"][0]["original"].get("quantity") or {}
        v = src["terminal_deliveries"][0].get("net_delivery") or {}
        for key, metric, raw, pointer, known, unit in [
            (
                "E",
                "operating_electricity",
                e,
                METER + "/quantity",
                facts["recorded_kwh"],
                "kWh",
            ),
            (
                "V",
                "qualifying_water",
                v,
                TERMINAL + "/net_delivery",
                facts["qualified_m3"],
                "m3",
            ),
        ]:
            record = {
                "study_id": "A13",
                "case_id": cid,
                "record_id": key,
                "kind": "activity",
                "metric_id": metric,
                "parent_id": None,
                "process_id": None,
                "service_id": "synthetic-TC-"
                + str(decl["threshold_mg_L"])
                + "-"
                + str(decl["window_min"]),
                "fu_value": "1",
                "fu_unit": "m3",
                "basis": "per_batch",
                "boundary_id": (
                    "reactor-to-separation"
                    if src.get("boundary") == CONTEXT["boundary"]
                    else "unresolved-boundary"
                ),
                "method_id": None,
                "method_version": None,
                "state": "exact" if known is not None else "missing",
                "value": number(numeric(raw.get("value")))
                if known is not None
                else None,
                "limit": None,
                "unit": raw["unit"] if known is not None else unit,
                "evidence": "scenario",
                "source_ref": path + "#" + pointer,
            }
            audit["records"].append(
                {
                    "key": ["A13", cid, key],
                    "from_file": path,
                    "pointer": pointer,
                    "original": raw,
                    "normalized": known,
                    "unit": unit,
                    "to": "/records/" + str(len(rows)),
                }
            )
            rows.append(record)
    # Do not invent service IDs, method identities or valid records for malformed data.
    for c in cases.values():
        for name in WATER_CONTEXT:
            if c[name] in MISSING:
                c[name] = None
        if (
            c["sample_state"] not in ("exact", "below_lod", "below_loq")
            or c["sample_state"] == "exact"
            and c["sample_mg_L"] is None
        ):
            c["sample_state"] = "missing"
            c["sample_mg_L"] = None
        if c["evidence"] != "scenario":
            c["evidence"] = None
    source = encoded({"schema_version": "actilca.exchange/1", "records": rows})
    spec = encoded(
        {
            "schema_version": "actilca.review-spec/1",
            "input_sha256": digest(source),
            "scope": "scenario",
            "study_id": "A13",
            "reference": ref,
            "target": target,
            "profile": "qualified_water",
            "metric_id": "operating_electricity",
            "cases": cases,
        }
    )
    audit.update(
        input_sha256=digest(source),
        spec_sha256=digest(spec),
        status="restricted" if any(x["problems"] for x in sides) else "mapped",
    )
    return audit, source, spec


def recompute(source, spec):
    """Same strict reader and exact arithmetic as offline review, no provider argument."""
    rows, trace, _ = parse(source, "json")
    declaration = bind(spec, digest(source), rows)
    result = analyze(declaration, rows, trace)
    return {
        "comparison": result["comparison"],
        "conditions": result["conditions"],
        "reasons": result["reasons"],
        "intensities": {s["case_id"]: s["intensity"] for s in result["sides"]},
        "service": result["total_difference"],
        "batch": result["batch_energy_difference"],
    }
