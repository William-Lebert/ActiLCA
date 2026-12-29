"""Strict local PiezoLCA 2.7.0 adapter. No provider imports or result cache."""

import json
import math
import sys

from ._process import capture
from ._snapshot import inventory
from .exchange import digest
from .provider import ENTRY, Stopped, document, registration

# Reproduce from the pinned A13 only, using tools/native_cases.py.
VARIANTS = {
    "dd56f4b290832a7c7a7b6519f179e4b55b4d532727e045b4d3234ba134ec86e2": "criterion",
    "89f7de14c36641f34da14b6da53304fcadf3051cc176028832f0990c93eddcef": "two",
    "70aa943a19978270c6f9abbf38032368e793adcddc9e8bc98e808f9c44e07430": "reordered",
    "b772f523229688a4ece52e5a7b419c3c10a3eb8b8ff97498fa83fe2723ca922e": "shared",
}
DIFFERENCE = "ppc_minus_pc_kwh_per_m3"
ARTIFACTS = ("foreground-report.json", "inventory.csv", "inventory.csv.manifest.json")
FILES = {
    "methods.md",
    "artifacts/foreground.json",
    *("artifacts/" + n for n in ARTIFACTS),
}


def select(batch, requested):
    """Check all declarations. Reusing one explicit control is allowed."""
    cases = [c["id"] for c in batch["cases"]]
    if len({key.casefold() for key in cases}) != len(cases):
        raise Stopped("duplicate_case")
    pairs = {}
    members = set()
    for pair in batch["pairs"]:
        name = pair["id"]
        pc, ppc = pair["pc"], pair["ppc"]
        if (
            pc not in cases
            or ppc not in cases
            or pc == ppc
            or name in pairs
            or (pc, ppc) in members
        ):
            raise Stopped("ambiguous_pair")
        members.add((pc, ppc))
        pairs[name] = pair
    if not isinstance(requested, str) or requested not in pairs:
        raise Stopped("pair_mismatch")
    return pairs[requested]


def require(ok, reason):
    if not ok:
        raise Stopped(reason, "io_error")


def same(a, b):
    # JSON object order is irrelevant. Unlike Python equality, this distinguishes
    # booleans from integers and decimal values from integer counts.
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(
        b, sort_keys=True, allow_nan=False
    )


def call(root, work, name, args, timeout, report):
    step = {"step": name}
    report["stage"] = name
    report["steps"].append(step)
    argv = [sys.executable, "-B", "-s", "-S", str(root / ENTRY), *map(str, args)]
    folder = work / name
    try:
        raw = capture(argv, folder, timeout, step)
    finally:
        if "pid" in step:
            report["native_executed"] = True
    code = step["exit_code"]
    if code:
        # Exit 2 may carry full case diagnostics. Exit 1 may have stderr only.
        if raw:
            try:
                failed = document(raw, output=True)
            except Stopped:
                step["diagnostic_json"] = False
            else:
                count = failed.get("failure_count")
                if type(count) is int:
                    step["failure_count"] = count
                if failed.get("status") == "complete_with_failures":
                    step["native_status"] = "complete_with_failures"
        status = "invalid" if name == "preflight" and code == 2 else "io_error"
        raise Stopped("native_step_failed", status)
    return document(raw, output=True)


def preflight(reply, batch, sha):
    expected = [
        {"id": c["id"], "status": "pass", "input_sha256": c["sha256"]}
        for c in batch["cases"]
    ]
    require(
        same(
            reply,
            {
                "schema_version": "piezolca.foreground-batch-preflight/1",
                "manifest_sha256": sha,
                "case_count": len(expected),
                "failure_count": 0,
                "cases": expected,
            },
        ),
        "preflight_mismatch",
    )


def read(path):
    return document(path.read_bytes(), output=True)


def verified(reply):
    return (
        isinstance(reply, dict)
        and reply.get("status") == "hashes_match"
        and type(reply.get("verified_files")) is int
        and reply["verified_files"] == len(FILES)
    )


