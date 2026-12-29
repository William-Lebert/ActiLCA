"""Review a single byte snapshot and publish only a complete, checked package."""

import json
import os
import tempfile
from pathlib import Path

from . import __version__
from .analysis import analyze
from .exchange import digest, encoded, guard_output
from .records import Invalid, parse
from .report import render
from .spec import bind

RULES = {
    "version": "AL-0.2/1.0.0",
    "direction": "target - reference",
    "relative_change": "100 * (target - reference) / reference, reference > 0",
    "share": "100 * signed contribution / positive total",
    "subtotal": "S = sum(exact direct contributions)",
    "residual": "r = S - T",
    "attribution": "h = sum(target_i - reference_i) - D = r_target - r_reference",
    "tolerance": "abs(x-y) <= 0.000001 * max(abs(x),abs(y))",
    "service": "kWh per batch / qualified net m3 per batch",
    "arithmetic": "exact rational, display rounded half up to 4 places",
}
FILES = {
    "result.json",
    "totals.csv",
    "contributions.csv",
    "differences.csv",
    "issues.csv",
    "report.html",
}
LIMITS = [
    "仅核对声明条件下的算术，情景和代理不代表实测。Declared inputs only. Scenarios and proxies are not measurements.",
    "外部折算、寿命、溶剂平衡、设计性能、网格和场解未经验证。External normalization, lifetime, solvent balance and design or solver performance remain unverified.",
    "未核验原生来源、模型、数据库、LCIA 求解或第三方结论。No native, engine, LCIA or third-party verification.",
    "仅解释所列服务与证据，不作工艺排名、机理推断或达标认证。No ranking, causal or compliance claims.",
]


def verify_package(folder, *, manifest_sha256):
    """Check against an independently retained operation receipt."""
    root = Path(folder)
    try:
        expected = FILES | {"manifest.json"}
        if {p.name for p in root.iterdir()} != expected:
            return False
        if any(
            (root / name).is_symlink() or not (root / name).is_file()
            for name in expected
        ):
            return False
        raw = (root / "manifest.json").read_bytes()
        if digest(raw) != manifest_sha256:
            return False
        manifest = json.loads(raw)
        if manifest["schema_version"] != "actilca.review-manifest/1":
            return False
        if set(manifest["artifacts"]) != FILES:
            return False
        for f in FILES:
            data = (root / f).read_bytes()
            if manifest["artifacts"][f] != {"bytes": len(data), "sha256": digest(data)}:
                return False
        return True
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        return False


def artifacts(result):
    files = {"result.json": encoded(result), **render(result)}
    manifest = {
        k: result[k]
        for k in (
            "software_version",
            "input_sha256",
            "spec_sha256",
            "rules",
            "limitations",
        )
    }
    manifest.update(
        schema_version="actilca.review-manifest/1",
        artifacts={k: {"bytes": len(v), "sha256": digest(v)} for k, v in files.items()},
    )
    files["manifest.json"] = encoded(manifest)
    return files


def publish(result, dest):
    if os.path.lexists(dest):
        raise FileExistsError
    guard_output(dest)
    files = artifacts(result)
    hashes = {k: digest(v) for k, v in files.items()}
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".actilca-review-") as tmp:
        for name, data in files.items():
            (Path(tmp) / name).write_bytes(data)
        if not verify_package(tmp, manifest_sha256=hashes["manifest.json"]):
            raise OSError("Verification failed")
        if os.path.lexists(dest):
            raise FileExistsError
        Path(tmp).rename(dest)
    return hashes


def compute(declaration, rows, trace, counts, input_sha256, spec_sha256):
    result = analyze(declaration, rows, trace)
    result.update(
        schema_version="actilca.review-result/1",
        software_version=__version__,
        input_sha256=input_sha256,
        spec_sha256=spec_sha256,
        rules=RULES,
        counts=counts,
        declaration=declaration,
        limitations=LIMITS,
        lcia="NOT_RUN",
        native_verification="NOT_RUN",
        third_party="NOT_RUN",
    )
    return result


def review_file(source, *, spec, output_dir):
    receipt = {
        "schema_version": "actilca.operation/1",
        "software_version": __version__,
        "operation": "review",
        "input_sha256": None,
        "spec_sha256": None,
        "issues": [],
        "artifacts": {},
    }
    at = "source"
    try:
        raw = Path(source).read_bytes()
        receipt["input_sha256"] = digest(raw)
        rows, trace, counts = parse(raw, Path(source).suffix[1:].lower())
        at = "spec"
        spec_bytes = Path(spec).read_bytes()
        receipt["spec_sha256"] = digest(spec_bytes)
        declaration = bind(spec_bytes, receipt["input_sha256"], rows)
        at = "review"
        result = compute(
            declaration,
            rows,
            trace,
            counts,
            receipt["input_sha256"],
            receipt["spec_sha256"],
        )
        at = "output"
        hashes = publish(result, Path(output_dir))
        receipt.update(
            status="reviewed",
            artifacts=hashes,
            manifest_sha256=hashes["manifest.json"],
            comparison=result["comparison"],
            counts=counts,
        )
    except Invalid as exc:
        receipt.update(status="invalid", issues=[dict(exc.issue, file=at)])
    except OSError as exc:
        receipt.update(
            status="io_error", issues=[{"code": type(exc).__name__, "file": at}]
        )
    except ArithmeticError:
        receipt.update(
            status="internal_error",
            issues=[{"code": "inconsistent_arithmetic", "file": at}],
        )
    return receipt
