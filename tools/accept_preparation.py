"""Explicit offline receiver test with a locked, read-only release tree.

Run under the installed candidate interpreter. No provider code is executed.
The optional inputs are the distributed synthetic A13 example only.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import actilca


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, name):
    if not condition:
        raise AssertionError(name)


def write(path, obj):
    path.write_bytes((json.dumps(obj, indent=2) + "\n").encode())


def check(source, work, neutral):
    work.mkdir()
    cli = Path(sys.executable).with_name(
        "actilca.exe" if os.name == "nt" else "actilca"
    )
    module = [sys.executable, "-I", "-B", "-m", "actilca"]
    cfg = work / "local.json"
    registration = {
        "schema_version": "actilca.provider/1",
        "provider_ref": "piezo-270-local",
        "version": "2.7.0",
        "commit": "3173b507dfae048765da70c382cd39fcedeb70ee",
        "python": sys.executable,
        "source_root": str(source),
    }
    write(cfg, registration)
    logs = []

    def invoke(cmd, rc=0):
        p = subprocess.run(cmd, capture_output=True, cwd=work, check=False, timeout=60)
        require(p.returncode == rc and not p.stderr, (p.returncode, p.stderr[:300]))
        reply = json.loads(p.stdout)
        require(reply["software_version"] == actilca.__version__, "version drift")
        require(not reply["native_executed"], "unexpected native run")
        require(str(work) not in json.dumps(reply), "local path disclosed")
        logs.append(reply)
        return reply

    provider = invoke([cli, "provider", "check", "--config", cfg])
    require(provider == actilca.check_provider(cfg), "provider API mismatch")
    require(
        provider["status"] == "checked" and provider["file_count"] == 67, "locked tree"
    )
    inputs = work / "合成 输入"
    inputs.mkdir()
    example = (
        source
        / "piezocatalysis-lca-modeling/assets/examples/synthetic-paired-water-service"
    )
    for file in ["paired-batch.json", "paired-batch-pc.json", "paired-batch-ppc.json"]:
        shutil.copyfile(example / file, inputs / file)
    req = inputs / "request.json"
    request = {
        "schema_version": "actilca.run-request/1",
        "study_id": "A13",
        "operation": "paired_water",
        "provider_ref": "piezo-270-local",
        "profile": "qualified_water",
        "input": {
            "manifest": "paired-batch.json",
            "sha256": "2a86776c6f96304877cfff41169ad66b675a40a30fa96b82d5745fda35c3e95d",
            "pair_id": "pair-1",
        },
        "timeout_s": 120,
    }
    write(req, request)
    for f in inputs.iterdir():
        f.chmod(0o444)

    def hashes(folder):
        return {
            p.relative_to(folder).as_posix(): sha(p)
            for p in folder.rglob("*")
            if p.is_file()
        }

    initial = hashes(inputs)
    cmd = ["run", req, "--config", cfg, "--output-dir"]
    first = work / "第一 轮"
    runs = [
        invoke([cli, *cmd, first, "--prepare-only"]),
        invoke([*module, *cmd, work / "第二 轮", "--prepare-only"]),
        actilca.run_study(
            req, config=cfg, output_dir=work / "第三 轮", prepare_only=True
        ),
    ]
    require(len({r["run_id"] for r in runs}) == 3, "run identity reused")
    for item in runs:
        require(
            item["status"] == "prepared" and item["snapshot"] == initial, "input drift"
        )
        require(
            item["cases"] == runs[0]["cases"] and item["provider"] == provider,
            "binding",
        )
        require(
            item["scientific_result"] is None and not item["native_executed"],
            "unsupported claim",
        )
        require([s["exit_code"] for s in item["steps"]] == [0, 0], "step failed")
    original = hashes(first)

    def rejected(args, rc, reason):
        report = invoke([cli, *args], rc)
        require(report["issues"][0]["code"] == reason, report["issues"])

    rejected([*cmd, first, "--prepare-only"], 1, "FileExistsError")
    blocked = work / "blocked"
    rejected(
        ["run", req, "--config", work / "absent", "--output-dir", blocked],
        3,
        "configuration_missing",
    )
    rejected([*cmd, first / "nested", "--prepare-only"], 2, "cross_run_path")
    old = first / "evidence/source/request.json"
    rejected(
        ["run", old, "--config", cfg, "--output-dir", blocked, "--prepare-only"],
        2,
        "cross_run_path",
    )
    for key, value, reason in [
        ("version", "main", "unsupported_provider"),
        ("version", "2.7.1", "unsupported_provider"),
        ("schema_version", "future", "unsupported_provider"),
        ("entry", str(req), "unexpected_fields"),
        ("python", str(req), "unregistered_interpreter"),
        ("python", str(work / "missing"), "interpreter_missing"),
        ("source_root", str(work / "missing"), "entry_missing"),
    ]:
        write(cfg, {**registration, key: value})
        rejected([*cmd, blocked], 3 if reason.endswith("_missing") else 2, reason)

    # Change an auxiliary file without changing the entry point or the version.
    scripts = Path("piezocatalysis-lca-modeling/scripts")
    copy = work / "altered"
    shutil.copytree(source / scripts, copy / scripts)
    write(cfg, {**registration, "source_root": str(copy)})
    for file in ["workflow_state.py", "piezolca.py"]:
        target = copy / scripts / file
        target.chmod(0o600)
        target.write_bytes((source / scripts / file).read_bytes() + b"\n# altered\n")
        rejected([*cmd, blocked], 2, "source_mismatch")
        target.write_bytes((source / scripts / file).read_bytes())
    write(cfg, registration)
    require(not blocked.exists() and original == hashes(first), "output pollution")
    require(initial == hashes(inputs), "original input modified")

    # Independent existing exchange/1 review. It is never supplied to run_study.
    controls = []
    for i, job in enumerate(runs):
        folder = work / f"review-{i}"
        receipt = actilca.review_file(
            neutral / "source.json", spec=neutral / "review.json", output_dir=folder
        )
        require(receipt["status"] == "reviewed", receipt["status"])
        data = json.loads((folder / "result.json").read_bytes())
        require(
            data["total_difference"]["value"] == "0.05"
            and data["batch_energy_difference"]["value"] == "-0.2",
            "A13 control",
        )
        rejected([*cmd, folder / "nested", "--prepare-only"], 2, "cross_run_path")
        require(
            actilca.verify_package(folder, manifest_sha256=receipt["manifest_sha256"]),
            "review disturbed",
        )
        controls.append(
            {
                "prepared_id": job["run_id"],
                "neutral_control_sha256": sha(folder / "result.json"),
            }
        )
    require(
        len({r["neutral_control_sha256"] for r in controls}) == 1,
        "nonrepeatable control",
    )
    write(
        work / "receiver.json",
        {
            "software_version": actilca.__version__,
            "runs": runs,
            "separate_controls": controls,
            "operations": logs,
            "status": "PASS",
        },
    )
    print(
        f"PASS {actilca.__version__}, three preparations, separate exchange/1 controls, no native execution"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    check(
        args.source_root.resolve(),
        args.output_dir.absolute(),
        Path(__file__).resolve().parents[1] / "examples/review/14-water",
    )
