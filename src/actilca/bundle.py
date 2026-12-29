"""Versioned A13 directories. Check saved bytes and reconstruct without a provider."""

import re
import uuid
from pathlib import Path

from . import __version__
from ._native import VARIANTS, require, same
from ._run_evidence import is_hash, read_tree, run_id, validate_execution
from ._run_report import reports
from .exchange import digest, encoded
from .provider import TREE, Stopped, document, receipt, reject
from .run import A13

FORMAT = "actilca.run-manifest/1"
ANCHOR = "run_manifest_sha256"


def _facts(core, files):
    selected = core["scientific_result"]["pair"]
    root = "evidence/source/"
    request = document(files[root + "request.json"])
    manifest = request["input"]["manifest"]
    data = document(files[root + manifest])
    base = manifest.rpartition("/")[0]
    case = next(c for c in data["cases"] if c["id"] == selected["ppc"])
    source = (base + "/" if base else "") + case["input"]
    criterion = document(files[root + source])["service"]["criterion"]
    decision = core["water_comparison"]
    return {
        "variant": core["variant"],
        "case_ids": [selected["pc"], selected["ppc"]],
        "case_hashes": {r["id"]: r["sha256"] for r in core["cases"]},
        "pair_id": selected["id"],
        "threshold": criterion["value"],
        "source": source,
        "manifest_sha256": core["manifest_sha256"],
        "request_sha256": core["request_sha256"],
        "input_sha256": document(files["evidence/water/calculation.json"])[
            "input_sha256"
        ],
        "specification_sha256": document(files["evidence/water/calculation.json"])[
            "spec_sha256"
        ],
        "comparison": decision["local_status"],
        "rule": decision["rule"],
        "provider_tree": core["provider"]["source_sha256"],
        "python_sha256": core["provider"]["python_sha256"],
    }


def _changes(parent, core, files):
    if parent is None:
        return None
    require(
        set(parent) == {"run_id", "sha256", "facts"}
        and run_id(parent["run_id"])
        and parent["run_id"] != core["run_id"]
        and is_hash(parent["sha256"]),
        "parent_binding",
    )
    before = parent["facts"]
    after = _facts(core, files)
    require(before.keys() == after.keys(), "parent_fields")
    registry = {A13: "original", **VARIANTS}
    variant = registry.get(before["manifest_sha256"])
    blocked = variant == "criterion"
    ids = before["case_ids"]
    require(
        variant is not None
        and before["variant"] == variant
        and before["rule"] == after["rule"]
        and before["provider_tree"] == TREE
        and before["comparison"] == ("not_comparable" if blocked else "comparable")
        and same(before["threshold"], 3.1 if blocked else 3)
        and before["pair_id"] in ("pair-1", "pair-2")
        and isinstance(ids, list)
        and len(ids) == 2
        and len(set(ids)) == 2
        and set(ids) <= before["case_hashes"].keys() <= {"PC", "PPC", "PC2", "PPC2"}
        and all(is_hash(h) for h in before["case_hashes"].values())
        and all(
            is_hash(before[k])
            for k in (
                "request_sha256",
                "input_sha256",
                "specification_sha256",
                "python_sha256",
            )
        )
        and re.fullmatch(
            r"(?:[a-zA-Z0-9._-]+/)*[a-zA-Z0-9._-]+\.json", before["source"]
        )
        and ".." not in before["source"].split("/"),
        "invalid_parent_facts",
    )
    changed = [k for k in after if not same(before[k], after[k])]
    if not changed:
        kind = "repeat"
    elif (
        before["case_ids"] != after["case_ids"] or before["pair_id"] != after["pair_id"]
    ):
        kind = "different_pair"
    elif before["threshold"] != after["threshold"]:
        kind = "threshold_changed"
    elif (
        before["case_hashes"] == after["case_hashes"]
        and before["variant"] != after["variant"]
    ):
        kind = "source_order_changed"
    else:
        kind = "inputs_or_execution_changed"
    # Never treat a changed goal as a numerical improvement or copy a former
    # permitted difference into a restricted report.
    return {
        "schema_version": "actilca.run-changes/1",
        "parent_run_id": parent["run_id"],
        "parent_sha256": parent["sha256"],
        "run_id": core["run_id"],
        "kind": kind,
        "comparison_before": before["comparison"],
        "comparison_after": after["comparison"],
        "changed_fields": changed,
        "threshold_change": {
            "from": before["threshold"],
            "to": after["threshold"],
            "unit": "mg/L",
            "location": after["source"] + "#/service/criterion/value",
            "impact": "service_definition_changed",
        }
        if kind == "threshold_changed"
        else None,
        "differences": {
            k: {"from": before[k], "to": after[k]}
            for k in changed
            if k not in ("service", "batch", "threshold")
        },
        "delta_between_studies": None,
    }


