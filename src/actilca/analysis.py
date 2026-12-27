"""Exact, claim-specific checks on two declared cases. No I/O."""

from collections import Counter
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from fractions import Fraction as Q

from .spec import CONTEXT, WATER_CONTEXT, ptr

TOL = Q(1, 10**6)
BASE_FIELDS = ["service_id", "fu_value", "fu_unit", "basis", "boundary_id"]
METHODS = ["method_id", "method_version"]


def number(q):
    """Lossless ordinary decimal when terminating, otherwise a reduced fraction."""
    if q is None:
        return None
    d = q.denominator
    for f in (2, 5):
        while d % f == 0:
            d //= f
    if d != 1:
        return str(q)
    with localcontext(Context()) as ctx:
        ctx.prec = len(str(abs(q.numerator))) + 4 * len(str(q.denominator)) + 4
        value = format(Decimal(q.numerator) / Decimal(q.denominator), "f")
    return value.rstrip("0").rstrip(".") if "." in value else value


def claim(name, value, unit, operands, refs, reasons=(), *, na=False):
    status = "not_applicable" if na else "blocked" if value is None else "available"
    if value is None and not reasons:
        raise ArithmeticError("Missing reason")
    digits = 4
    display = None
    if value is not None:
        with localcontext(Context()) as ctx:
            ctx.prec = (
                len(str(abs(value.numerator)))
                + len(str(value.denominator))
                + digits
                + 4
            )
            ctx.rounding = ROUND_HALF_UP
            display = (
                format(Decimal(value.numerator) / Decimal(value.denominator), ".4f")
                .rstrip("0")
                .rstrip(".")
            )
            if display in ("0", "-0") and value:
                display = number(value)
    return {
        "claim_id": name,
        "status": status,
        "reason_codes": list(dict.fromkeys(reasons)),
        "value": number(value),
        "unit": unit,
        "numerator": str(value.numerator) if value is not None else None,
        "denominator": str(value.denominator) if value is not None else None,
        "display": display,
        "display_places": digits,
        "operands": operands,
        "source_refs": refs,
    }


def close(s, t):
    if s is None or t is None:
        return "unavailable", None, None
    limit = TOL * max(abs(s), abs(t))
    return ("closed" if abs(s - t) <= limit else "open"), s - t, limit


def loc(r, k):
    source = r["locator"]
    if "pointer" in source:
        return source["pointer"].rsplit("/", 1)[0] + ptr(k)
    return f"CSV {source['csv_line']} / {k}"


def ref(r):
    return {
        k: r[k]
        for k in (
            "key",
            "source_ref",
            "locator",
            "raw",
            "factor",
            "value",
            "unit",
            "evidence",
            "state",
            "limit",
        )
    }


# Only these identifiers reserve the additional literal "missing".
UNRESOLVED_IDS = ("unknown", "missing")


def fields(a, b, names, source=False):
    checks = []
    for k in names:
        x, y = a[k], b[k]
        equal = x == y
        if k in ("threshold_mg_L", "window_min") and None not in (x, y):
            equal = Q(x) == Q(y)
        status = (
            "unknown"
            if any(z in (None, "unknown") for z in (x, y))
            or (k == "database_version" and "missing" in (x, y))
            else "match"
            if equal
            else "conflict"
        )
        paths = [loc(r, k) if source else ptr("cases", r["case_id"], k) for r in (a, b)]
        checks.append(
            {
                "field": k,
                "status": status,
                "reference": x,
                "target": y,
                "locations": paths,
            }
        )
    return checks


def decide(checks, conflicts, unknowns):
    conflicts.extend(
        "conflict:" + x["field"] for x in checks if x["status"] == "conflict"
    )
    unknowns.extend("unknown:" + x["field"] for x in checks if x["status"] == "unknown")
    return (
        "not_comparable"
        if conflicts
        else "insufficient_evidence"
        if unknowns
        else "comparable"
    ), conflicts + unknowns


def amount(row):
    return Q(row["value"]) if row["state"] == "exact" else None


