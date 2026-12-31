"""Prepare approved synthetic inputs or run a verified local provider."""

import os
import re
import sys
import uuid
from pathlib import Path, PurePosixPath

from . import _native
from ._process import execute
from ._reconcile import reconcile
from .exchange import digest, encoded, inside_result
from .provider import PIN, Stopped, document, keys, receipt, registration, reject

A13 = "2a86776c6f96304877cfff41169ad66b675a40a30fa96b82d5745fda35c3e95d"
REQUEST = {
    "schema_version": "actilca.run-request/1",
    "study_id": "A13",
    "provider_ref": PIN["provider_ref"],
    "operation": "paired_water",
    "profile": "qualified_water",
}
MAX_TIMEOUT = 86400


def _outside_runs(folder):
    if inside_result(folder):
        raise Stopped("cross_run_path")


def _relative(root, reference):
    # Portable relative names only. Block links even when they point back inside.
    if not isinstance(reference, str) or not reference:
        raise Stopped("invalid_reference")
    path = root
    for part in reference.split("/"):
        if (
            part in ("", ".", "..")
            or not part.isprintable()
            or ":" in part
            or "\\" in part
            or part.endswith((" ", "."))
        ):
            raise Stopped("invalid_reference")
        path = path / part
        if path.is_symlink():
            raise Stopped("linked_input")
    if not path.resolve().is_relative_to(root) or not path.is_file():
        raise Stopped("invalid_reference")
    _outside_runs(path.parent)
    return path


def _snapshot(request, report):
    report["stage"] = "request"
    if request.is_symlink() or not request.is_file():
        raise Stopped("invalid_request_path")
    root = request.parent.resolve()
    _outside_runs(root)
    return inputs(
        request.read_bytes(), lambda name: _relative(root, name).read_bytes(), report
    )


def inputs(raw, load, report):
    """Bind the same input bytes for live runs and for read-only verification."""
    report["stage"] = "request"
    report["request_sha256"] = digest(raw)
    obj = document(raw)
    keys(obj, [*REQUEST, "input", "timeout_s"])
    for key, expected in REQUEST.items():
        if obj[key] != expected:
            raise Stopped(key + "_mismatch")
    timeout = obj["timeout_s"]
    if type(timeout) is not int or not 1 <= timeout <= MAX_TIMEOUT:
        raise Stopped("invalid_timeout")
    selected = obj["input"]
    keys(selected, ["manifest", "sha256", "pair_id"])
    if not isinstance(selected["sha256"], str) or not re.fullmatch(
        "[a-f0-9]{64}", selected["sha256"]
    ):
        raise Stopped("invalid_manifest_digest")
    report.update(study_id=obj["study_id"], stage="manifest")
    name = selected["manifest"]
    if (
        not isinstance(name, str)
        or not name
        or any(
            part in ("", ".", "..")
            or ":" in part
            or "\\" in part
            or not part.isprintable()
            or part.endswith((" ", "."))
            for part in name.split("/")
        )
    ):
        raise Stopped("invalid_reference")
    manifest = PurePosixPath(name)
    data = load(name)
    report["manifest_sha256"] = digest(data)
    if report["manifest_sha256"] != selected["sha256"]:
        raise Stopped("manifest_digest_mismatch")
    batch = document(data)
    if batch.get("schema_version") != "piezolca.foreground-batch/2":
        raise Stopped("unsupported_manifest")
    # The native manifest has no study_id. A self-reported ID is not a binding.
    fingerprint = report["manifest_sha256"]
    if fingerprint == A13:
        report["variant"] = "original"
    elif fingerprint in _native.VARIANTS:
        report["variant"] = _native.VARIANTS[fingerprint]
    else:
        raise Stopped("unregistered_study_input")
    pair = _native.select(batch, selected["pair_id"])
    report.update(pair_id=pair["id"], stage="cases", cases=[])
    files = {"request.json": raw, selected["manifest"]: data}
    for case in batch["cases"]:
        path = manifest.parent / case["input"]
        blob = load(path.as_posix())
        actual = digest(blob)
        report["cases"].append({"id": case["id"], "sha256": actual})
        if actual != case["sha256"]:
            raise Stopped("case_digest_mismatch")
        files[path.as_posix()] = blob
    if len(files) != 2 + len(batch["cases"]):
        raise Stopped("ambiguous_snapshot")
    return timeout, files, selected["manifest"], batch


def _destination(output, root):
    if os.path.lexists(output):
        raise FileExistsError
    parent = output.parent.resolve(strict=True)
    _outside_runs(parent)
    if parent.is_relative_to(root):
        raise Stopped("output_in_provider")
    dest = parent / output.name
    dest.mkdir(mode=0o700)
    return dest


def _prepare(partial, files, timeout, report):
    source = partial / "source"
    source.mkdir()
    hashes = {}
    for name, blob in files.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
        hashes[name] = digest(blob)
    worker = Path(__file__).with_name("_snapshot.py").resolve()
    for name in ("inventory", "seal"):
        report["stage"] = name
        step = {"step": name}
        report["steps"].append(step)
        args = [sys.executable, "-I", "-B", "-S", str(worker), name, report["run_id"]]
        response = execute(args, partial / name, timeout, step)
        expected = {"step": name, "run_id": report["run_id"], "files": hashes}
        if name == "seal":
            expected["inventory_sha256"] = report["steps"][0]["stdout_sha256"]
        if response != expected:
            raise Stopped("snapshot_mismatch", "io_error")
        report["last_completed"] = name
    report["snapshot"] = hashes


