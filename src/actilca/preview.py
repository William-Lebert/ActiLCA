"""Build a local, non-replayable preview from an explicitly authorized synthetic run."""

import argparse
import json
import re
import tempfile
import uuid
from pathlib import Path

from ._run_report import numbers, page
from .bundle import _check
from .exchange import digest, encoded, guard_output
from .provider import EXIT, Stopped, receipt, reject


def _summary(decision, policy):
    body = """<p>本机预览 · 合成情景 / Local synthetic preview</p>
<p>不含原件、执行记录、配对证据或中立输入。此副本无法核验来源或复算。<br>
Originals, logs, pair evidence and review inputs omitted. No verification or replay from this copy.</p>"""
    if policy == "synthetic":
        # Never interpolate labels, paths, issue text, sample identifiers or logs.
        for field in ("service_difference_kwh_per_m3", "batch_difference_kwh"):
            value = decision[field]
            if decision["local_status"] == "comparable":
                if not isinstance(value, str) or not re.fullmatch(
                    r"-?\d+(?:\.\d+)?", value, re.ASCII
                ):
                    raise Stopped("unsafe_result_field", "io_error")
            elif value is not None or decision["local_status"] != "not_comparable":
                raise Stopped("restricted_result", "io_error")
        body += "<section>合格水 / Qualified water · PPC − PC"
        if decision["local_status"] == "comparable":
            body += "<p>四环素 / Tetracycline ≤ 3 mg/L · 130 min</p>"
        body += numbers(decision) + "</section>"
    return page("使用限制 / Scope of use", body)


def preview(folder, *, expected_sha256, output_dir, policy=None):
    """Only accept registered synthetic evidence. A policy is an explicit user assertion."""
    op = receipt("preview")
    op["stage"] = "permission"
    try:
        if policy not in ("notice", "synthetic"):
            raise Stopped("permission_missing", "missing")
        if expected_sha256 is None:
            raise Stopped("root_digest_required")
        checked, core, _ = _check(folder, expected_sha256)
        if core is None:
            return {**checked, "operation": "preview"}
        op["stage"] = "export"
        dest = Path(output_dir)
        guard_output(dest)
        if dest.exists() or dest.is_symlink():
            raise FileExistsError()
        summary = _summary(core["water_comparison"], policy)
        share = {
            "schema_version": "actilca.local-preview/1",
            "share_id": str(uuid.uuid4()),
            "policy": policy,
            "purpose": "local_preview_only",
            "included": ["limitations"]
            + (
                ["synthetic_conditions", "authorized_comparison"]
                if policy == "synthetic"
                else []
            ),
            "withheld": ["originals", "run_identity", "execution", "neutral_inputs"],
            "verifiable_run": False,
            "replayable": False,
            "publication_authorized": False,
            "members": {"summary.html": digest(summary)},
        }
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            stage = Path(tmp) / "preview"
            stage.mkdir()
            for key, b in [
                ("summary.html", summary),
                ("share-manifest.json", encoded(share)),
            ]:
                (stage / key).write_bytes(b)
                if (stage / key).read_bytes() != b:
                    raise OSError()
            if dest.exists() or dest.is_symlink():
                raise FileExistsError()
            stage.rename(dest)
        op.update(status="previewed", share_id=share["share_id"])
    except (OSError, Stopped, KeyboardInterrupt) as exc:
        reject(op, exc)
    return op


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("folder")
    for flag in ("expected-sha256", "output-dir", "policy"):
        parser.add_argument("--" + flag, action="append", required=flag != "policy")
    args = vars(parser.parse_args())
    for key, value in args.items():
        if isinstance(value, list):
            if len(value) != 1:
                parser.error("Repeated option")
            args[key] = value[0]
    result = preview(**args)
    print(json.dumps(result, ensure_ascii=True))
    return {**EXIT, "previewed": 0}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