def check_case(folder, case, result, source):
    cid = case["id"]
    blob = (source / case["input"]).read_bytes()
    original = document(blob, output=True)
    saved = folder / cid
    delivery = saved / "delivery"
    manifest = read(delivery / "delivery-manifest.json")
    entries = manifest["files"]
    require(
        result["id"] == cid
        and result["status"] == "pass"
        and result["input_sha256"] == case["sha256"] == digest(blob)
        and result["delivery"] == cid + "/delivery"
        and result["delivery_status"] == "review_required"
        and verified(result["verification"]),
        "case_mismatch",
    )
    require(
        manifest["schema_version"] == "piezolca.research-delivery/2"
        and manifest["case_id"] == cid
        and manifest["input_name"] == case["input"]
        and manifest["license_note"] == case["license_note"]
        and manifest["input_sha256"] == case["sha256"]
        and manifest["status"] == "review_required"
        and entries.keys() == FILES,
        "delivery_identity",
    )
    require(
        (saved / "input" / case["input"]).read_bytes() == blob
        and entries["artifacts/foreground.json"] == case["sha256"],
        "retained_input",
    )
    for name, sha in entries.items():
        require(digest((delivery / name).read_bytes()) == sha, "delivery_file")
    for name in ARTIFACTS:
        require(
            digest((saved / name).read_bytes()) == entries["artifacts/" + name],
            "case_artifact",
        )
    route = result["route"]
    require(
        route["run_id"] == original["run_id"]
        and route["mode"] == original["mode"]
        and route["context"]["evidence_scope"]
        == original["service"]["evidence_scope"]
        == "synthetic",
        "route_identity",
    )


def check_pair(declared, pair, by_id):
    require(all(pair[k] == v for k, v in declared.items()), "pair_binding")
    require(
        pair["measured_savings_claim_permitted"] is False
        and pair["environmental_ranking_permitted"] is False,
        "permission_conflict",
    )
    left, right = (by_id[pair[key]]["route"] for key in ("pc", "ppc"))
    if pair["status"] == "operating_difference_evaluated":
        require(
            (left["mode"], right["mode"]) == ("PC", "PPC")
            and left["run_id"] != right["run_id"]
            and same(left["context"], right["context"])
            and same(left["functional_unit"], right["functional_unit"])
            and pair["evidence_scope"] == "synthetic"
            and pair["issues"] == [],
            "comparison_conflict",
        )
        for route in (left, right):
            require(
                route["operating_metering_status"] == "complete"
                and all(
                    type(route[key]) in (int, float) and math.isfinite(route[key])
                    for key in (
                        "qualifying_water_m3",
                        "operating_electricity_kwh",
                        "operating_electricity_kwh_per_m3",
                    )
                )
                and route["qualifying_water_m3"] > 0,
                "route_quantities",
            )
        require(
            type(pair[DIFFERENCE]) in (float, int) and math.isfinite(pair[DIFFERENCE]),
            "difference_invalid",
        )
    else:
        require(
            pair["status"] in ("not_comparable", "not_evaluated")
            and pair[DIFFERENCE] is None
            and isinstance(pair["issues"], list)
            and pair["issues"],
            "restricted_comparison",
        )


def summary(result, folder, manifest, batch, sha):
    require(
        result.keys()
        == {
            "schema_version",
            "manifest_sha256",
            "lcia_status",
            "failure_count",
            "cases",
            "comparability",
        }
        and result["schema_version"] == "piezolca.foreground-batch-result/2"
        and result["manifest_sha256"] == sha
        and result["lcia_status"] == "NOT_RUN"
        and same(result["failure_count"], 0)
        and len(result["cases"]) == len(batch["cases"]),
        "batch_contract",
    )
    require(
        (folder / "batch-input.json").read_bytes() == manifest.read_bytes()
        and same(read(folder / "summary.json"), result),
        "batch_files",
    )
    cases = {}
    for case, item in zip(batch["cases"], result["cases"], strict=True):
        check_case(folder, case, item, manifest.parent)
        cases[case["id"]] = item
    pairs = result["comparability"]["pairs"]
    require(len(pairs) == len(batch["pairs"]), "pair_count")
    for declared, pair in zip(batch["pairs"], pairs, strict=True):
        check_pair(declared, pair, cases)
    return cases, {p["id"]: p for p in pairs}