def _role(k):
    if k.startswith("evidence/"):
        return {
            "source": "input",
            "water": "reconstruction",
            "batch-output": "provider_output",
        }.get(k.split("/")[1], "private_execution")
    if k.startswith("review/"):
        return "neutral_review"
    return {
        ".actilca-run": "identifier",
        "index.html": "reading",
        "mapping.json": "provenance",
        "changes.json": "lineage",
    }[k]


def _manifest(core, files, parent):
    c = core["water_comparison"]
    p = core["provider"]
    return {
        "schema_version": FORMAT,
        "software_version": __version__,
        "study_id": core["study_id"],
        "run_id": core["run_id"],
        "parent": parent,
        "pair_id": core["pair_id"],
        "selected_pair": core["scientific_result"]["pair"],
        "scope": "synthetic_qualified_water_operating_electricity",
        "disclosure": "local_only",
        "cases": core["cases"],
        "request_sha256": core["request_sha256"],
        "manifest_sha256": core["manifest_sha256"],
        "provider": {
            k: p[k]
            for k in (
                "version",
                "commit",
                "source_sha256",
                "python_version",
                "python_sha256",
            )
        },
        "rule": c["rule"],
        "comparison": c["local_status"],
        "restrictions": c["issues"],
        "neutral_report": "included"
        if c["local_status"] == "comparable"
        else "withheld_due_to_incomparability",
        "native_projection_sha256": digest(encoded(core)),
        "members": {
            k: {
                "bytes": len(b),
                "sha256": digest(b),
                "role": _role(k),
                "disclosure": "local_only",
            }
            for k, b in sorted(files.items())
        },
    }


def _write(folder, name, blob):
    dest = folder / name
    dest.parent.mkdir(exist_ok=True)
    with dest.open("xb") as f:
        f.write(blob)
    require(dest.read_bytes() == blob, "output_write")


def seal(folder, core, parent):
    """Publish everything except the final receipt. It is the last commit point."""
    current = read_tree(folder)
    water = validate_execution(current, core)
    changes = _changes(parent, core, current)
    outputs = reports(core, water, changes)
    for name, blob in outputs.items():
        _write(folder, name, blob)
    current.update(outputs)
    root = encoded(_manifest(core, current, parent))
    _write(folder, "run.json", root)
    require(read_tree(folder) == {**current, "run.json": root}, "output_changed")
    return {**core, ANCHOR: digest(root)}


