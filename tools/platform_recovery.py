"""Installed package checks. The only injected process is a slow inventory worker."""

import ctypes
import hashlib
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import time
from fractions import Fraction
from pathlib import Path

WIN = os.name == "nt"
N = Path("native")
REQ = N / "original/request-pair-1.json"
CFG = N / "local.json"


def load(path):
    return json.loads(Path(path).read_bytes())


def need(ok, label):
    if not ok:
        raise AssertionError(label)


def cli(py, *args):
    return [py, "-I", "-m", "actilca", *args]


def new(dest, req=REQ, config=CFG):
    return ["run", req, "--config", config, "--output-dir", dest]


def scientific():
    rep = load(N / "normal.json")
    actual = rep["scientific_result"]
    pair = actual["pair"]
    need(load("direct/summary.json")["comparability"]["pairs"] == [pair], "standalone")
    need(
        not pair["measured_savings_claim_permitted"]
        and not pair["environmental_ranking_permitted"]
        and actual["lcia_status"] == "NOT_RUN"
        and actual["delivery_status"] == "review_required",
        "permission",
    )
    quantities = []
    source = load(N / "normal/evidence/water/source.json")["records"]
    for name, t in (("PC", 130), ("PPC", 115)):
        d = load(N / "original" / ("paired-batch-" + name.lower() + ".json"))
        target = d["service"]
        sample = d["terminal_deliveries"][0]
        meter = d["water_batches"][0]["attempts"][0]["activities"][0]
        records = [r for r in source if r["case_id"] == name]
        power = meter["quantity"]
        net = sample["net_delivery"]
        route = actual["routes"][name]
        need(
            target["criterion"]["value"] == 3
            and target["criterion"]["unit"] == "mg/L"
            and target["observation_window_min"] == 130
            and sample["status"] == "delivered"
            and sample["sample"]["time_min"] == t
            and sample["sample"]["value"] == 2.9
            and sample["sample"]["quality_control"] == "valid"
            and sample["sample"]["unit"] == "mg/L"
            and meter["covers"] == ["treatment", "separation"]
            and power["unit"] == "kWh"
            and net["unit"] == "m3"
            and route["operating_metering_status"] == "complete",
            name,
        )
        vals = [Fraction(str(x["value"])) for x in (power, net)]
        need(
            vals
            == [Fraction(r["value"]) for r in records]
            == [
                Fraction(str(route[k]))
                for k in ("operating_electricity_kwh", "qualifying_water_m3")
            ],
            "mapping",
        )
        quantities.extend(vals)
    a, b, c, d = quantities
    exact = c / d - a / b
    observed = pair["ppc_minus_pc_kwh_per_m3"]
    need(
        exact == Fraction(1, 20)
        and c - a == Fraction(-1, 5)
        and math.isfinite(observed)
        and math.isclose(observed, float(exact), rel_tol=1e-9, abs_tol=1e-12)
        and observed > 1e-12,
        "direction",
    )
    for label in ("missing-manifest", "change-delivery", "change-batch"):
        reply = load(N / (label + ".json"))
        need(
            reply["steps"][-1]["exit_code"] == 1
            and reply["stage"] == "verify-batch"
            and reply["scientific_result"] is None,
            label,
        )
    return {
        "quantities": list(map(str, quantities)),
        "delta": str(exact),
        "batch": str(c - a),
        "raw": observed,
    }


def slow():
    """Exercise real cancellation and expiry without modifying the provider."""
    from actilca import _process
    from actilca import cli as command

    # A background runner can propagate its ignore-Ctrl+C bit to a new console.
    # Enable normal foreground events in the disposable test console only.
    if WIN:
        need(ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False), "console input")
        need(
            signal.getsignal(signal.SIGINT) == signal.default_int_handler,
            "SIGINT handler",
        )
    original = _process.capture

    def slowed(argv, folder, timeout, step):
        if folder.name == "inventory":
            argv = [
                sys.executable,
                "-I",
                "-c",
                (
                    "import subprocess,sys,os,time,pathlib; "
                    "p=subprocess.Popen([sys.executable,'-I','-c','import time;time.sleep(20)']); "
                    "pathlib.Path('started').write_text(str(os.getpid())+' '+str(p.pid));time.sleep(20)"
                ),
            ]
        return original(argv, folder, timeout, step)

    # Keep the OS process launcher and all cleanup commands intact.
    _process.capture = slowed
    del sys.argv[1]
    sys.exit(command.main())