def evidence(reply, result):
    require(
        same(
            reply,
            {
                "status": "complete",
                "manifest_sha256": result["manifest_sha256"],
                "case_count": len(result["cases"]),
                "failure_count": 0,
                "summary": result,
            },
        ),
        "incomplete_evidence",
    )


def calculate(work, config, root, relative, batch, timeout, report):
    """Keep the batch private until all five calls and both deliveries agree."""
    source = work / "source"
    manifest = source / relative
    sha = report["manifest_sha256"]
    folder = work / "batch-output"
    selected = select(batch, report["pair_id"])

    def bound():
        current, path = registration(config)
        require(current == report["provider"] and path == root, "provider_changed")
        require(
            not source.is_symlink() and inventory(source) == report["snapshot"],
            "snapshot_changed",
        )

    def run(name, *args):
        report["stage"] = name
        bound()
        result = call(root, work, name, args, timeout, report)
        bound()
        return result

    try:
        response = run("preflight", "preflight-batch", manifest)
        preflight(response, batch, sha)
        report["last_completed"] = "preflight"
        require(not folder.exists() and not folder.is_symlink(), "batch_output_exists")
        result = run("batch", "batch", manifest, "--output-dir", folder)
        require(not folder.is_symlink(), "invalid_batch_path")
        files = inventory(folder)
        cases, pairs = summary(result, folder, manifest, batch, sha)
        report["last_completed"] = "batch"
        checked = run("verify-batch", "verify-batch", folder, "--evidence")
        evidence(checked, result)
        report["last_completed"] = "verify-batch"
        deliveries = {}
        for side in ("pc", "ppc"):
            cid = selected[side]
            step = "verify-" + side
            target = folder / cid / "delivery"
            reply = run(step, "verify-delivery", target)
            args = json.loads((work / step / "argv.json").read_bytes())
            require(
                args[-2:] == ["verify-delivery", str(target)]
                and verified(reply)
                and same(reply, cases[cid]["verification"]),
                "delivery_receipt",
            )
            report["steps"][-1]["case_id"] = cid
            deliveries[cid] = digest((target / "delivery-manifest.json").read_bytes())
            report["last_completed"] = step
        require(
            not folder.is_symlink() and inventory(folder) == files, "batch_modified"
        )
        for step in report["steps"]:
            directory = work / step["step"]
            for item, file in (
                ("argv", "argv.json"),
                ("stdout", "stdout.bin"),
                ("stderr", "stderr.bin"),
            ):
                path = directory / file
                require(
                    not path.is_symlink()
                    and digest(path.read_bytes()) == step[item + "_sha256"],
                    "step_evidence_changed",
                )
            require(
                json.loads((directory / "cwd.json").read_bytes()) == str(directory),
                "step_directory",
            )
        report["native_files"] = files
        report["delivery_manifests"] = deliveries
        return scientific_result(batch, selected, cases, pairs)
    except (
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        ValueError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise Stopped("native_protocol", "io_error") from exc


def scientific_result(batch, selected, cases, pairs):
    ids = [selected[s] for s in ("pc", "ppc")]
    return {
        "origin": "piezolca.foreground-batch-result/2",
        "lcia_status": "NOT_RUN",
        "pair": pairs[selected["id"]],
        "unit": "kWh/m3",
        "delivery_status": "review_required",
        "shared_case_ids": [
            cid
            for cid in ids
            if sum(cid in (p["pc"], p["ppc"]) for p in batch["pairs"]) > 1
        ],
        "routes": {cid: cases[cid]["route"] for cid in ids},
    }
