"""Synthetic, installed-wheel observations for publication recovery."""

import argparse
import ctypes
import hashlib
import json
import os
import platform
import runpy
import signal
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve()
WIN = os.name == "nt"


def check(value, detail):
    if not value:
        raise AssertionError(detail)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(Path(path).read_bytes())


def write(path, data):
    Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")


def pause_at_commit(point):
    """Block at one boundary of the real rename, without replacing the operation."""
    from actilca import cli

    if WIN:
        check(ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False), "console")
    rename = Path.rename

    def boundary(src, target):
        if Path(target).name != "native.json":
            return rename(src, target)
        if point == "busy":
            with src.open("rb"):
                return rename(src, target)
        if point == "after":
            rename(src, target)
        Path(point + ".ready").touch()
        time.sleep(45)
        raise TimeoutError("signal not received")

    Path.rename = boundary
    del sys.argv[1:3]
    sys.exit(cli.main())


def ctrl_c(task):
    if WIN:
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                (
                    "import ctypes,sys,time; k=ctypes.windll.kernel32; k.FreeConsole(); "
                    "assert k.AttachConsole(int(sys.argv[1])); assert k.SetConsoleCtrlHandler(None,True); "
                    "assert k.GenerateConsoleCtrlEvent(0,0); time.sleep(.2)"
                ),
                str(task.pid),
            ],
            check=True,
            timeout=8,
        )
    else:
        task.send_signal(signal.SIGINT)