def gone(pid):
    if WIN:
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x100000, False, pid)
        if not handle:
            return kernel.GetLastError() == 87
        try:
            return kernel.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 0
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    if sys.platform.startswith("linux"):
        try:
            return (
                Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
                == "Z"
            )
        except (FileNotFoundError, ProcessLookupError):
            # Recheck the PID on the next poll if it vanished during the read.
            return False
    return False


def cancellation(label, rc, ledger):
    req = REQ.with_name(label + ".json")
    req.write_text(json.dumps(dict(load(REQ), timeout_s=2 if rc == 1 else 10)))
    marker = Path(label) / ".incomplete/inventory/started"
    flags = (
        {"creationflags": subprocess.CREATE_NEW_CONSOLE}
        if WIN
        else {"start_new_session": True}
    )
    worker = subprocess.Popen(
        [sys.executable, "-I", __file__, "slow", *new(label, req)],
        **flags,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    start = time.monotonic()
    while not (marker.is_file() and len(marker.read_text().split()) == 2):
        need(worker.poll() is None and time.monotonic() - start < 12, label)
        time.sleep(0.01)
    ids = list(map(int, marker.read_text().split()))
    need(not any(map(gone, ids)), "worker did not start")
    neighbor = subprocess.Popen(
        cli(sys.executable, *new(label + "-ok")),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if rc == 130:
        if WIN:
            # Deliver Ctrl+C only to this private test console.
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
                    str(worker.pid),
                ],
                check=True,
            )
        else:
            worker.send_signal(signal.SIGINT)
    stdout, stderr = worker.communicate(timeout=25)
    clock = time.monotonic()
    receipt = json.loads(stdout) if stdout else {}
    reasons = [item["code"] for item in receipt.get("issues", [])]
    steps = [
        (s.get("termination"), s.get("exit_code")) for s in receipt.get("steps", [])
    ]
    while not all(map(gone, ids)) and time.monotonic() - clock < 5:
        time.sleep(0.025)
    elapsed = time.monotonic() - clock
    need(
        all(map(gone, ids))
        and elapsed <= 5
        and worker.returncode == rc
        and not (Path(label) / "run.json").exists(),
        (
            label,
            worker.returncode,
            ids,
            elapsed,
            clock - start,
            reasons,
            steps,
            stderr[-420:],
        ),
    )
    if rc == 1:
        need(
            json.loads(stdout)["issues"][0]["code"] == "step_timeout", "timeout reason"
        )
    ok, err = neighbor.communicate(timeout=120)
    need(
        neighbor.returncode == 0 and json.loads(ok)["status"] == "native_verified",
        err[-240:],
    )
    ledger[label] = {
        "exit": rc,
        "pids": ids,
        "worker_seconds": clock - start,
        "reasons": reasons,
        "steps": steps,
        "exited_within_s": elapsed,
        "neighbor": neighbor.returncode,
        "stdout": hashlib.sha256(stdout).hexdigest(),
        "stderr": hashlib.sha256(stderr).hexdigest(),
    }


