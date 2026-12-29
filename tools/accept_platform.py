"""Engineering-only collection. All inputs are public synthetic fixtures."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = "3173b507dfae048765da70c382cd39fcedeb70ee"
PRIOR = "800df2baa29fc76e4b00d3c922db59724e136721"
TREE = "d3fc8859f166b3624436d5ba2b93362a28a70806e4f3007681282d22ac5c44aa"
SUB = Path("piezocatalysis-lca-modeling")
MATRIX = {("Darwin", "3.11"), ("Windows", "3.11"), ("Linux", "3.11"), ("Linux", "3.12")}
RECORDS = (
    "commit",
    "wheel",
    "sha256",
    "inputs",
    "outputs",
    "invalid",
    "reviews",
    "domains",
)


def need(ok, detail):
    if not ok:
        raise ValueError(detail)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def save(path, data):
    path.write_bytes((json.dumps(data, indent=2) + "\n").encode())


def snapshot(root):
    return {
        f.relative_to(root).as_posix(): sha(f)
        for f in sorted(root.rglob("*"))
        if f.is_file()
    }


def bundle(kit):
    """The disposable receiver has no Git checkout, provider, or test answers."""
    (kit / "tools").mkdir(parents=True)
    shutil.copyfile(ROOT / "tools/accept.py", kit / "tools/accept.py")
    for name in ("domains", "valid", "invalid", "review"):
        src = ROOT / "examples" / name
        shutil.copytree(
            src, kit / "examples" / name, ignore=shutil.ignore_patterns("expected.json")
        )
    need(not list(kit.rglob("expected.json")), "reference file in kit")


def identity(report):
    return report["system"], ".".join(report["python"].split(".")[:2])


def compare(reports, commit, digest):
    need(
        len(reports) == 4 and {identity(r) for r in reports} == MATRIX,
        "receiver matrix",
    )
    for report in reports:
        need(report["commit"] == commit and report["sha256"] == digest, "candidate")
        need(
            report["status"] == "PASS"
            and report["provider"] == PIN
            and report["tree"] == TREE,
            "incomplete platform evidence",
        )
        need(
            len(report["denials"]) == 2
            and all(x in (1, 13, 101, 10013) for x in report["denials"]),
            "offline probes",
        )
        need(
            len(report["reviews"]) == 17
            and all(len(v) == 7 for v in report["reviews"].values()),
            "missing artifact",
        )
        for key in (*RECORDS, "science", "checks", "test_names", "scripts", "fixture"):
            need(report[key] == reports[0][key], (identity(report), key))
        print(
            identity(report),
            report["commit"],
            report["sha256"],
            len(report["test_names"]),
            report["skips"],
        )


def verify_checkout(folder, expected):
    actual = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=folder, text=True
    ).strip()
    print("checkout", actual, flush=True)
    need(actual == expected, "checkout mismatch")
    return actual


def verify(args, folder, report):
    verify_checkout(ROOT, args.commit)
    report["provider"] = verify_checkout(args.provider, PIN)
    report["previous"] = verify_checkout(args.previous, PRIOR)
    report["scripts"] = snapshot(ROOT / "tools")
    wheel = args.wheel.resolve()
    obs = load(args.offline)
    full = load(args.full)
    need(obs["status"] == "COLLECTED" and full["status"] == "PASS", "receiver")
    need(
        full["commit"] == args.commit
        and full["sha256"] == sha(wheel)
        and identity(full)
        == (platform.system(), f"{sys.version_info.major}.{sys.version_info.minor}"),
        "receiver identity",
    )
    for key in (*RECORDS, "python", "platform", "system"):
        need(obs[key] == full[key], ("offline/online mismatch", key))
        report[key] = full[key]
    for key in ("runtime", "packages", "pip_check", "denials", "exit_codes", "streams"):
        if key in obs:
            report[key] = obs[key]
    names = [
        x
        for x in full["unit_tests"].splitlines()
        if x.startswith("test_") and " ... " in x
    ]
    report["test_names"] = sorted(x.split(" ... ")[0] for x in names)
    report["skips"] = [x for x in names if " ... skipped " in x]
    need(
        len(names) == 114 and len(names) == len(set(report["test_names"])),
        "unit inventory",
    )
    root = folder / "provider"
    scripts = SUB / "scripts"
    seed = SUB / "assets/examples/synthetic-paired-water-service"
    # Read the tagged blobs rather than the host's checkout newline convention.
    for part in (scripts, seed):
        files = subprocess.check_output(
            ["git", "ls-tree", "-r", "--name-only", PIN, part.as_posix()],
            cwd=args.provider,
        )
        for entry in files.decode().splitlines():
            file = root / entry
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(
                subprocess.check_output(
                    ["git", "show", PIN + ":" + entry], cwd=args.provider
                )
            )
            file.chmod(0o444)
    tree = snapshot(root / scripts)
    report["tree"] = hashlib.sha256(
        "".join(f"{tree[k]}  {k}\n" for k in sorted(tree)).encode()
    ).hexdigest()
    need(report["tree"] == TREE and len(tree) == 67, "script identity")
    before = snapshot(root)
    report["fixture"] = snapshot(root / seed)
    report["operations"] = []

    def run(label, cmd, rc=0):
        proc = subprocess.run(
            cmd, cwd=folder, capture_output=True, check=False, timeout=360
        )
        report["operations"].append(
            [
                label,
                proc.returncode,
                *[hashlib.sha256(i).hexdigest() for i in (proc.stdout, proc.stderr)],
            ]
        )
        print(label, proc.returncode, flush=True)
        if proc.returncode != rc:
            print(proc.stdout[-500:], proc.stderr[-1500:], flush=True)
            raise ValueError(label)
        return proc.stdout

    def install(name, artifact=None):
        run(name, [sys.executable, "-I", "-m", "venv", name])
        py = folder / name / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if artifact:
            pip = [py, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
            run(
                name + " install",
                [*pip, "install", "--no-index", "--no-cache-dir", artifact],
            )
            run(name + " check", [*pip, "check"])
        return py

    alone = install("alone")
    run(
        "no actilca",
        [
            alone,
            "-I",
            "-c",
            "import importlib.util;assert importlib.util.find_spec('actilca') is None",
        ],
    )
    m = root / seed / "paired-batch.json"
    dest = folder / "direct"
    for i, op in enumerate(
        [
            ["preflight-batch", m],
            ["batch", m, "--output-dir", dest],
            ["verify-batch", dest, "--evidence"],
            ["verify-delivery", dest / "PC/delivery"],
            ["verify-delivery", dest / "PPC/delivery"],
        ]
    ):
        reply = json.loads(
            run(
                f"standalone {i}",
                [alone, "-B", "-s", "-S", root / scripts / "piezolca.py", *op],
            )
        )
        if i == 0:
            need(reply["failure_count"] == 0 and reply["case_count"] == 2, op[0])
        elif i == 1:
            need(reply == load(dest / "summary.json"), op[0])
        elif i == 2:
            need(
                reply["summary"] == load(dest / "summary.json")
                and reply["status"] == "complete",
                op[0],
            )
        else:
            need(
                reply["verified_files"] == 5 and reply["status"] == "hashes_match",
                op[0],
            )
    py = install("test", wheel)
    for name in ("preparation", "native"):
        run(
            name,
            [
                py,
                "-I",
                "-B",
                ROOT / "tools" / ("accept_" + name + ".py"),
                "--source-root",
                root,
                "--output-dir",
                folder / name,
            ],
        )
    native = folder / "native"
    report["checks"] = load(native / "checks.json")
    report["preparation"] = len(
        load(folder / "preparation/receiver.json")["operations"]
    )
    need(len(report["checks"]) == 61, "native inventory")
    # Compare against a genuine package produced by the previous revision.
    prior = install("previous", args.old_wheel.resolve())
    run(
        "prior version",
        [prior, "-I", "-c", "import actilca;assert actilca.__version__=='0.3.0.dev5'"],
    )
    run("recovery", [py, "-I", "-B", ROOT / "tools/platform_recovery.py", prior])
    report.update(load(folder / "recovery.json"))
    need(snapshot(root) == before, "provider changed")
    report["status"] = "PASS"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("kit", "compare", "verify"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--commit")
    parser.add_argument("--digest")
    for name in ("provider", "previous", "wheel", "old-wheel", "offline", "full"):
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    if args.mode == "kit":
        bundle(args.folder)
    elif args.mode == "compare":
        verify_checkout(ROOT, args.commit)
        compare(
            [load(p) for p in args.folder.glob("*/platform.json")],
            args.commit,
            args.digest,
        )
    else:
        report = {
            "status": "FAIL",
            "started": datetime.now(UTC).isoformat(),
            "run": os.getenv("GITHUB_RUN_ID"),
            "attempt": os.getenv("GITHUB_RUN_ATTEMPT"),
            "machine": platform.machine(),
        }
        try:
            with tempfile.TemporaryDirectory() as tmp:
                verify(args, Path(tmp).resolve(), report)
        finally:
            report["ended"] = datetime.now(UTC).isoformat()
            save(args.folder, report)


if __name__ == "__main__":
    main()
