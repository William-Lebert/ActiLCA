"""Controlled interruptions on separately installed builds, synthetic fixtures only."""

import _thread
import contextlib
import hashlib
import io
import json
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve()
REQUEST = Path("native/original/request-pair-1.json")


def need(value, detail):
    if not value:
        raise AssertionError(detail)


def load(path):
    return Path(path).read_bytes()


def worker():
    from actilca import cli, run

    point, mode, dest, config, delay = sys.argv[2:]
    target = "prepared.json" if mode == "prepare" else "native.json"
    original_rename, publish = Path.rename, run._publish
    marks = []
    threads = []

    def stop():
        marks.append("signal")
        _thread.interrupt_main()

    def rename(src, dst):
        if Path(dst).name != target:
            return original_rename(src, dst)
        marks.append("before")
        if point == "before":
            raise KeyboardInterrupt
        result = original_rename(src, dst)
        marks.append("after")
        if point == "after":
            raise KeyboardInterrupt
        return result

    def gate(folder, name, data):
        if name != target:
            return publish(folder, name, data)
        marks.append("writing")
        if point == "jitter":
            alarm = threading.Timer(float(delay), stop)
            threads.append(alarm)
            alarm.start()
            time.sleep(0.001)
        publish(folder, name, data)
        marks.append("returned")
        if point == "return":
            raise KeyboardInterrupt
        if point == "jitter":
            time.sleep(0.004)

    Path.rename = rename
    run._publish = gate
    sys.argv = [
        "actilca",
        "run",
        str(REQUEST),
        "--config",
        config,
        "--output-dir",
        dest,
    ]
    if mode == "prepare":
        sys.argv.append("--prepare-only")
    stream = io.StringIO()
    code = None
    try:
        with contextlib.redirect_stdout(stream):
            code = cli.main()
        marks.append("cli_return")
        for alarm in threads:
            alarm.join()
    except KeyboardInterrupt:
        marks.append("late_interrupt")
    text = stream.getvalue()
    op = json.loads(text) if text else {}
    print(
        json.dumps(
            {
                "exit": code,
                "events": marks,
                "status": op.get("status"),
                "output_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "issues": [i["code"] for i in op.get("issues", [])],
                "run_id": op.get("run_id"),
                "root": op.get("run_manifest_sha256"),
            }
        )
    )


def trials(python, config, work, legacy):
    """Check a positive original failure baseline separately from the repaired contract."""
    work.mkdir()
    result = []
    rng = random.Random(304)
    for mode in ("prepare", "native"):
        for point, count in (
            ("before", 5),
            ("after", 5),
            ("return", 5),
            ("jitter", 15),
        ):
            for i in range(count):
                dest = work / f"{mode}-{point}-{i}"
                delay = rng.uniform(0, 0.003)
                cp = subprocess.run(
                    [
                        python,
                        "-IB",
                        HERE,
                        "child",
                        point,
                        mode,
                        dest,
                        config,
                        str(delay),
                    ],
                    check=True,
                    capture_output=True,
                    timeout=180,
                )
                row = json.loads(cp.stdout)
                marks = row["events"]
                name = "prepared.json" if mode == "prepare" else "native.json"
                files = {
                    p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in dest.iterdir()
                    if p.is_file()
                }
                row.update(
                    mode=mode, point=point, repeat=i + 1, delay=delay, files=files
                )
                result.append(row)
                (work / "observations.json").write_text(
                    json.dumps(result), encoding="utf-8"
                )
                need(
                    (
                        "signal"
                        if point == "jitter"
                        else "returned"
                        if point == "return"
                        else point
                    )
                    in marks,
                    row,
                )
                saved = name in files
                failed = "failure.json" in files
                need(
                    (
                        "native.json" not in files
                        if mode == "prepare"
                        else "prepared.json" not in files
                    ),
                    row,
                )
                if point != "jitter":
                    need(saved == (point != "before"), row)
                run_id = load(dest / ".actilca-run").decode()
                if saved:
                    receipt = json.loads(load(dest / name))
                    need(receipt["run_id"] == run_id, row)
                if failed:
                    error = json.loads(load(dest / "failure.json"))
                    need(
                        error["status"] == "interrupted" and error["run_id"] == run_id,
                        row,
                    )
                row["dual"] = saved and failed
                if point == "jitter" and not row["status"]:
                    need(
                        not row["dual"]
                        and ("late_interrupt" in marks or row["exit"] == 130),
                        row,
                    )
                elif not saved or (legacy and failed):
                    need(
                        failed
                        and row["exit"] == 130
                        and row["status"] == "interrupted",
                        row,
                    )
                else:
                    need(
                        not failed
                        and row["exit"] == 0
                        and row["status"] == receipt["status"]
                        and row["run_id"] == run_id,
                        row,
                    )
                    if mode == "prepare":
                        need(
                            not receipt["native_executed"]
                            and receipt["scientific_result"] is None,
                            row,
                        )
                    else:
                        need(
                            row["root"]
                            == files["run.json"]
                            == receipt["run_manifest_sha256"],
                            row,
                        )
                if legacy and point in ("after", "return"):
                    need(row["dual"], row)
                elif not legacy:
                    need(not row["dual"], row)
                args = ["verify-run", dest]
                if row["root"]:
                    args.extend(["--expected-sha256", row["root"]])
                v = subprocess.run(
                    [python, "-IB", "-m", "actilca", *args],
                    capture_output=True,
                    check=False,
                    timeout=45,
                )
                reading = json.loads(v.stdout)
                row["replay"] = [
                    v.returncode,
                    reading["status"],
                    [e["code"] for e in reading["issues"]],
                ]
                need(
                    (v.returncode == 0) == (mode == "native" and saved and not failed)
                    and not reading["native_executed"],
                    row,
                )
                if v.returncode == 0 and row["root"]:
                    need(reading["root_match"] == "matched", row)
    need(len(result) == 60, "missing trials")
    (work / "observations.json").write_text(json.dumps(result), encoding="utf-8")
    return result