def observe(m, log):
    def cli(*args):
        return m["cli"](sys.executable, *args)

    def invoke(*args):
        return subprocess.run(cli(*args), check=False, timeout=180, capture_output=True)

    def readback(folder, *extra):
        p = invoke("verify-run", folder, *extra)
        body = json.loads(p.stdout)
        check(not body["native_executed"], "implicit execution")
        return [p.returncode, body["status"], [i["code"] for i in body["issues"]]]

    ref = load("native/normal.json")
    for point in ["before", "after", "busy"] if WIN else ["before", "after"]:
        dest = Path(point)
        opts = (
            {"creationflags": subprocess.CREATE_NEW_CONSOLE}
            if WIN
            else {"start_new_session": True}
        )
        proc = subprocess.Popen(
            [sys.executable, "-I", HERE, "--pause", point, *m["new"](dest)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **opts,
        )
        if point != "busy":
            limit = time.monotonic() + 120
            while not Path(point + ".ready").exists():
                check(proc.poll() is None and time.monotonic() < limit, point)
                time.sleep(0.02)
            ctrl_c(proc)
        out, err = proc.communicate(timeout=140)
        body = json.loads(out)
        row = log[point] = {
            "exit": proc.returncode,
            "status": body["status"],
            "issues": [i["code"] for i in body["issues"]],
            "stderr": hashlib.sha256(err).hexdigest(),
            "files": {p.name: digest(p) for p in sorted(dest.iterdir()) if p.is_file()},
            "replay": readback(dest),
        }
        if point == "after":
            check(
                proc.returncode == 0
                and body["scientific_result"] == ref["scientific_result"]
                and "failure.json" not in row["files"]
                and row["replay"][0] == 0
                and body["run_manifest_sha256"] == row["files"]["run.json"],
                row,
            )
            continue
        check(
            proc.returncode == (1 if point == "busy" else 130)
            and body["scientific_result"] is None
            and row["replay"][0] != 0,
            row,
        )
    if WIN:
        import msvcrt

        name = Path("native/normal")
        manifest = name / "run.json"
        before = digest(manifest)
        proof = ["--expected-sha256", ref["run_manifest_sha256"]]
        with manifest.open("r+b") as f:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                blocked = readback(name, *proof)
            finally:
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        after = readback(name, *proof)
        log["locked"] = [before, blocked, digest(manifest), after]
        check(before == digest(manifest) and blocked[0] == 1 and after[0] == 0, "lock")
    jobs = [
        subprocess.Popen(
            cli(*m["new"]("duel")), stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        for _ in range(2)
    ]
    rows = log["duel"] = []
    for job in jobs:
        out, err = job.communicate(timeout=180)
        body = json.loads(out)
        rows.append(
            {
                "exit": job.returncode,
                "status": body["status"],
                "run_id": body["run_id"],
                "receipt": hashlib.sha256(out).hexdigest(),
                "stderr": hashlib.sha256(err).hexdigest(),
                "reasons": [i["code"] for i in body["issues"]],
            }
        )
    check(sorted(i["exit"] for i in rows) == [0, 1], rows)
    receipt = load("duel/native.json")
    check(
        receipt["run_id"] == next(i["run_id"] for i in rows if i["exit"] == 0), "winner"
    )
    log["duel_tree"] = m["snapshot"](Path("duel"))
    log["duel_replay"] = readback(
        "duel", "--expected-sha256", receipt["run_manifest_sha256"]
    )
    check(log["duel_replay"][0] == 0, "mixed")
    new = invoke(*m["new"]("fresh"))
    ok = json.loads(new.stdout)
    log["retry"] = [
        new.returncode,
        ok["scientific_result"] == ref["scientific_result"],
        readback("fresh", "--expected-sha256", ok["run_manifest_sha256"]),
    ]
    check(log["retry"][:2] == [0, True] and log["retry"][2][0] == 0, "retry")


def ordering(m, rows):
    from actilca import _process
    from actilca.provider import Stopped

    # Observe real exit status without reaping. Leave communication and cleanup to the wheel.
    original = subprocess.Popen.wait
    for order in (
        "natural",
        "ready",
        "cancel-live",
        "cancel-ready",
        "expire-live",
        "expire-ready",
    ):
        for repeat in range(4):
            for code, output in ((0, True), (0, False), (7, True), (7, False)):
                if order.endswith("live") and (code or not output):
                    continue
                folder = Path("order-" + str(len(rows))).resolve()
                row = {"order": order, "repeat": repeat, "code": code, "output": output}
                rows.append(row)
                source = "print('{}',flush=True);" if output else ""
                if order.endswith("live"):
                    source += (
                        "import pathlib,time;pathlib.Path('up').touch();time.sleep(8);"
                    )
                source += "raise SystemExit(" + str(code) + ")"

                def wait(
                    proc,
                    timeout=None,
                    *,
                    order=order,
                    row=row,
                    folder=folder,
                    code=code,
                ):
                    if (
                        timeout is not None
                        and order != "natural"
                        and "observed" not in row
                    ):
                        if order.endswith("live"):
                            start = time.monotonic()
                            while not (folder / "up").exists():
                                check(time.monotonic() - start < 4, row)
                                time.sleep(0.002)
                            row["observed"] = "running"
                        else:
                            event = os.waitid(
                                os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT
                            )
                            row["observed"] = event.si_status
                            check(event.si_status == code, row)
                        if order.startswith("cancel"):
                            signal.raise_signal(signal.SIGINT)
                        if order.startswith("expire"):
                            timeout = 0
                    return original(proc, timeout=timeout)

                step = row["step"] = {}
                subprocess.Popen.wait = wait
                try:
                    result = _process.execute(
                        [sys.executable, "-I", "-c", source], folder, 5, step
                    )
                    check(result == {}, row)
                    reason = "ok"
                except Stopped as exc:
                    reason = exc.reason
                except KeyboardInterrupt:
                    reason = "interrupted"
                finally:
                    subprocess.Popen.wait = original
                row["reason"] = reason
                expected = (
                    "step_failed" if code else ("ok" if output else "invalid_step_json")
                )
                if order.startswith("cancel"):
                    expected = "interrupted"
                if order == "expire-live":
                    expected = "step_timeout"
                row["gone"] = m["gone"](step["pid"])
                check(
                    reason == expected
                    and row["gone"]
                    and (
                        step["exit_code"] == code
                        if not order.endswith("live")
                        else step["exit_code"] != 0
                    )
                    and (folder / "stdout.bin").read_bytes()
                    == (b"{}\n" if output else b"")
                    and step["stdout_sha256"] == digest(folder / "stdout.bin"),
                    row,
                )


def compatibility(m, publication, log, wheels):
    """Read all three 0.3.0 builds against retained receipts without the provider."""
    readers = {"current": Path(sys.executable)}
    config = {"current": m["CFG"]}
    pinned = {
        "baseline": "21b702787c059539275f8cee1382ec3a81b2928f4f478f4c70917e7c9d9f950e",
        "stage6": "d79ee199db8637613f547dd4ddf558d0eec1b11b4a03108a73e845773e19323a",
    }
    receipts = {"current": load("native/normal.json")}
    bundles = {"current": Path("native/normal")}

    def invoke(py, code, *args):
        response = subprocess.run(
            m["cli"](py, *args), timeout=180, capture_output=True, check=False
        )
        check(response.returncode == code, (args[0], response.returncode))
        return json.loads(response.stdout)

    for key, expected in pinned.items():
        wheel = next((wheels / key).glob("*.whl"))
        check(digest(wheel) == expected, key)
        subprocess.run(
            [sys.executable, "-I", "-m", "venv", key], check=True, timeout=120
        )
        py = Path.cwd() / key / ("Scripts/python.exe" if WIN else "bin/python")
        subprocess.run(
            [
                py,
                "-I",
                "-m",
                "pip",
                "--isolated",
                "--disable-pip-version-check",
                "install",
                "--no-cache-dir",
                "--no-index",
                wheel,
            ],
            check=True,
            timeout=120,
        )
        readers[key] = py
        cfg = Path(key + ".json")
        config[key] = cfg
        write(cfg, {**load(m["CFG"]), "python": str(py)})
        bundles[key] = Path(key + "-ok")
        rec = invoke(py, 0, *m["new"](bundles[key], config=cfg))
        check(rec["scientific_result"] == receipts["current"]["scientific_result"], key)
        receipts[key] = rec

    log["historical"] = pinned
    for key in ("baseline", "current"):
        log[key + "_trials"] = publication["trials"](
            readers[key], config[key], Path(key + "-trials"), key == "baseline"
        )
    checks = log["cross_read"] = []
    Path("provider").rename("removed")
    try:
        for author, folder in bundles.items():
            root = receipts[author]["run_manifest_sha256"]
            for reader, py in readers.items():
                result = invoke(py, 0, "verify-run", folder, "--expected-sha256", root)
                check(
                    result["root_match"] == "matched" and not result["native_calls"],
                    reader,
                )
                wrong = receipts["baseline" if author == "current" else "current"][
                    "run_manifest_sha256"
                ]
                rejected = invoke(
                    py, 1, "verify-run", folder, "--expected-sha256", wrong
                )
                check(
                    rejected["issues"][0]["code"] == "external_root_mismatch"
                    and not rejected["native_executed"],
                    reader,
                )
                checks.append(
                    [author, reader, root, result["status"], rejected["root_match"]]
                )
    finally:
        Path("removed").rename("provider")


def installed(tools, wheels):
    m = {
        **runpy.run_path(str(tools / "accept_platform.py")),
        **runpy.run_path(str(tools / "platform_recovery.py")),
    }
    log = {
        "status": "FAIL",
        "harness": os.getenv("GITHUB_SHA"),
        "system": platform.system(),
        "python": platform.python_version(),
    }
    try:
        observe(m, log)
        publication = runpy.run_path(str(tools / "check_publication.py"))
        log["faults"] = publication["uncertain"]()
        compatibility(m, publication, log, wheels)
        if sys.platform == "linux":
            log["ordering"] = []
            ordering(m, log["ordering"])
        log["status"] = "PASS"
    finally:
        write("probe.json", log)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("script", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--commit")
    parser.add_argument("--historical", type=Path, required=True)
    for key in ("provider", "previous", "wheel", "old-wheel", "offline", "full"):
        parser.add_argument("--" + key, type=Path)
    args = parser.parse_args()
    m = runpy.run_path(str(args.script))
    report = {
        "status": "FAIL",
        "started": datetime.now(UTC).isoformat(),
        "run": os.getenv("GITHUB_RUN_ID"),
        "attempt": os.getenv("GITHUB_RUN_ATTEMPT"),
        "machine": platform.machine(),
    }
    try:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            m["verify"](args, work, report)
            py = work / "test" / ("Scripts/python.exe" if WIN else "bin/python")
            try:
                subprocess.run(
                    [
                        py,
                        "-I",
                        "-B",
                        HERE,
                        "--checks",
                        args.script.resolve().parent,
                        args.historical.resolve(),
                    ],
                    cwd=work,
                    check=True,
                    timeout=1500,
                )
            finally:
                if (work / "probe.json").exists():
                    summary = load(work / "probe.json")
                    summary.update(commit=args.commit, wheel=m["sha"](args.wheel))
                    write("maintenance.json", summary)
    finally:
        report["ended"] = datetime.now(UTC).isoformat()
        m["save"](args.folder, report)


if __name__ == "__main__":
    if sys.argv[1] == "--checks":
        installed(Path(sys.argv[2]), Path(sys.argv[3]))
    elif sys.argv[1] == "--pause":
        pause_at_commit(sys.argv[2])
    else:
        main()