def side(c, rows):
    case = c["case_id"]
    total = next(r for r in rows if r["record_id"] == c["total_id"])
    t = amount(total)
    details = [r for r in rows if r["parent_id"] == c["total_id"]]
    ids = [r["process_id"] for r in details]
    declared = {}
    for proc in c["processes"]:
        pid = proc["id"]
        # No single stage or name can be assigned to a repeated declaration.
        declared[pid] = None if pid in declared else proc
    missing = sorted(declared.keys() - set(ids))
    extra = sorted(set(ids) - declared.keys())
    duplicates = sorted(
        {
            k
            for values in (ids, [p["id"] for p in c["processes"]])
            for k, n in Counter(values).items()
            if n > 1
        }
    )
    ambiguous = bool(
        duplicates
        or any(not p["stage"] or p["stage"] == "unknown" for p in c["processes"])
    )
    known = [amount(r) for r in details if r["state"] == "exact"]
    s = sum(known, Q(0)) if known and not ambiguous else None
    status, residual, limit = close(s, t)
    gaps = []
    if not details:
        gaps.append("no_detail")
    if missing:
        gaps.append("missing_process")
    if extra:
        gaps.append("undeclared_process")
    if any(pid in UNRESOLVED_IDS for pid in [*ids, *declared]):
        gaps.append("unknown_process_id")
    if duplicates:
        gaps.append("duplicate_process")
    if ambiguous:
        gaps.append("ambiguous_scope")
    if len(known) != len(details):
        gaps.append("non_exact_detail")
    if c["coverage"] != "complete":
        gaps.append("incomplete_scope")
    coverage = (
        "complete"
        if not gaps
        else "unknown"
        if c["coverage"] in ("unknown", None)
        else "incomplete"
    )
    if t is None:
        gaps.append("missing_total")
    if status != "closed":
        gaps.append("not_closed")
    reasons = list(gaps)
    if t is not None and t <= 0:
        reasons.append("nonpositive_total")
    details.sort(
        key=lambda r: (
            r["value"] is None,
            -abs(amount(r) or 0),
            r["process_id"],
            r["record_id"],
        )
    )
    tied = Counter(abs(v) for v in known)
    last = rank = None
    for i, r in enumerate(details, 1):
        pid = r["process_id"]
        v = amount(r)
        if v is not None and abs(v) != last:
            rank = i
            last = abs(v)
        r.update(
            process=declared.get(pid),
            tied_magnitude=v is not None and tied[abs(v)] > 1,
            rank=rank if not reasons and v is not None else None,
            share=claim(
                "share" + ptr(case, r["record_id"]),
                None if reasons else 100 * v / t,
                "%",
                [r["key"], total["key"]],
                [ref(r), ref(total)],
                reasons,
            ),
        )
    sums = {}
    for k, v in (
        ("positive", sum((x for x in known if x > 0), Q(0))),
        ("negative", sum((x for x in known if x < 0), Q(0))),
        ("subtotal", s),
        ("residual", residual),
    ):
        terms = details + ([total] if k == "residual" else [])
        valid = s is not None and v is not None
        sums[k] = claim(
            k + ptr(case),
            v if valid else None,
            total["unit"],
            [r["key"] for r in terms],
            [ref(r) for r in terms],
            [] if valid else gaps,
        )
    return dict(
        case_id=case,
        total=total,
        details=details,
        coverage=coverage,
        declared_coverage=c["coverage"],
        missing=missing,
        extra=extra,
        duplicates=duplicates,
        closure=status,
        threshold=number(limit),
        gaps=gaps,
        origin=c["total_origin"],
        source_ref=c["source_ref"],
        **sums,
    )


