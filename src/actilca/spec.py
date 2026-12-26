"""Validate a declaration against the already parsed, immutable exchange snapshot."""

import json
import re
from fractions import Fraction

from .records import STATES, Invalid, number_token, unique

TOP = [
    "schema_version",
    "input_sha256",
    "scope",
    "study_id",
    "reference",
    "target",
    "profile",
    "metric_id",
    "cases",
]
CONTEXT = [
    "service",
    "reference_flow",
    "quality",
    "boundary",
    "database",
    "database_version",
    "system_model",
    "allocation",
    "geography",
    "period",
]
IMPACT = CONTEXT + ["total_id", "total_origin", "coverage", "processes", "source_ref"]
WATER_CONTEXT = [
    "pollutant",
    "mass_basis",
    "matrix",
    "influent",
    "water_stock",
    "preparation_batch",
    "boundary",
    "location",
    "rule",
    "threshold_mg_L",
    "window_min",
]
WATER = WATER_CONTEXT + [
    "source_ref",
    "energy_id",
    "water_id",
    "sample_id",
    "sample_mg_L",
    "sample_min",
    "sample_state",
    "qc",
    "separation",
    "metering",
    "delivery",
    "net_m3",
    "evidence",
]
NUMERIC = {
    "sample_min",
    "net_m3",
    "threshold_mg_L",
    "sample_mg_L",
    "window_min",
    "sample_limit_mg_L",
}
EVIDENCE = {"scenario", "reported", "measured", "proxy", "calculated"}


def ptr(*parts):
    return "".join("/" + str(s).replace("~", "~0").replace("/", "~1") for s in parts)


def reject(path, reason="invalid_declaration"):
    raise Invalid(
        reason, {"pointer": path}, "Check review-spec/1 and the selected input."
    )


def shape(obj, names, path, optional=()):
    if not isinstance(obj, dict):
        reject(path)
    errors = (set(names) - obj.keys()) | (obj.keys() - set(names) - set(optional))
    if errors:
        reject(path + ptr(min(errors)), "invalid_fields")


def text(value, path, required=False):
    if value is None and not required:
        return
    if (
        not isinstance(value, str)
        or not value.strip()
        or value.strip() != value
        or value == "null"
        or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in value)
    ):
        reject(path)


def validate_case(c, path, impact):
    required = {"total_id"} if impact else {"energy_id", "water_id"}
    shape(
        c, IMPACT if impact else WATER, path, () if impact else ("sample_limit_mg_L",)
    )
    for k, v in c.items():
        if k == "processes":
            continue
        text(v, path + ptr(k), k in required)
        if (
            k in NUMERIC
            and v is not None
            and (len(v) > 256 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", v))
        ):
            reject(path + ptr(k), "invalid_decimal")
    if impact:
        if c["total_origin"] not in (
            "separate_report",
            "derived_from_detail",
            "unknown",
            None,
        ):
            reject(path + "/total_origin")
        if c["coverage"] not in ("complete", "truncated", "unknown", None):
            reject(path + "/coverage")
        if not isinstance(c["processes"], list):
            reject(path + "/processes")
        for i, proc in enumerate(c["processes"]):
            pos = path + ptr("processes", i)
            shape(proc, ["id", "name", "stage"], pos)
            for k, v in proc.items():
                text(v, pos + ptr(k), k == "id")
    else:
        if c["sample_state"] not in (*STATES, None):
            reject(path + "/sample_state")
        if c["evidence"] not in (*EVIDENCE, None):
            reject(path + "/evidence")
        if (c["sample_state"] == "exact") != (c["sample_mg_L"] is not None):
            reject(path + "/sample_mg_L", "state_conflict")
        limit = c.get("sample_limit_mg_L")
        if limit is not None and (
            not Fraction(limit) or c["sample_state"] not in ("below_lod", "below_loq")
        ):
            reject(path + "/sample_limit_mg_L", "state_conflict")


def bind(raw, digest, rows):
    try:
        s = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=unique,
            parse_constant=number_token,
            parse_int=number_token,
            parse_float=number_token,
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise Invalid(
            "invalid_format",
            {"line": getattr(exc, "lineno", None)},
            "Expected UTF-8 JSON.",
        ) from exc
    if not isinstance(s, dict) or s.get("schema_version") != "actilca.review-spec/1":
        reject("/schema_version", "unsupported_schema")
    shape(s, TOP, "")
    for k in TOP:
        if k != "cases":
            text(s[k], ptr(k), True)
    if s["input_sha256"] != digest:
        reject("/input_sha256", "digest_mismatch")
    if s["study_id"] != rows[0]["study_id"]:
        reject("/study_id", "wrong_study")
    if s["scope"] not in EVIDENCE:
        reject("/scope")
    impact = s["profile"] == "impact_per_fu"
    if not impact and s["profile"] != "qualified_water":
        reject("/profile")
    if s["metric_id"] != ("climate_change" if impact else "operating_electricity"):
        reject("/metric_id")
    ids = [s["reference"], s["target"]]
    if ids[0] == ids[1]:
        reject("/target", "self_comparison")
    shape(s["cases"], ids, "/cases")
    by_key = {(r["study_id"], r["case_id"], r["record_id"]): r for r in rows}
    for key in ids:
        c = s["cases"][key]
        path = ptr("cases", key)
        validate_case(c, path, impact)
        select = (
            {"total_id": "climate_change"}
            if impact
            else {"energy_id": "operating_electricity", "water_id": "qualifying_water"}
        )
        for k, metric in select.items():
            row = by_key.get((s["study_id"], key, c[k]))
            if (
                not row
                or row["kind"] != ("total" if impact else "activity")
                or row["metric_id"] != metric
            ):
                reject(path + ptr(k), "invalid_selection")
    return s
