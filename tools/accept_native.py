"""Exercise the installed adapter on the pinned synthetic fixture and damaged copies.

Run in a fresh private directory. Never enable alternate input pins in the product.
The isolated rejection probes exercise the real native subprocess and parser.
"""

import argparse
import copy
import hashlib
import json
import math
import runpy
import shutil
import sys
from pathlib import Path
from unittest.mock import patch

import actilca
from actilca import _native as native
from actilca import provider
from actilca._snapshot import inventory
from actilca.exchange import digest, encoded
from actilca.run import REQUEST


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def load(path):
    return json.loads(path.read_bytes())


def save(path, data):
    path.write_bytes((json.dumps(data, indent=2) + "\n").encode())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def denied(func, *args):
    try:
        func(*args)
    except provider.Stopped as exc:
        return exc.reason
    raise AssertionError(f"{func.__name__} accepted an invalid operation")


def request(inputs, pair="pair-1"):
    path = inputs / ("request-" + pair + ".json")
    manifest = inputs / "paired-batch.json"
    save(
        path,
        dict(
            REQUEST,
            input={"manifest": manifest.name, "sha256": sha(manifest), "pair_id": pair},
            timeout_s=120,
        ),
    )
    return path


def check_rewritten_stream(work):
    # Alter a disposable copy only. Even a fresh set of matching hashes must
    # not authorize a diagnostic on a step that should have been silent.
    dest = work / "rewritten-stream"
    shutil.copytree(work / "normal", dest)
    root = load(dest / "run.json")
    core = load(dest / "native.json")
    name = "evidence/preflight/stderr.bin"
    (dest / name).write_bytes(b"unexpected diagnostic")
    item = root["members"][name]
    item.update(bytes=(dest / name).stat().st_size, sha256=sha(dest / name))
    core["steps"][2]["stderr_sha256"] = item["sha256"]
    del core["run_manifest_sha256"]
    root["native_projection_sha256"] = digest(encoded(core))
    (dest / "run.json").write_bytes(encoded(root))
    core["run_manifest_sha256"] = sha(dest / "run.json")
    (dest / "native.json").write_bytes(encoded(core))
    op = actilca.verify_run(dest)
    require(
        op["file_integrity"] == "matched"
        and op["status"] == "io_error"
        and op["issues"][0]["code"] == "unexpected_step_diagnostic",
        op,
    )