def main(old):
    ledger = {"science": scientific(), "observations": []}

    def run(code, *args, python=sys.executable):
        reply = subprocess.run(
            cli(python, *args), capture_output=True, check=False, timeout=180
        )
        need(
            reply.returncode == code,
            (args, reply.returncode, reply.stdout[-450:], reply.stderr[-240:]),
        )
        obj = json.loads(reply.stdout)
        ledger["observations"].append(
            [
                str(args[0]),
                obj["status"],
                code,
                len(obj.get("steps", [])),
                hashlib.sha256(reply.stdout).hexdigest(),
            ]
        )
        return obj

    stale = run(2, *new("stale", N / "stale/request-pair-1.json"))
    need(not stale["steps"] and not stale["native_executed"], "local refusal")
    limited = run(0, *new("limited", N / "variants/criterion/request-pair-1.json"))
    check = limited["water_comparison"]
    need(
        check["local_status"] == "not_comparable"
        and check["service_difference_kwh_per_m3"] is None
        and check["batch_difference_kwh"] is None
        and not list(Path("limited").rglob("review.json"))
        and not list(Path("limited").rglob("report.html")),
        "limited comparison",
    )
    # A Windows venv contains its own launcher. Register each interpreter explicitly.
    if not Path(old).samefile(sys.executable):
        conflict = run(2, *new("wrong-interpreter"), python=old)
        need(
            not conflict["native_executed"]
            and conflict["issues"][0]["code"] == "unregistered_interpreter",
            "wrong interpreter",
        )
    previous_cfg = Path("previous.json")
    previous_cfg.write_bytes(json.dumps({**load(CFG), "python": old}).encode())
    prior = run(0, *new("old", config=previous_cfg), python=old)
    ref = load(N / "normal.json")
    Path("provider").rename("away")
    for folder, record, same, other in (
        (N / "normal", ref, sys.executable, old),
        ("old", prior, old, sys.executable),
    ):
        command = [
            "verify-run",
            folder,
            "--expected-sha256",
            record["run_manifest_sha256"],
        ]
        proof = run(0, *command, python=same)
        need(proof["root_match"] == "matched" and not proof["native_calls"], "offline")
        need(
            run(2, *command, python=other)["issues"][0]["code"]
            == "unsupported_run_version",
            "wrong version",
        )
    need(
        run(0, "verify-run", N / "normal")["root_match"] == "not_provided", "lost root"
    )
    shutil.copytree(N / "normal", "damaged")
    Path("damaged/run.json").unlink()
    need(not run(1, "verify-run", "damaged")["native_executed"], "partial")
    need(
        not run(3, *new("missing"))["steps"] and not Path("missing").exists(), "missing"
    )
    linked = Path("damaged/link")
    linked.symlink_to("missing")
    refusal = run(1, "verify-run", "damaged")
    # Reparse points are identified before the regular file type check.
    reason = "linked_member" if WIN else "linked_or_special_member"
    need(
        refusal["issues"][0]["code"] == reason and not refusal["native_executed"],
        ("linked member", refusal["issues"]),
    )
    linked.unlink()
    ledger["special_member"] = reason
    if WIN:
        import msvcrt

        locked = Path("locked.json")
        shutil.copyfile(REQ, locked)
        with locked.open("r+b") as handle:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                need(run(1, "inspect", locked)["status"] == "io_error", "file lock")
            finally:
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        need(locked.read_bytes() == REQ.read_bytes(), "locked input modified")
        ledger["file_lock"] = "rejected"
    Path("away").rename("provider")
    rebuilt = run(0, *new("restored"))
    need(
        rebuilt["run_id"] != ref["run_id"]
        and rebuilt["scientific_result"] == ref["scientific_result"],
        "restore",
    )
    for name, rc in (("timeout", 1), ("cancel", 130)):
        cancellation(name, rc, ledger)
    tasks = [
        subprocess.Popen(
            cli(sys.executable, *new("contested")),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for _ in range(2)
    ]
    for p in tasks:
        p.communicate(timeout=160)
    ledger["race"] = sorted(p.returncode for p in tasks)
    need(
        ledger["race"] == [0, 1]
        and run(0, "verify-run", "contested")["status"] == "verified",
        "race",
    )
    block = Path("occupied")
    block.write_bytes(b"preserve")
    with block.open("rb"):
        run(1, *new("occupied"))
    need(block.read_bytes() == b"preserve", "overwrite")
    need(
        run(0, *new("retry"))["scientific_result"] == ref["scientific_result"], "retry"
    )
    Path("recovery.json").write_text(json.dumps(ledger))


if __name__ == "__main__":
    if sys.argv[1] == "slow":
        slow()
    main(sys.argv[1])
