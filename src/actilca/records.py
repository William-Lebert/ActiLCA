"""Strict exchange/1 input and decimal unit normalization."""

import csv
import io
import json
import re
from collections import Counter

SCHEMA = "actilca.exchange/1"
FIELDS = [
    "study_id",
    "case_id",
    "record_id",
    "kind",
    "metric_id",
    "parent_id",
    "process_id",
    "service_id",
    "fu_value",
    "fu_unit",
    "basis",
    "boundary_id",
    "method_id",
    "method_version",
    "state",
    "value",
    "limit",
    "unit",
    "evidence",
    "source_ref",
]
HEADER = ["schema_version", *FIELDS]
UNITS = {
    "climate_change": ("g CO2e", "kg CO2e"),
    "operating_electricity": ("Wh", "kWh"),
    "qualifying_water": ("L", "m3"),
    "tc_concentration": ("ug/L", "mg/L"),
}
STATES = ("exact", "missing", "below_lod", "below_loq", "excluded", "not_evaluated")


class Invalid(ValueError):
    def __init__(self, code, location, message, **details):
        self.issue = dict(code=code, location=location, message=message, **details)
        super().__init__(message)


def unique(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise Invalid("duplicate_key", {"field": k}, "Remove repeated JSON keys.")
        obj[k] = v
    return obj


# csv.reader(strict=True) still accepts a quote inside an unquoted field.
_CSV_FIELD = re.compile(r'(?:"(?:[^"]|"")*"|[^",]*)(?:,|$)')


def csv_lines(text):
    for number, line in enumerate(io.StringIO(text, newline=""), 1):
        if '"' in line:
            content = line.rstrip("\r\n")
            pos = 0
            while pos < len(content):
                match = _CSV_FIELD.match(content, pos)
                if not match:
                    raise Invalid(
                        "invalid_format",
                        {"csv_line": number},
                        "Quote whole fields and double embedded quotes.",
                    )
                pos = match.end()
        yield line


def number_token(_):
    # No JSON numeric literal is allowed. Preserve its type mismatch for the
    # field-specific diagnostic without parsing arbitrarily long integers.
    return False


def parse(data, fmt):
    try:
        text = data.decode("utf-8-sig")
        if fmt == "csv":
            reader = csv.reader(csv_lines(text), strict=True)
            cols = next(reader, [])
            if len(cols) != len(HEADER) or set(cols) != set(HEADER):
                raise Invalid(
                    "invalid_header",
                    {"csv_line": 1},
                    "Use the exact exchange/1 columns once.",
                )
            rows = []
            for i, line in enumerate(reader, 2):
                if reader.line_num != i or len(line) != len(cols):
                    raise Invalid(
                        "invalid_row",
                        {"csv_line": i},
                        "Use one line and all columns per record.",
                    )
                record = dict(zip(cols, (v or None for v in line)))
                if record.pop("schema_version") != SCHEMA:
                    raise Invalid(
                        "unsupported_schema",
                        {"csv_line": i, "column": "schema_version"},
                        SCHEMA,
                    )
                rows.append(record)
        elif fmt == "json":
            root = json.loads(
                text,
                object_pairs_hook=unique,
                parse_int=number_token,
                parse_float=number_token,
                parse_constant=number_token,
            )
            if not isinstance(root, dict) or root.get("schema_version") != SCHEMA:
                raise Invalid(
                    "unsupported_schema",
                    {"pointer": "/schema_version"},
                    "Map the source explicitly to actilca.exchange/1. Native packages are not imported.",
                )
            if set(root) != {"schema_version", "records"}:
                raise Invalid(
                    "invalid_schema",
                    {"pointer": ""},
                    "Use only schema_version and records.",
                )
            rows = root["records"]
        else:
            raise Invalid("unsupported_format", {}, "Use a CSV or JSON file.")
    except (UnicodeError, csv.Error, json.JSONDecodeError, RecursionError) as err:
        raise Invalid(
            "invalid_format",
            {"line": getattr(err, "lineno", None)},
            "Check UTF-8 and file syntax.",
        ) from err
    if not isinstance(rows, list) or not rows:
        raise Invalid("empty_records", {}, "Supply a nonempty list of records.")
    return normalize(rows, fmt)


def decimal(text, shift=False):
    """Move the decimal point exactly three places without context rounding."""
    sign = "-" if text.startswith("-") else ""
    whole, _, frac = text.lstrip("-").partition(".")
    if shift:
        whole = whole.zfill(4)
        whole, frac = whole[:-3], whole[-3:] + frac
    frac = frac.rstrip("0")
    number = (whole.lstrip("0") or "0") + ("." + frac if frac else "")
    return sign + number if number != "0" else number


def normalize(rows, fmt):
    def loc(i, col):
        if fmt == "csv":
            return {"csv_line": i + 2, "column": col}
        return {"pointer": f"/records/{i}/{col}"}

    def fail(col, code="invalid_field", message=None, **details):
        raise Invalid(
            code,
            loc(i, col),
            message or f"Check exchange/1 field {col}.",
            key=list(key) if key else None,
            **details,
        )

    records, trace, keys, cases = [], [], {}, {}
    study = None
    for i, r in enumerate(rows):
        key = None
        if not isinstance(r, dict):
            fail("", "invalid_fields", "Each record must be an object.")
        if set(r) != set(FIELDS):
            field = min(set(r) ^ set(FIELDS))
            fail(
                field.replace("~", "~0").replace("/", "~1"),
                "invalid_fields",
                "Supply all 20 record fields exactly once.",
            )
        key = tuple(r[x] for x in FIELDS[:3])
        for col in FIELDS:
            v = r[col]
            if col in ("fu_value", "value", "limit"):
                if v is None and col != "fu_value":
                    continue
                if (
                    not isinstance(v, str)
                    or len(v) > 256
                    or not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", v)
                ):
                    fail(
                        col,
                        "invalid_decimal",
                        "Use ordinary decimal text up to 256 characters.",
                    )
            elif v is None and col in (
                "method_id",
                "method_version",
                "parent_id",
                "process_id",
            ):
                continue
            elif (
                not isinstance(v, str)
                or not v
                or v != v.strip()
                or v == "null"
                or len(v) > 131072
                or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in v)
            ):
                key = None
                fail(col)
        if study is not None and key[0] != study:
            fail("study_id", "multiple_studies")
        study = key[0]
        if key in keys:
            fail("record_id", "duplicate_record", previous=loc(keys[key], "record_id"))
        keys[key] = i
        for col, allowed in [
            ("kind", ("total", "contribution", "activity")),
            ("state", STATES),
            ("fu_unit", ("kg", "m3", "item")),
            ("basis", ("per_fu", "per_batch")),
            ("evidence", ("measured", "reported", "calculated", "proxy", "scenario")),
        ]:
            if r[col] not in allowed:
                fail(col)
        kind, metric, state = r["kind"], r["metric_id"], r["state"]
        if metric not in UNITS or (kind == "activity") == (metric == "climate_change"):
            fail("metric_id", "unsupported_metric")
        for col in ("method_id", "method_version"):
            if (r[col] is not None) != (kind != "activity"):
                fail(col)
        for col in ("parent_id", "process_id"):
            if (r[col] is not None) != (kind == "contribution"):
                fail(col)
        if r["unit"] not in UNITS[metric]:
            fail("unit", "unit_incompatible")
        if (r["value"] is not None) != (state == "exact"):
            fail("value", "state_conflict")
        if state in ("below_lod", "below_loq"):
            if (
                r["limit"] is None
                or decimal(r["limit"]) == "0"
                or r["limit"].startswith("-")
            ):
                fail("limit", "limit_required")
        elif r["limit"] is not None:
            fail("limit", "state_conflict")
        if kind == "activity" and r["value"] and decimal(r["value"]).startswith("-"):
            fail("value", "negative_activity")
        fu = decimal(r["fu_value"])
        if fu == "0" or fu.startswith("-"):
            fail("fu_value")
        ident = (r["service_id"], fu, r["fu_unit"], r["boundary_id"])
        baseline, first = cases.setdefault(key[:2], (ident, i))
        if baseline != ident:
            for field, expected, actual in zip(
                ("service_id", "fu_value", "fu_unit", "boundary_id"),
                baseline,
                ident,
                strict=True,
            ):
                if expected != actual:
                    fail(field, "inconsistent_case", previous=loc(first, field))
        shift = r["unit"] != UNITS[metric][1]
        raw = {k: r[k] for k in ("unit", "value", "limit")}
        norm = {
            k: decimal(r[k], shift) if r[k] is not None else None
            for k in ("value", "limit")
        }
        norm["unit"] = UNITS[metric][1]
        for field, value in norm.items():
            if value and len(value) > 256:
                fail(
                    field, "invalid_decimal", "Converted number exceeds 256 characters."
                )
        records.append({**r, **norm, "fu_value": fu})
        trace.append(
            {
                "key": list(key),
                "source_ref": r["source_ref"],
                "state": state,
                "evidence": r["evidence"],
                "locator": loc(i, "limit" if r["limit"] else "value"),
                "raw": raw,
                "factor": "0.001" if shift else "1",
                "normalized": norm,
            }
        )
    for key, i in keys.items():
        r = records[i]
        if r["kind"] != "contribution":
            continue
        j = keys.get((*key[:2], r["parent_id"]))
        if j is None:
            fail("parent_id", "missing_parent")
        parent = records[j]
        if parent["kind"] != "total" or any(
            parent[c] != r[c]
            for c in ("metric_id", "method_id", "method_version", "basis")
        ):
            fail("parent_id", "parent_mismatch")
    counts = {
        "cases": len(cases),
        "records": len(records),
        "states": Counter(x["state"] for x in records),
        "conversions": sum(x["factor"] != "1" for x in trace),
    }
    return records, trace, counts
