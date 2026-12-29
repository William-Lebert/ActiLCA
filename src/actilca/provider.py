"""Explicit local registration. Never discover or import a provider."""

import errno
import json
import math
import os
import sys
from pathlib import Path

from . import __version__
from .exchange import digest
from .records import unique

PIN = {
    "schema_version": "actilca.provider/1",
    "provider_ref": "piezo-270-local",
    "version": "2.7.0",
    "commit": "3173b507dfae048765da70c382cd39fcedeb70ee",
}
SCRIPTS = Path("piezocatalysis-lca-modeling/scripts")
ENTRY = SCRIPTS / "piezolca.py"
# SHA-256 of sorted "<sha256>  <relative POSIX name>\n" records, scripts/ only.
TREE = "d3fc8859f166b3624436d5ba2b93362a28a70806e4f3007681282d22ac5c44aa"
NATIVE = ("preflight-batch", "batch", "verify-batch --evidence", "verify-delivery")
EXIT = {
    "checked": 0,
    "prepared": 0,
    "native_verified": 0,
    "io_error": 1,
    "invalid": 2,
    "missing": 3,
    "interrupted": 130,
}


class Stopped(Exception):
    def __init__(self, reason, status="invalid"):
        self.reason = reason
        self.status = status
        super().__init__(reason)


def _finite(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError
    return value


def document(data, *, output=False):
    """Decode one unambiguous UTF-8 object, without copying input into diagnostics."""
    try:
        obj = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=unique,
            parse_constant=_finite,
            parse_float=_finite,
        )
        if isinstance(obj, dict):
            return obj
    except (ValueError, RecursionError, OverflowError):
        pass
    if output:
        raise Stopped("invalid_step_json", "io_error")
    raise Stopped("invalid_json")


def keys(obj, required):
    if not isinstance(obj, dict) or obj.keys() != set(required):
        raise Stopped("unexpected_fields")


def receipt(operation):
    return {
        "schema_version": "actilca.operation/1",
        "software_version": __version__,
        "operation": operation,
        "issues": [],
        "native_executed": False,
    }


def reject(report, exc):
    if isinstance(exc, KeyboardInterrupt):
        exc = Stopped("interrupted", "interrupted")
    elif isinstance(exc, OSError):
        exc = Stopped(
            "disk_full" if exc.errno == errno.ENOSPC else type(exc).__name__, "io_error"
        )
    report["status"] = exc.status
    report["issues"].append({"code": exc.reason, "stage": report["stage"]})
    return report


def _inventory(scripts):
    files = {}

    def scan(folder):
        for path in folder.iterdir():
            if path.is_symlink():
                raise Stopped("linked_source")
            if path.is_dir():
                scan(path)
            elif path.is_file():
                files[path.relative_to(scripts).as_posix()] = digest(path.read_bytes())
            else:
                raise Stopped("invalid_source_file")

    scan(scripts)
    lines = "".join(f"{files[name]}  {name}\n" for name in sorted(files))
    return digest(lines.encode()), files


def _identity(config, report):
    if config is None or not Path(config).is_file():
        raise Stopped("configuration_missing", "missing")
    raw = Path(config).read_bytes()
    report["config_sha256"] = digest(raw)
    obj = document(raw)
    if not {"python", "source_root"} <= obj.keys():
        raise Stopped("incomplete_configuration", "missing")
    keys(obj, [*PIN, "source_root", "python"])
    if any(obj[k] != v for k, v in PIN.items()):
        raise Stopped("unsupported_provider")
    for key in ("source_root", "python"):
        value = obj[key]
        if (
            not isinstance(value, str)
            or not value.isprintable()
            or not Path(value).is_absolute()
            or ".." in Path(value).parts
        ):
            raise Stopped("invalid_local_path")
    py = Path(obj["python"])
    if not py.is_file():
        raise Stopped("interpreter_missing", "missing")
    # Only the running interpreter is trusted. Do not probe a configured executable.
    if not py.samefile(sys.executable) or not os.access(py, os.X_OK):
        raise Stopped("unregistered_interpreter")
    root = Path(obj["source_root"])
    if any(
        (root / p).is_symlink() for p in (Path("."), SCRIPTS.parent, SCRIPTS, ENTRY)
    ):
        raise Stopped("linked_source")
    if not (root / ENTRY).is_file():
        raise Stopped("entry_missing", "missing")
    report["stage"] = "source"
    fingerprint, files = _inventory(root / SCRIPTS)
    report.update(
        source_sha256=fingerprint,
        file_count=len(files),
        entry_sha256=files.get(ENTRY.name),
    )
    if fingerprint != TREE:
        raise Stopped("source_mismatch")
    report.update(
        version=PIN["version"],
        commit=PIN["commit"],
        provider_ref=PIN["provider_ref"],
        entry=ENTRY.as_posix(),
        python_sha256=digest(py.read_bytes()),
        python_version=sys.version.split()[0],
        available=["prepare", *NATIVE],
        native_contract=list(NATIVE),
    )
    return root.resolve()


def registration(config):
    report = receipt("provider check")
    report.update(stage="configuration", available=[], unavailable=["prepare", *NATIVE])
    try:
        root = _identity(config, report)
    except (Stopped, OSError, KeyboardInterrupt) as exc:
        return reject(report, exc), None
    except (ValueError, RuntimeError):
        return reject(report, Stopped("invalid_local_path")), None
    report.update(status="checked", unavailable=[])
    return report, root


def check_provider(config=None):
    """Read a local registration and verify its content, without executing it."""
    return registration(config)[0]