def _fault(mode, kind):
    """Test faults around publication without touching the source data or the provider."""
    import builtins
    import errno
    from unittest.mock import patch

    from actilca import run

    name = "prepared.json" if mode == "prepare" else "native.json"
    original = run._publish
    dest = Path(mode + "-" + kind)
    active = False
    writes = []
    actual_read = Path.read_bytes

    def read(path):
        if active and path.name == ".actilca-run":
            if kind == "unreadable":
                raise PermissionError
            if kind == "repeat":
                raise KeyboardInterrupt
        return actual_read(path)

    def publish(root, file, data):
        nonlocal active
        writes.append(file)
        if kind == "no_space" and file == name:
            raise OSError(errno.ENOSPC, "synthetic full volume")
        if kind == "no_diagnostics":
            if file == name:
                raise OSError(errno.ENOSPC, "synthetic full volume")
            raise PermissionError
        original(root, file, data)
        if file != name or kind == "closed_output":
            return
        active = True
        if kind == "wrong_id":
            (root / ".actilca-run").write_bytes(b"another job")
        if kind == "wrong_bytes":
            (root / name).write_bytes(b"{}")
        if kind == "conflict":
            (root / "failure.json").write_bytes(b"{}")
        if kind == "wrong_source":
            next((root / "evidence/source").glob("*.json")).write_bytes(b"{}")
        raise KeyboardInterrupt

    with (
        patch.object(run, "_publish", publish),
        patch.object(Path, "read_bytes", read),
    ):
        if kind == "closed_output":
            from actilca import cli

            args = [
                "actilca",
                "run",
                str(REQUEST),
                "--config",
                "native/local.json",
                "--output-dir",
                str(dest),
            ]
            if mode == "prepare":
                args.append("--prepare-only")
            with (
                patch.object(sys, "argv", args),
                patch.object(builtins, "print", side_effect=BrokenPipeError),
            ):
                rc = cli.main()
            need(rc == 1 and writes == [name] and (dest / name).is_file(), kind)
            return [mode, kind, rc, writes]
        op = run.run_study(
            REQUEST,
            config="native/local.json",
            output_dir=dest,
            prepare_only=mode == "prepare",
        )
    codes = [v["code"] for v in op["issues"]]
    need(op["status"] == "io_error" and op["scientific_result"] is None, kind)
    if kind in {"no_space", "no_diagnostics"}:
        need(
            writes == [name, "failure.json"]
            and codes[0] == "disk_full"
            and not (dest / name).exists(),
            kind,
        )
        if kind == "no_diagnostics":
            need(codes[-1] == "failure_record_unwritable", codes)
    else:
        need(
            writes == [name] and codes == ["publication_unconfirmed"],
            [kind, codes, writes],
        )
    return [mode, kind, codes, writes]


def uncertain():
    kinds = (
        "wrong_id",
        "wrong_bytes",
        "conflict",
        "unreadable",
        "repeat",
        "wrong_source",
        "no_space",
        "no_diagnostics",
        "closed_output",
    )
    return [_fault(mode, kind) for mode in ("prepare", "native") for kind in kinds]


if __name__ == "__main__":
    if sys.argv[1] == "child":
        worker()
    else:
        trials(
            sys.executable,
            Path(sys.argv[2]),
            Path(sys.argv[3]),
            sys.argv[1] == "baseline",
        )