def check(root, work):
    work.mkdir()
    cfg = work / "local.json"
    save(cfg, dict(provider.PIN, python=sys.executable, source_root=str(root)))
    info = actilca.check_provider(cfg)
    require(info["status"] == "checked" and not info["native_executed"], info)
    seed = (
        root
        / "piezocatalysis-lca-modeling/assets/examples/synthetic-paired-water-service"
    )
    variant = work / "variants"
    runpy.run_path(str(Path(__file__).with_name("native_cases.py")))["create"](
        seed, variant
    )
    main = work / "original"
    main.mkdir()
    for src in seed.glob("paired-batch*.json"):
        shutil.copyfile(src, main / src.name)
    log = {}

    def trial(label, inputs, pair="pair-1", status="native_verified"):
        result = actilca.run_study(
            request(inputs, pair), config=cfg, output_dir=work / label
        )
        save(work / (label + ".json"), result)
        log[label] = [result["status"], result["stage"], result["issues"]]
        require(result["status"] == status, (label, log[label]))
        if status == "native_verified":
            checked = actilca.verify_run(
                work / label, expected_sha256=result["run_manifest_sha256"]
            )
            require(
                checked["status"] == "verified"
                and not checked["native_executed"]
                and checked["root_match"] == "matched",
                label,
            )
            decision = result["water_comparison"]
            water = work / label / "evidence/water"
            require(
                decision["consistent"] and decision["run_id"] == result["run_id"], label
            )
            for name in ("origins", "calculation", "comparison"):
                require(
                    hashlib.sha256((water / (name + ".json")).read_bytes()).hexdigest()
                    == decision[name + "_sha256"],
                    label,
                )
            restricted = decision["local_status"] != "comparable"
            for name in ("source.json", "review.json"):
                require((water / name).is_file() != restricted, label)
            expected = (
                (None, None)
                if restricted
                else ("0.05", "-0.2")
                if pair == "pair-1"
                else ("-0.2", "-0.3")
            )
            require(
                (
                    decision["service_difference_kwh_per_m3"],
                    decision["batch_difference_kwh"],
                )
                == expected,
                label,
            )
            require(
                result["native_executed"]
                and [step["exit_code"] for step in result["steps"]] == [0] * 7,
                label,
            )
        else:
            require(
                result["scientific_result"] is None
                and not (work / label / "native.json").exists(),
                label,
            )
        return result

    original = trial("normal", main)
    check_rewritten_stream(work)
    folder = work / "normal/evidence/batch-output"
    baseline = inventory(folder)
    manifest = main / "paired-batch.json"
    batch = load(manifest)
    result = load(folder / "summary.json")
    for kind in ("two", "reordered", "shared", "criterion"):
        for num in [1] if kind == "criterion" else [1, 2]:
            pair = f"pair-{num}"
            label = kind + str(num)
            reply = trial(label, variant / kind, pair)
            science = reply["scientific_result"]
            actual = science["pair"]
            require(reply["variant"] == kind and actual["id"] == pair, label)
            if kind == "criterion":
                require(
                    reply["water_comparison"]["local_status"] == "not_comparable"
                    and actual["status"] == "not_comparable"
                    and actual[native.DIFFERENCE] is None
                    and actual["issues"]
                    == [
                        {
                            "field": "criterion_mg_per_l",
                            "status": "mismatch",
                            "pc": "3",
                            "ppc": "31/10",
                        }
                    ],
                    label,
                )
                continue
            pc = "PC2" if num == 2 and kind != "shared" else "PC"
            ppc = "PPC2" if num == 2 else "PPC"
            require(
                (actual["pc"], actual["ppc"]) == (pc, ppc)
                and set(science["routes"]) == {pc, ppc},
                label,
            )
            require(
                science["shared_case_ids"] == (["PC"] if kind == "shared" else []),
                label,
            )
            require(
                math.isclose(
                    actual[native.DIFFERENCE],
                    0.05 if num == 1 else -0.2,
                    rel_tol=1e-9,
                    abs_tol=1e-12,
                ),
                label,
            )
            require(len(reply["cases"]) == (3 if kind == "shared" else 4), label)

    def isolated(label, inputs):
        dest = work / label
        dest.mkdir()
        source = dest / "source"
        shutil.copytree(inputs, source)
        m = source / manifest.name
        report = provider.receipt("isolated-probe")
        report.update(
            provider=info,
            steps=[],
            last_completed=None,
            pair_id="pair-1",
            snapshot=inventory(source),
            manifest_sha256=sha(m),
        )
        try:
            report["result"] = native.calculate(
                dest, cfg, root, m.name, load(m), 120, report
            )
        except provider.Stopped as exc:
            provider.reject(report, exc)
        save(dest / "probe.json", report)
        log[label] = [report["last_completed"], report["issues"]]
        return report

    stale = work / "stale"
    shutil.copytree(variant / "criterion", stale)
    shutil.copyfile(manifest, stale / manifest.name)
    local = trial("stale-local", stale, status="invalid")
    require(
        not local["steps"] and local["issues"][0]["code"] == "case_digest_mismatch",
        local,
    )
    refused = isolated("stale-provider", stale)
    fail = load(work / "stale-provider/preflight/stdout.bin")
    require(
        len(refused["steps"]) == 1
        and refused["steps"][0]["exit_code"] == 2
        and fail["failure_count"] == 1
        and [c["status"] for c in fail["cases"]] == ["pass", "failed"]
        and fail["cases"][1]["expected_input_sha256"] == batch["cases"][1]["sha256"]
        and fail["cases"][1]["input_sha256"] == sha(stale / "paired-batch-ppc.json"),
        "D13",
    )

    def direct(label, *args, exit_code):
        dest = work / label
        dest.mkdir()
        operation = provider.receipt("isolated-native")
        operation.update(steps=[])
        try:
            native.call(root, dest, "probe", args, 120, operation)
        except provider.Stopped as exc:
            provider.reject(operation, exc)
        save(dest / "operation.json", operation)
        step = operation["steps"][0]
        log[label] = [step["exit_code"], operation["issues"]]
        require(step["exit_code"] == exit_code, (label, step))
        return dest / "probe"

    for kind in ("partial", "other-fails", "same-mode", "same-run", "reverse"):
        inputs = work / ("input-" + kind)
        shutil.copytree(variant / "two" if kind == "other-fails" else main, inputs)
        m = inputs / manifest.name
        spec = load(m)
        case = spec["cases"][0 if kind == "same-mode" else -1]
        path = inputs / case["input"]
        content = load(path)
        if kind == "same-mode":
            content["mode"] = "PPC"
        elif kind == "same-run":
            content["run_id"] = "SYN-PC-01"
        elif kind == "reverse":
            spec["pairs"][0].update(pc="PPC", ppc="PC")
        else:
            del content["run_id"]
        save(path, content)
        case["sha256"] = sha(path)
        save(m, spec)
        report = isolated(kind, inputs)
        output = work / kind / "batch-output"
        data = load(output / "summary.json")
        if kind in ("partial", "other-fails"):
            require(
                [step["exit_code"] for step in report["steps"]] == [0, 2]
                and report["status"] == "io_error"
                and report["steps"][1]["failure_count"] == 1
                and data["failure_count"] == 1
                and data["cases"][-1]["status"] == "failed"
                and all(c["status"] == "pass" for c in data["cases"][:-1])
                and sha(output / "batch-failures.json")
                == data["failure_records_sha256"],
                kind,
            )
            proof = direct(
                kind + "-recheck", "verify-batch", output, "--evidence", exit_code=2
            )
            require(
                load(proof / "stdout.bin")["status"] == "complete_with_failures", kind
            )
        else:
            pair = report["result"]["pair"]
            require(
                pair["status"] == "not_comparable" and pair[native.DIFFERENCE] is None,
                kind,
            )

    legacy = work / "legacy"
    shutil.copytree(main, legacy)
    m = legacy / manifest.name
    save(m, {"schema_version": "piezolca.foreground-batch/1", "cases": batch["cases"]})
    require(
        trial("old-input", legacy, status="invalid")["issues"][0]["code"]
        == "unsupported_manifest",
        "old",
    )
    old = direct(
        "old-result", "batch", m, "--output-dir", work / "old-data", exit_code=2
    )
    v1 = load(old / "stdout.bin")
    require(v1["schema_version"] == "piezolca.foreground-batch-result/1", "/1")
    v2 = dict(v1, schema_version=result["schema_version"])
    save(m, dict(load(m), schema_version="piezolca.foreground-batch/2"))
    require(not trial("false-input", legacy, status="invalid")["steps"], "fake /2")
    for i, wrong in enumerate(
        [v1, v2, {k: v for k, v in result.items() if k != "comparability"}]
    ):
        log[f"bad-format-{i}"] = denied(
            native.summary, wrong, folder, manifest, batch, sha(manifest)
        )

    short = direct("simple", "verify-batch", folder, exit_code=0)
    reply = load(short / "stdout.bin")
    require(reply["status"] == "complete" and "summary" not in reply, "brief proof")
    log["short"] = denied(native.evidence, reply, result)
    original_call = native.call

    # Inject one fault at the native boundary of a fresh real job. The installed
    # package has no fixture override, unsafe CLI option or failure toggle.
    def damage(name, workdir, args, reply, fault):
        batch_folder = workdir / "batch-output"
        if name == "preflight":
            if fault == "lost-snapshot":
                (workdir / "source/paired-batch-ppc.json").unlink()
            if fault.startswith("pre-"):
                if fault == "pre-id":
                    reply["cases"][0]["id"] = "x"
                elif fault == "pre-sha":
                    reply["cases"][1]["input_sha256"] = "0" * 64
                elif fault == "pre-count":
                    reply["case_count"] = 3
                else:
                    reply["failure_count"] = False
        if name == "batch":
            if fault == "file-count":
                save(batch_folder / "summary.json", dict(reply, failure_count=1))
            if fault == "bad-route":
                reply["cases"][0]["route"]["run_id"] = "alien"
            if fault == "wrong-id":
                reply["cases"][1]["id"] = "PC"
            if fault == "relax":
                reply["comparability"]["pairs"][0][
                    "environmental_ranking_permitted"
                ] = True
        if name == "verify-batch" and fault.startswith("nested-"):
            inner = reply["summary"]
            if fault == "nested-case":
                inner["cases"][0]["id"] = "PPC"
            else:
                key, value = {
                    "nested-mode": ("pc", "PPC"),
                    "nested-permission": ("measured_savings_claim_permitted", True),
                    "nested-status": ("status", "not_comparable"),
                }[fault]
                inner["comparability"]["pairs"][0][key] = value
        if name == "verify-ppc" and fault == "raw-stream":
            (workdir / "preflight/stdout.bin").write_bytes(b"stale")
        return reply

    damaged = {
        "missing-case": "PPC/input/paired-batch-ppc.json",
        "missing-retained": "PPC/delivery/artifacts/foreground.json",
        "missing-manifest": "PPC/delivery/delivery-manifest.json",
        "change-delivery": "PPC/delivery/artifacts/inventory.csv",
        "change-batch": "PPC/inventory.csv",
        "other-summary": "summary.json",
    }

    def inject(fault):
        def faulty(archive, directory, name, args, timeout, report):
            if name == "verify-batch" and fault in damaged:
                path = directory / "batch-output" / damaged[fault]
                record = {"path": damaged[fault], "before": sha(path)}
                if fault.startswith("missing"):
                    path.unlink()
                elif fault == "other-summary":
                    shutil.copyfile(
                        work / "criterion1/evidence/batch-output/summary.json", path
                    )
                else:
                    path.write_bytes(path.read_bytes() + b"\n")
                record["after"] = sha(path) if path.exists() else None
                save(directory / "injected.json", record)
            if name == "verify-ppc" and fault == "twice":
                args = ("verify-delivery", directory / "batch-output/PC/delivery")
            if name == "verify-pc" and fault == "swap":
                args = ("verify-delivery", directory / "batch-output/PPC/delivery")
            reply = original_call(archive, directory, name, args, timeout, report)
            return damage(name, directory, args, reply, fault)

        return faulty

    for fault in [
        *damaged,
        "pre-id",
        "pre-sha",
        "pre-count",
        "pre-bool",
        "lost-snapshot",
        "wrong-id",
        "bad-route",
        "relax",
        "file-count",
        "twice",
        "swap",
        "nested-case",
        "nested-mode",
        "nested-permission",
        "nested-status",
        "raw-stream",
    ]:
        with patch.object(native, "call", inject(fault)):
            rejected = trial(fault, main, status="io_error")
        names = [s["step"] for s in rejected["steps"]]
        expected_stage = "verify-batch"
        if fault == "lost-snapshot":
            require(rejected["issues"][0]["code"] == "snapshot_changed", fault)
        if fault.startswith("pre-") or fault == "lost-snapshot":
            expected_stage = "preflight"
            require("batch" not in names, fault)
        if fault in ("wrong-id", "bad-route", "relax", "file-count"):
            expected_stage = "batch"
        if fault in ("twice", "raw-stream", "swap"):
            expected_stage = "verify-pc" if fault == "swap" else "verify-ppc"
        require(rejected["stage"] == expected_stage, (fault, rejected["issues"]))
        if fault in damaged:
            require(rejected["steps"][-1]["exit_code"] == 1, fault)
            bad = work / fault / ".incomplete"
            require((bad / "verify-batch/stderr.bin").stat().st_size > 0, fault)
            direct(
                fault + "-pc",
                "verify-delivery",
                bad / "batch-output/PC/delivery",
                exit_code=0,
            )

    # Only signed-off registrations reach the public ID resolver. Exercise the
    # resolver separately on ambiguous in-memory declarations as well.
    for name, change in [
        ("null", {"pc": None}),
        ("same", {"pc": "PPC"}),
        ("missing", {"pc": "x"}),
    ]:
        wrong = copy.deepcopy(batch)
        wrong["pairs"][0].update(change)
        log[name] = denied(native.select, wrong, "pair-1")
    for key in ("cases", "pairs"):
        wrong = copy.deepcopy(batch)
        wrong[key].append(wrong[key][0])
        log["duplicate-" + key] = denied(native.select, wrong, "pair-1")
    duplicate = copy.deepcopy(batch)
    duplicate["pairs"].append(dict(batch["pairs"][0], id="pair-3"))
    log["duplicate-members"] = denied(native.select, duplicate, "pair-1")
    require(
        not trial("unknown-pair", main, "unknown", status="invalid")["steps"], "unknown"
    )
    recovered = trial("recovered", main)
    require(
        recovered["scientific_result"] == original["scientific_result"]
        and recovered["run_id"] != original["run_id"]
        and inventory(folder) == baseline,
        "recovery",
    )
    save(work / "checks.json", log)
    print("PASS", actilca.__version__, len(log), "native and rejection checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    options = parser.parse_args()
    check(options.source_root.absolute(), options.output_dir.absolute())