def impact(cases, groups):
    sides = [side(c, rs) for c, rs in zip(cases, groups)]
    totals = [s["total"] for s in sides]
    checks = fields(
        *totals, BASE_FIELDS + METHODS + ["metric_id", "unit"], True
    ) + fields(*cases, CONTEXT)
    conflicts = []
    unknowns = []
    for s in sides:
        r = s["total"]
        if r["basis"] != "per_fu":
            conflicts.append("requires_per_fu:" + s["case_id"])
        if amount(r) is None:
            unknowns.append("missing_total:" + s["case_id"])
        if s["origin"] != "separate_report" or s["source_ref"] in (None, "unknown"):
            unknowns.append("no_independent_total:" + s["case_id"])
    comparison, reasons = decide(checks, conflicts, unknowns)
    a, b = map(amount, totals)
    delta = None if reasons else b - a
    operands = [r["key"] for r in totals]
    refs = list(map(ref, totals))
    unit = totals[0]["unit"]
    diff = claim("total_difference", delta, unit, operands, refs, reasons)
    relative = claim(
        "relative_change",
        100 * delta / a if delta is not None and a > 0 else None,
        "%",
        operands,
        refs,
        reasons or (["nonpositive_reference"] if a <= 0 else []),
    )
    maps = []
    for s in sides:
        grouped = {}
        for row in s["details"]:
            grouped.setdefault(row["process_id"], []).append(row)
        maps.append(grouped)
    pairs = []
    blockers = reasons + [g for s in sides for g in s["gaps"]]
    for pid in sorted(maps[0].keys() | maps[1].keys()):
        left, right = (m.get(pid, []) for m in maps)
        x, y = (rows[0] if len(rows) == 1 else None for rows in (left, right))
        problem = None
        if pid in UNRESOLVED_IDS:
            problem = "unknown_process_id"
        elif not left or not right:
            problem = "unmatched_process"
        elif any(pid in s["duplicates"] for s in sides):
            problem = "duplicate_process"
        elif not x["process"] or not y["process"]:
            problem = "undeclared_process"
        elif any(r["process"]["stage"] in (None, "unknown") for r in (x, y)):
            problem = "unknown_stage"
        elif x["process"]["stage"] != y["process"]["stage"]:
            problem = "stage_mismatch"
        if problem:
            blockers.append(problem)
        pair = left + right
        pairs.append(
            {
                "process_id": pid,
                "match": problem or "matched",
                "keys": [z["key"] if z else None for z in (x, y)],
                "source_refs": list(map(ref, pair)),
            }
        )
    h = threshold = ds = None
    process_deltas = {}
    if not blockers:
        # A complete match has exactly one contribution on either side.
        for p, (x,) in maps[0].items():
            (y,) = maps[1][p]
            process_deltas[p] = amount(y) - amount(x)
        ds = sum(process_deltas.values(), Q(0))
        matched, h, threshold = close(ds, delta)
        if h != Q(sides[1]["residual"]["value"]) - Q(sides[0]["residual"]["value"]):
            raise ArithmeticError("inconsistent pair residual")
        if matched != "closed":
            blockers.append("delta_mismatch")
    for pair in pairs:
        pid = pair["process_id"]
        pair["difference"] = claim(
            "process_difference" + ptr(pid),
            None if blockers else process_deltas[pid],
            unit,
            pair["keys"],
            pair["source_refs"],
            blockers,
        )
    check = claim(
        "attribution_check",
        h,
        unit,
        [p["keys"] for p in pairs] + [operands],
        refs + [z for p in pairs for z in p["source_refs"]],
        blockers,
    )
    check.update(
        process_sum=number(ds), threshold=number(threshold), complete=not blockers
    )
    reason = "complete"
    if blockers:
        reason = next(
            (
                code
                for code in [
                    "missing_total",
                    "method_mismatch",
                    "missing_context",
                    "no_detail",
                    "missing_process",
                    "incomplete_scope",
                    "unmatched_process",
                    "not_closed",
                    "delta_mismatch",
                ]
                if code in blockers
            ),
            blockers[0],
        )
        if comparison != "comparable":
            if any(z.startswith("missing_total:") for z in reasons):
                reason = "missing_total"
            elif any(z.startswith("conflict:method") for z in reasons):
                reason = "method_mismatch"
            elif comparison == "insufficient_evidence" and any(
                z.startswith("unknown:") for z in reasons
            ):
                reason = "missing_context"
    return {
        "sides": sides,
        "conditions": checks,
        "comparison": comparison,
        "reasons": reasons,
        "total_difference": diff,
        "relative_change": relative,
        "pairs": pairs,
        "attribution": reason,
        "attribution_check": check,
    }


