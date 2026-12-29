"""Inspect one input snapshot and publish a verified, traceable export."""

import csv
import hashlib
import io
import json
import os
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

from . import __version__
from .records import HEADER, SCHEMA, Invalid, parse


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def inside_result(folder):
    for parent in (folder, *folder.parents):
        # Nested output would invalidate a previously sealed review or import.
        if (
            (parent / "manifest.json").exists()
            and (parent / "result.json").exists()
            or (parent / "receipt.json").exists()
            and (parent / "records.json").exists()
        ):
            return True
        if any(
            (parent / name).exists()
            for name in (
                ".actilca-run",
                "prepared.json",
                "failure.json",
                "run.json",
                "native.json",
                "share-manifest.json",
            )
        ):
            return True
    return False


def guard_output(dest):
    if inside_result(dest.parent.resolve()):
        raise OSError("Protected result directory")


def publish(dest, rows, receipt):
    guard_output(dest)
    if os.path.lexists(dest):
        raise FileExistsError(dest)
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, HEADER)
    writer.writeheader()
    for row in rows:
        writer.writerow(dict(row, schema_version=SCHEMA))
    outputs = {
        "records.csv": buffer.getvalue().encode(),
        "records.json": encoded({"schema_version": SCHEMA, "records": rows}),
    }
    hashes = {k: digest(v) for k, v in outputs.items()}
    outputs["receipt.json"] = encoded(dict(receipt, artifacts=hashes))
    # Keep staging on the destination volume. Only the complete directory is published.
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".actilca-") as folder:
        tmp = Path(folder)
        for name, blob in outputs.items():
            path = tmp / name
            path.write_bytes(blob)
            if path.read_bytes() != blob:
                raise OSError("Output verification failed")
            if name.startswith("records.") and parse(blob, path.suffix[1:])[0] != rows:
                raise OSError("Output representation mismatch")
        if os.path.lexists(dest):
            raise FileExistsError(dest)
        tmp.rename(dest)
    return {name: digest(blob) for name, blob in outputs.items()}


def run(path, op, output_dir=None):
    source = Path(path)
    fmt = source.suffix[1:].lower()
    report = {
        "schema_version": "actilca.operation/1",
        "operation": op,
        "software_version": __version__,
        "input_sha256": None,
        "format": fmt,
        "counts": {},
        "issues": [],
        "artifacts": {},
        "gaps": [],
        "warnings": [],
    }
    try:
        raw = source.read_bytes()
        timestamp = datetime.now(UTC).isoformat()
        report["input_sha256"] = digest(raw)
        rows, trace, counts = parse(raw, fmt)
        report.update(status="valid", counts=counts)
        report["gaps"] = [
            {"key": t["key"], "state": t["state"]}
            for t in trace
            if t["state"] != "exact"
        ]
        if report["gaps"]:
            report["warnings"].append(
                "Non-exact quantities preserved. Review gaps before analysis."
            )
        if op == "import":
            receipt = {
                "schema_version": "actilca.receipt/1",
                "application": "actilca",
                "software_version": __version__,
                "input_name": source.name,
                "input_format": fmt,
                "input_schema": SCHEMA,
                "output_schema": SCHEMA,
                "encoding": "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8",
                "read_utc": timestamp,
                "run_id": str(uuid.uuid4()),
                "input_sha256": report["input_sha256"],
                "counts": counts,
                "trace": trace,
            }
            report.update(
                status="imported", artifacts=publish(Path(output_dir), rows, receipt)
            )
    except Invalid as exc:
        report.update(status="invalid", issues=[exc.issue])
    except OSError as exc:
        report.update(
            status="io_error",
            issues=[
                {
                    "code": type(exc).__name__,
                    "message": "Check input access and use an unused output path in a writable directory.",
                }
            ],
        )
    return report


def inspect_file(path):
    return run(path, "inspect")


def import_file(path, *, output_dir):
    return run(path, "import", output_dir)