def _publish(folder, name, data):
    temp = folder / ".receipt.tmp"
    temp.write_bytes(encoded(data))
    temp.rename(folder / name)


def _published(dest, name, expected, ready):
    """Resolve an interrupted rename using this invocation's original evidence."""
    from ._run_evidence import read_tree
    from .bundle import verify_run

    # A directory listing distinguishes absence from an unreadable destination.
    names = {p.name for p in dest.iterdir()}
    terminals = names & {"prepared.json", "native.json", "failure.json"}
    if (dest / ".actilca-run").read_bytes() != ready["run_id"].encode("ascii"):
        raise Stopped("publication_unconfirmed", "io_error")
    if not terminals:
        return False
    if terminals != {name} or ".receipt.tmp" in names or ".incomplete" in names:
        raise Stopped("publication_unconfirmed", "io_error")
    if name == "native.json":
        proof = verify_run(dest, expected_sha256=ready["run_manifest_sha256"])
        valid = proof["status"] == "verified" and (dest / name).read_bytes() == expected
    else:
        files = read_tree(dest)
        prefix = "evidence/source/"
        snapshot = {
            k[len(prefix) :]: digest(v)
            for k, v in files.items()
            if k.startswith(prefix)
        }
        valid = (
            names == {".actilca-run", "evidence", name}
            and files[name] == expected
            and snapshot == ready["snapshot"]
            and all(
                digest(files["evidence/" + step["step"] + "/stdout.bin"])
                == step["stdout_sha256"]
                for step in ready["steps"]
            )
        )
    if not valid:
        raise Stopped("publication_unconfirmed", "io_error")
    return True


def run_study(
    request,
    *,
    config,
    output_dir,
    prepare_only=False,
    parent_run=None,
    parent_sha256=None,
):
    """Return an operation receipt. Preparation must be explicitly requested."""
    report = receipt("run")
    report.update(
        run_id=str(uuid.uuid4()),
        stage="provider",
        steps=[],
        last_completed=None,
        scientific_result=None,
    )
    dest = None
    pending = None
    try:
        from .bundle import parent_record, seal

        report["stage"] = "parent"
        if (parent_run is None) != (parent_sha256 is None) or (
            prepare_only and parent_run is not None
        ):
            raise Stopped("invalid_parent_options")
        parent = (
            parent_record(parent_run, parent_sha256) if parent_run is not None else None
        )
        report["stage"] = "provider"
        provider, root = registration(config)
        report["provider"] = provider
        if root is None:
            report.update(status=provider["status"], issues=provider["issues"])
            return report
        timeout, files, manifest, batch = _snapshot(Path(request), report)
        report["stage"] = "operation"
        if type(prepare_only) is not bool:
            raise Stopped("invalid_mode")
        report["stage"] = "output"
        dest = _destination(Path(output_dir), root)
        (dest / ".actilca-run").write_text(report["run_id"], encoding="ascii")
        partial = dest / ".incomplete"
        partial.mkdir()
        _prepare(partial, files, timeout, report)
        result = None
        state = "prepared"
        if not prepare_only:
            result = _native.calculate(
                partial, config, root, manifest, batch, timeout, report
            )
            comparison = reconcile(partial, manifest, batch, report)
            state = "native_verified"
        report["stage"] = "publish"
        ready = {**report, "status": state, "stage": state, "scientific_result": result}
        if not prepare_only:
            ready["water_comparison"] = comparison
        partial.rename(dest / "evidence")
        if not prepare_only:
            report["stage"] = "seal_run"
            try:
                ready = seal(dest, ready, parent)
            except (
                KeyError,
                TypeError,
                ValueError,
                ArithmeticError,
                IndexError,
                AttributeError,
                StopIteration,
                RecursionError,
            ) as exc:
                raise Stopped("invalid_run_evidence", "io_error") from exc
        report["stage"] = "publish"
        name = "prepared.json" if prepare_only else "native.json"
        pending = (name, encoded(ready), ready)
        _publish(dest, name, ready)
        return ready
    except (Stopped, OSError, KeyboardInterrupt, ValueError, RuntimeError) as exc:
        if pending is not None:
            # Never write failure.json beside a committed or uncertain receipt.
            try:
                if _published(dest, *pending):
                    print("Receipt already saved. Verify the result.", file=sys.stderr)
                    return ready
            except (
                OSError,
                Stopped,
                KeyError,
                KeyboardInterrupt,
                ValueError,
                RuntimeError,
            ):
                return reject(report, Stopped("publication_unconfirmed", "io_error"))
        if isinstance(exc, (ValueError, RuntimeError)) and not isinstance(exc, Stopped):
            exc = Stopped("invalid_path")
        reject(report, exc)
    if dest is not None:
        # If the volume is full the structured return value remains authoritative.
        try:
            _publish(dest, "failure.json", report)
        except (OSError, KeyboardInterrupt):
            report["issues"].append(
                {"code": "failure_record_unwritable", "stage": "publish"}
            )
    return report