def water_side(c, rows, shared_sample):
    by_id = {r["record_id"]: r for r in rows}
    energy, water = [by_id[c[k]] for k in ("energy_id", "water_id")]
    e, v = amount(energy), amount(water)
    failed = []
    unknown = []
    for k in (
        *WATER_CONTEXT,
        "source_ref",
        "sample_min",
        "net_m3",
        "evidence",
    ):
        if c[k] in (None, "unknown"):
            unknown.append("missing:" + k)
    for k, want in {
        "rule": "direct_lte",
        "qc": "valid",
        "separation": "complete",
        "metering": "complete",
        "delivery": "delivered",
        "location": "after separation and before delivery",
    }.items():
        if c[k] in (None, "unknown", "missing"):
            unknown.append("missing:" + k)
        elif c[k] != want:
            failed.append("invalid:" + k)
    if c["sample_id"] is None or c["sample_id"] in UNRESOLVED_IDS:
        unknown.append("missing:sample_id")
    elif shared_sample:
        unknown.append("ambiguous_sample_identity")
    if c["sample_state"] != "exact":
        unknown.append("sample:" + str(c["sample_state"]))
    elif c["threshold_mg_L"] is not None and Q(c["sample_mg_L"]) > Q(
        c["threshold_mg_L"]
    ):
        failed.append("above_threshold")
    if (
        c["window_min"] is not None
        and c["sample_min"] is not None
        and Q(c["sample_min"]) > Q(c["window_min"])
    ):
        failed.append("late_sample")
    declared = Q(c["net_m3"]) if c["net_m3"] is not None else None
    if declared == 0 and v != 0:
        failed.append("zero_declared_volume")
    if v is None:
        unknown.append("missing_volume")
    else:
        if v == 0:
            failed.append("zero_volume")
        if declared is not None and v != declared:
            failed.append("volume_conflict")
    if e is None:
        unknown.append("missing_energy")
    if any(
        r["basis"] != "per_batch" or r["fu_unit"] != "m3" or Q(r["fu_value"]) != 1
        for r in (energy, water)
    ):
        failed.append("wrong_service_basis")
    if (
        sum(
            r["metric_id"] in ("operating_electricity", "qualifying_water")
            for r in rows
        )
        > 2
    ):
        failed.append("multiple_batches_or_meters")
    reasons = failed + unknown
    value = None if reasons else e / v
    intensity = claim(
        "intensity" + ptr(c["case_id"]),
        value,
        "kWh/m3",
        [energy["key"], water["key"], ptr("cases", c["case_id"])],
        [ref(energy), ref(water), c["source_ref"]],
        reasons,
    )
    return {
        "case_id": c["case_id"],
        "energy": energy,
        "water": water,
        "intensity": intensity,
        "conflicts": failed,
        "unknown": unknown,
    }


def qualified_water(cases, groups):
    sample = cases[0]["sample_id"]
    shared_sample = (
        sample is not None
        and sample not in UNRESOLVED_IDS
        and sample == cases[1]["sample_id"]
    )
    sides = [water_side(c, rs, shared_sample) for c, rs in zip(cases, groups)]
    energies = [s["energy"] for s in sides]
    checks = fields(*cases, WATER_CONTEXT) + fields(*energies, BASE_FIELDS, True)
    failed, unknown = (
        [
            s["case_id"] + ":" + g
            for s in sides
            for g in s[k]
            if g != "ambiguous_sample_identity"
        ]
        for k in ("conflicts", "unknown")
    )
    if shared_sample:
        unknown.append("ambiguous_sample_identity")
    comparison, reasons = decide(checks, failed, unknown)
    ia, ib = [s["intensity"] for s in sides]
    delta = None if reasons else Q(ib["value"]) - Q(ia["value"])
    refs = ia["source_refs"] + ib["source_refs"]
    keys = [ia["claim_id"], ib["claim_id"]]
    diff = claim("total_difference", delta, "kWh/m3", keys, refs, reasons)
    e1, e2 = map(amount, energies)
    # A failed terminal observation does not erase separately metered energy.
    batch_reasons = [
        s["case_id"] + ":" + code
        for s in sides
        for code in s["conflicts"] + s["unknown"]
        if code
        in {
            "missing:metering",
            "invalid:metering",
            "missing:separation",
            "invalid:separation",
            "wrong_service_basis",
            "multiple_batches_or_meters",
        }
    ]
    batch_reasons += [
        c["status"] + ":" + c["field"]
        for c in checks
        if c["field"] in ("boundary", "boundary_id", "basis") and c["status"] != "match"
    ]
    if None in (e1, e2):
        batch_reasons.append("missing_energy")
    batch = claim(
        "batch_energy_difference",
        None if batch_reasons else e2 - e1,
        "kWh/batch",
        [e["key"] for e in energies],
        list(map(ref, energies)),
        batch_reasons,
    )
    return {
        "sides": sides,
        "conditions": checks,
        "comparison": comparison,
        "reasons": reasons,
        "total_difference": diff,
        "batch_energy_difference": batch,
        "relative_change": claim(
            "relative_change", None, "%", keys, refs, ["activity_only"], na=True
        ),
        "pairs": [],
        "attribution": "activity_only",
        "attribution_check": claim(
            "attribution_check", None, "kWh/m3", keys, refs, ["activity_only"], na=True
        ),
    }