def _load(folder, expected, op):
    if expected is not None and not is_hash(expected):
        raise Stopped("invalid_root_digest")
    path = Path(folder)
    require(not path.is_symlink(), "linked_run")
    if not path.is_dir():
        raise Stopped("run_missing", "missing")
    names = {x.name for x in path.iterdir()}
    if not names.intersection(
        {"run.json", "native.json", "mapping.json", ".actilca-run"}
    ):
        raise Stopped("not_run_package")
    if ("prepared.json" in names or "failure.json" in names) and not names.intersection(
        {"run.json", "native.json", "mapping.json"}
    ):
        raise Stopped("not_completed_run")
    require(
        ".incomplete" not in names
        and "failure.json" not in names
        and "prepared.json" not in names,
        "incomplete_run",
    )
    files = read_tree(path)
    if expected is None and names == {".actilca-run", "native.json", "evidence"}:
        old = document(files["native.json"], output=True)
        if (
            old.get("software_version") == "0.3.0.dev3"
            and old.get("status") == "native_verified"
            and ANCHOR not in old
        ):
            require(
                old.get("native_executed") is True
                and files[".actilca-run"] == old["run_id"].encode()
                and files.get("evidence/water/comparison.json") is not None
                and digest(files["evidence/water/comparison.json"])
                == old["water_comparison"]["comparison_sha256"],
                "legacy_identity",
            )
            raise Stopped("dev3_no_run_manifest", "missing")
    require(
        {"run.json", "native.json", ".actilca-run"} <= names,
        "required_envelope_missing",
    )
    raw = files.pop("run.json")
    h = digest(raw)
    if expected is not None:
        op["root_match"] = "matched" if h == expected else "mismatch"
        require(h == expected, "external_root_mismatch")
    root = document(raw, output=True)
    require(
        isinstance(root.get("schema_version"), str)
        and isinstance(root.get("software_version"), str),
        "missing_or_invalid_format",
    )
    if root.get("schema_version") != FORMAT:
        raise Stopped("unsupported_run_schema")
    if root.get("software_version") != __version__:
        raise Stopped("unsupported_run_version")
    rec = files.pop("native.json")
    core = document(rec, output=True)
    require(encoded(core) == rec and core.pop(ANCHOR) == h, "receipt_mismatch")
    require(
        root["native_projection_sha256"] == digest(encoded(core)), "receipt_projection"
    )
    op["stage"] = "members"
    require(set(root["members"]) == files.keys(), "member_set")
    for key, blob in files.items():
        item = root["members"][key]
        require(
            item["sha256"] == digest(blob)
            and type(item["bytes"]) is int
            and item["bytes"] == len(blob),
            "member_bytes",
        )
    op["file_integrity"] = "matched"
    live = {
        k: v
        for k, v in files.items()
        if k == ".actilca-run" or k.startswith("evidence/")
    }
    op["stage"] = "reconstruction"
    water = validate_execution(live, core)
    op["provenance"] = "checked"
    op["stage"] = "report"
    parent = root["parent"]
    extra = reports(core, water, _changes(parent, core, live))
    require(files.keys() == live.keys() | extra.keys(), "report_set")
    for k, expected_blob in extra.items():
        if files[k] != expected_blob:
            op["affected_output"] = k
            raise Stopped("report_or_mapping_mismatch", "io_error")
    require(raw == encoded(_manifest(core, files, parent)), "root_semantics")
    op.update(
        run_manifest_sha256=h,
        assurance="internal_only" if expected is None else "retained_digest_matched",
        native_calls=0,
        historical_native_status=core["status"],
        historical_run_id=core["run_id"],
        parent_verification="recorded_only" if parent else "not_applicable",
        parent_run_id=parent["run_id"] if parent else None,
        reconstruction="matched"
        if core["water_comparison"]["local_status"] == "comparable"
        else "restriction_reproduced",
        comparison=core["water_comparison"]["local_status"],
        local_arithmetic="matched",
        publication="review_required",
        service_difference_kwh_per_m3=core["water_comparison"][
            "service_difference_kwh_per_m3"
        ],
        batch_difference_kwh=core["water_comparison"]["batch_difference_kwh"],
        restrictions=core["water_comparison"]["issues"],
        lcia="NOT_RUN",
        third_party="NOT_RUN",
        measured_savings_claim_permitted=False,
        environmental_ranking_permitted=False,
        status="verified",
        stage="verified",
    )
    return core, live


def _check(folder, expected):
    op = receipt("verify-run")
    op.update(
        operation_id=str(uuid.uuid4()),
        stage="envelope",
        root_match="not_provided" if expected is None else "unchecked",
        file_integrity="not_checked",
        provenance="not_checked",
        reconstruction="not_completed",
        local_arithmetic="not_checked",
        comparison=None,
        batch_difference_kwh=None,
        service_difference_kwh_per_m3=None,
    )
    try:
        core, live = _load(folder, expected, op)
        return op, core, live
    except Stopped as exc:
        if op["stage"] != "envelope" and exc.status != "io_error":
            exc = Stopped(exc.reason, "io_error")
        reject(op, exc)
    except (OSError, KeyboardInterrupt) as exc:
        reject(op, exc)
    except (
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        AttributeError,
        ArithmeticError,
        StopIteration,
        RecursionError,
        RuntimeError,
    ):
        reject(op, Stopped("invalid_run_evidence", "io_error"))
    op["recovery"] = {
        "dev3_no_run_manifest": "read_original_results_only_or_make_a_new_run",
        "run_missing": "supply_complete_directory",
        "invalid_root_digest": "supply_retained_digest",
        "unsupported_run_version": "use_matching_reader",
        "unsupported_run_schema": "use_matching_reader",
        "not_run_package": "select_full_run_directory",
    }.get(op["issues"][0]["code"], "restore_original_read_only_copy_and_verify")
    op["blocked_claims"] = ["total_difference", "batch_energy_difference"]
    return op, None, None


def verify_run(folder, *, expected_sha256=None):
    """Verify a saved run in memory. No native execution, provider lookup or writes."""
    return _check(folder, expected_sha256)[0]


def parent_record(folder, expected):
    op, core, files = _check(folder, expected)
    if core is None:
        raise Stopped(op["issues"][0]["code"], op["status"])
    return {"run_id": core["run_id"], "sha256": expected, "facts": _facts(core, files)}