def analyze(spec, records, trace):
    rows = []
    for i, (record, t) in enumerate(zip(records, trace, strict=True)):
        r = {**record, **t}
        if "csv_line" in r["locator"]:
            n = r["locator"]["csv_line"]
            r["locator"].update(record=i + 1, first_line=n, last_line=n)
        rows.append(r)
    ids = [spec["reference"], spec["target"]]
    cases = [dict(spec["cases"][k], case_id=k) for k in ids]
    groups = [[r for r in rows if r["case_id"] == k] for k in ids]
    is_water = spec["profile"] == "qualified_water"
    result = (qualified_water if is_water else impact)(cases, groups)
    included = set()
    issues = []
    for c, s in zip(cases, result["sides"]):
        path = ptr("cases", s["case_id"])
        if is_water:
            selected = [s["energy"], s["water"]]
            gaps = s["conflicts"] + s["unknown"]
        else:
            selected = [s["total"], *s["details"]]
            gaps = s["gaps"]
            for key in s["missing"]:
                idx = next(i for i, p in enumerate(c["processes"]) if p["id"] == key)
                issues.append(
                    {
                        "case_id": s["case_id"],
                        "code": "missing_process",
                        "field": key,
                        "location": path + ptr("processes", idx),
                        "affects": "share, attribution",
                        "searched": [r["key"] for r in s["details"]],
                    }
                )
        for r in selected:
            included.add(tuple(r["key"]))
            if r["state"] != "exact":
                issues.append(
                    {
                        "case_id": s["case_id"],
                        "code": r["state"],
                        "field": r["record_id"],
                        "location": r["locator"],
                        "affects": "exact quantity",
                        "basis": r["source_ref"],
                    }
                )
        for gap in gaps:
            issues.append(
                {
                    "case_id": s["case_id"],
                    "code": gap,
                    "location": path,
                    "affects": "intensity" if is_water else "share, attribution",
                }
            )
    for condition in result["conditions"]:
        if condition["status"] != "match":
            issues.append(
                dict(**condition, code=condition["status"], affects="comparison")
            )
    for k in [
        "total_difference",
        "relative_change",
        "attribution_check",
        "batch_energy_difference",
    ]:
        if k in result:
            for reason in result[k]["reason_codes"]:
                issues.append({"code": reason, "affects": k})
    result["evidence_classes"] = sorted(
        {r["evidence"] for r in rows if tuple(r["key"]) in included}
        | {c["evidence"] for c in cases if c.get("evidence")}
    )
    if any(e != spec["scope"] for e in result["evidence_classes"]):
        issues.append(
            {
                "code": "scope_evidence_mismatch",
                "location": "/scope",
                "affects": "evidence interpretation",
                "declared": spec["scope"],
                "observed": result["evidence_classes"],
            }
        )
    result["issues"] = issues
    result["unselected"] = [ref(r) for r in rows if tuple(r["key"]) not in included]
    return result
