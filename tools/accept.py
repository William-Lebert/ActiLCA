"""Run the release wheel in an isolated receiver, then compare with test-side answers."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIN = os.name == "nt"
MAC = sys.platform == "darwin"
VERSION = "0.3.0.dev6"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(test, details):
    if not test:
        raise AssertionError(details)


def check_runtime(run, py, cli):
    """Check the receiver rather than the Python installation running this tool."""
    info = json.loads(
        run(
            [
                py,
                "-I",
                "-c",
                (
                    "import actilca,sys,json; from importlib.metadata import version; "
                    "print(json.dumps(dict(python=sys.executable, prefix=sys.prefix, package=actilca.__file__, "
                    "metadata=version('actilca'), api=actilca.__version__)))"
                ),
            ]
        ).stdout
    )
    info["cli_path"] = cli
    for name, command in (("module", [py, "-I", "-m", "actilca"]), ("cli", [cli])):
        info[name] = run(command + ["--version"]).stdout.strip().decode()
    prefix = Path(info["prefix"]).resolve()
    require(
        Path(info["package"]).resolve().is_relative_to(prefix)
        and Path(cli).resolve().is_relative_to(prefix)
        and Path(info["python"]).absolute() == Path(py).absolute()
        and info["api"] == info["metadata"] == VERSION
        and info["cli"] == info["module"] == "ActiLCA " + VERSION,
        f"Receiver mismatch, expected {VERSION}, observed {info}",
    )
    return info


def verify_wheel(wheel):
    with zipfile.ZipFile(wheel) as archive:
        require(archive.testzip() is None, "corrupt wheel")
        prefix = f"actilca-{VERSION}.dist-info/"
        for name in archive.namelist():
            require(name.startswith(("actilca/", prefix)), name)
            data = archive.read(name)
            require(
                not any(
                    value in data
                    for value in [
                        b"/Users/",
                        b"C:\\Users\\",
                        b"/home/",
                        b"OPENAI_API_KEY",
                    ]
                ),
                name,
            )
            if name.startswith("actilca/"):
                require(name.endswith(".py"), name)
        meta = archive.read(prefix + "METADATA").decode()
        for field in [
            "Name: actilca",
            "Version: " + VERSION,
            "Requires-Python: >=3.11",
        ]:
            require(field in meta.splitlines(), field)
        require("Requires-Dist:" not in meta, "unexpected dependency")
        require(
            b"actilca = actilca.cli:main" in archive.read(prefix + "entry_points.txt"),
            "entry point",
        )


def offline_probe(py, run, results):
    # Only in the fresh receiver job, before either source checkout exists.
    require(
        not any(
            (ROOT / name).exists()
            for name in (".git", "src", "tests", "examples/reference", "provider")
        ),
        "unexpected checkout",
    )
    require(not list((ROOT / "examples").rglob("expected.json")), "reference data")
    probe = """import socket,sys,importlib.util
assert importlib.util.find_spec('piezolca') is None
try:
    with socket.socket() as s:
        s.settimeout(2)
        s.connect(('192.0.2.1', 443))
except (PermissionError, OSError) as e:
    code = getattr(e, 'winerror', None) or e.errno
    assert code in (1, 13, 101, 10013), e
    print(code)
else:
    raise RuntimeError('network allowed')"""
    code = int(run([py, "-I", "-c", probe], protect=False).stdout)
    results.setdefault("denials", []).append(code)


def domains(root, work, cli, data, results):
    out = {}
    source = root / "domains"
    shutil.copytree(ROOT / "examples/domains", source)
    decoy = root / ("piezolca.cmd" if WIN else "piezolca")
    decoy.write_text(
        ("@echo off\n" if WIN else "#!/bin/sh\n") + "echo hit > unwanted\n"
    )
    decoy.chmod(0o700)
    for key, value in [
        ("chemical", "-1"),
        ("material-5", "0.4"),
        ("design", "-1"),
        ("bracket", "-0.6"),
    ]:
        base = source / key
        for negative in (False, True):
            name = key + ("-conflict" if negative else "")
            spec = base / "review.json"
            if negative:
                obj = json.loads(spec.read_bytes())
                obj["cases"][obj["target"]]["quality"] = "different requirement"
                spec = base / "changed.json"
                spec.write_bytes(json.dumps(obj).encode())
            dest = work / name
            receipt = data(
                [
                    cli,
                    "review",
                    base / "source.json",
                    "--spec",
                    spec,
                    "--output-dir",
                    dest,
                ]
            )
            obj = json.loads((dest / "result.json").read_bytes())
            require(
                obj["native_verification"] == "NOT_RUN"
                and obj["comparison"]
                == ("not_comparable" if negative else "comparable")
                and obj["total_difference"]["value"] == (None if negative else value),
                name,
            )
            out[name] = receipt["artifacts"]
    energy = source / "energy.json"
    obj = json.loads(energy.read_bytes())
    obj["records"][0]["unit"] = "W"
    power = source / "power.json"
    power.write_bytes(json.dumps(obj).encode())
    require(data([cli, "inspect", power], 2)["status"] == "invalid", "power")
    require(not (work / "unwanted").exists(), "provider discovery")
    results["domains"] = out


def accept_reviews(root, work, module, cli, py, env, run, data, results):
    """Freeze the product outputs before reading any test-side answers."""
    from fractions import Fraction

    env["PIEZOLCA_CONFIG"] = str(work / "invalid-provider.json")
    env["PIEZOLCA_HOME"] = str(work / "missing-provider")
    results["reviews"] = {}
    outputs = {}

    def check_files(dest, resp):
        names = {
            "totals.csv",
            "contributions.csv",
            "issues.csv",
            "differences.csv",
            "result.json",
            "report.html",
            "manifest.json",
        }
        require(
            names == {x.name for x in dest.iterdir()} == set(resp["artifacts"]), resp
        )
        require(
            all(sha(dest / k) == h for k, h in resp["artifacts"].items()), "receipt"
        )
        m = json.loads((dest / "manifest.json").read_bytes())
        require(set(m["artifacts"]) == names - {"manifest.json"}, "manifest")
        for k, meta in m["artifacts"].items():
            require(
                meta == {"bytes": (dest / k).stat().st_size, "sha256": sha(dest / k)}, k
            )

    for directory in sorted((ROOT / "examples/review").iterdir()):
        if not directory.is_dir():
            continue
        case = directory.name
        base = root / case
        base.mkdir()
        for f in [next(directory.glob("source.*")), directory / "review.json"]:
            shutil.copyfile(f, base / f.name)
        src = next(base.glob("source.*"))
        spec = base / "review.json"
        dest = work / case
        command = [cli] if case.startswith(("01", "14")) else module
        resp = data(command + ["review", src, "--spec", spec, "--output-dir", dest])
        require(
            resp["status"] == "reviewed"
            and resp["input_sha256"] == sha(src)
            and resp["spec_sha256"] == sha(spec),
            resp,
        )
        check_files(dest, resp)
        if case.startswith(("01", "14")):
            other = data(
                module
                + [
                    "review",
                    src,
                    "--spec",
                    spec,
                    "--output-dir",
                    work / (case + "-module"),
                ]
            )
            api = run(
                [
                    py,
                    "-I",
                    "-c",
                    "import actilca,json,sys;print(json.dumps(actilca.review_file(sys.argv[1],spec=sys.argv[2],output_dir=sys.argv[3])))",
                    src,
                    spec,
                    work / (case + "-api"),
                ]
            )
            require(not api.stderr and resp == other == json.loads(api.stdout), case)
        results["reviews"][case] = resp["artifacts"]
        outputs[case] = json.loads((dest / "result.json").read_bytes())
    require(len(outputs) == 17, "missing cases")
    bad = data(
        module
        + [
            "review",
            root / "01-pair/source.json",
            "--spec",
            root / "02-pair-csv/review.json",
            "--output-dir",
            work / "bad-spec",
        ],
        2,
    )
    require(
        bad["issues"][0]["code"] == "digest_mismatch"
        and not (work / "bad-spec").exists(),
        bad,
    )
    run([cli, "review", root / "01-pair/source.json"], 2)

    if results.get("collection"):
        return

    def as_number(v):
        return Fraction(v) if v is not None else None

    for case, obj in outputs.items():
        expect = json.loads(
            (ROOT / "examples/review" / case / "expected.json").read_bytes()
        )
        sides = obj["sides"]
        diff = obj["total_difference"]
        require(
            diff["unit"] == expect["unit"]
            and obj["comparison"] == expect["comparison"]
            and as_number(diff["value"]) == as_number(expect["delta"]),
            case,
        )
        if "T" in expect:
            for key, field in [
                ("T", "total"),
                ("S", "subtotal"),
                ("residual", "residual"),
            ]:
                require(
                    [as_number(s[field]["value"]) for s in sides]
                    == list(map(as_number, expect[key])),
                    (case, key),
                )
            require(
                obj["attribution"] == expect["attribution"]
                and as_number(obj["relative_change"]["value"])
                == as_number(expect["relative_percent"]),
                case,
            )
            pairs = [p["difference"]["value"] for p in obj["pairs"]]
            if expect["pairs"] is None:
                require(all(x is None for x in pairs), case)
            else:
                require(pairs == expect["pairs"], case)
        else:
            for key, field in [
                ("E_kWh", "energy"),
                ("V_m3", "water"),
                ("intensity", "intensity"),
            ]:
                require(
                    [as_number(s[field]["value"]) for s in sides]
                    == list(map(as_number, expect[key])),
                    (case, key),
                )
            require(obj["lcia"] == "NOT_RUN", case)
    print(
        "PASS review: 17 frozen cases, 119 artifacts, CLI/module/API, missing and mismatched declarations",
        flush=True,
    )


def test(root, wheel, results):
    root = root.resolve()
    shutil.copyfile(wheel, root / wheel.name)
    results["inputs"] = {
        p.relative_to(ROOT).as_posix(): sha(p)
        for p in (ROOT / "examples").rglob("*")
        if p.is_file()
        and p.name != "expected.json"
        and p.relative_to(ROOT).parts[1] in {"valid", "invalid", "review", "domains"}
    }
    for name in ["valid", "invalid"]:
        shutil.copytree(ROOT / "examples" / name, root / name)
    originals = {p: sha(p) for p in root.glob("*/*.*")}
    for p in originals:
        p.chmod(0o444)
    work = root / "外部 接收"
    work.mkdir()
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "COMSPEC",
            "WINDIR",
            "PATHEXT",
            "TEMP",
            "TMP",
            "LANG",
            "LC_ALL",
            "TMPDIR",
        }
    }
    env.update(HOME=str(root), USERPROFILE=str(root), PYTHONUTF8="1")
    subprocess.run(
        [sys.executable, "-I", "-m", "venv", "env"], cwd=root, env=env, check=True
    )
    bindir = root / "env" / ("Scripts" if WIN else "bin")
    py = str(bindir / ("python.exe" if WIN else "python"))
    cli = str(bindir / ("actilca.exe" if WIN else "actilca"))
    module = [py, "-I", "-m", "actilca"]
    pip = [py, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
    install = pip + ["install", "--no-index", "--no-cache-dir", str(root / wheel.name)]
    blocked = [ROOT, ROOT.parent / "piezoLCA"]
    for x in [os.getenv("ACTILCA_SOURCE_ROOT"), os.getenv("ACTILCA_SKILL_ROOT")]:
        if x:
            blocked.append(Path(x).resolve())

    def run(args, rc=0, protect=True):
        cmd = [str(a) for a in args]
        prefix = []
        if (
            MAC
            and not results.get("collection")
            and (protect or cmd[:2] == [py, "-I"] and "pip" in cmd)
        ):
            profile = "(version 1)(allow default)(deny network*)"
            for path in blocked:
                profile += (
                    "(deny file-read* (subpath "
                    + json.dumps(str(path), ensure_ascii=False)
                    + "))"
                )
            for path in [
                root / "valid",
                root / "invalid",
                *([root / "env"] if protect else []),
            ]:
                profile += (
                    "(deny file-write* (subpath "
                    + json.dumps(str(path), ensure_ascii=False)
                    + "))"
                )
            prefix = ["sandbox-exec", "-p", profile]
        response = subprocess.run(
            prefix + cmd, env=env, cwd=work, capture_output=True, check=False
        )
        results["commands"].append([cmd, response.returncode])
        if results.get("collection") or os.getenv("GITHUB_ACTIONS") == "true":
            results.setdefault("streams", []).append(
                [
                    hashlib.sha256(b).hexdigest()
                    for b in (response.stdout, response.stderr)
                ]
            )
        require(
            response.returncode == rc,
            (cmd, response.returncode, response.stderr[-1000:], response.stdout[-300:]),
        )
        return response

    def data(args, rc=0):
        result = run(args, rc)
        require(not result.stderr, result.stderr)
        obj = json.loads(result.stdout)
        require(
            obj["schema_version"] == "actilca.operation/1"
            and obj["software_version"] == VERSION,
            obj,
        )
        return obj

    if results.get("collection"):
        offline_probe(py, run, results)
    run(install, protect=False)
    results["pip_check"] = run(pip + ["check"]).stdout.decode().strip()
    results["packages"] = json.loads(run(pip + ["list", "--format=json"]).stdout)
    results["runtime"] = check_runtime(run, py, cli)
    results["installed"] = results["runtime"]["package"]
    if results.get("collection"):
        offline_probe(py, run, results)
    elif MAC:
        # Probe the actual sandbox used by the receiver, with no external request.
        probe = """import socket,sys,pathlib
try:
 socket.socket().bind(('127.0.0.1',0))
except PermissionError:pass
else:raise RuntimeError('network permitted')
for name in sys.argv[1:]:
 try:pathlib.Path(name).read_bytes()
 except PermissionError:pass
 else:raise RuntimeError('source accessible')
try:pathlib.Path(sys.prefix,'unexpected').touch()
except PermissionError:pass
else:raise RuntimeError('install writable')"""
        verify = [
            str(b / "pyproject.toml")
            for b in blocked
            if (b / "pyproject.toml").exists()
        ]
        verify += [str(b / "README.md") for b in blocked if (b / "README.md").exists()]
        run([py, "-I", "-c", probe, *verify])
        results["denied_by_os"] = [
            "network",
            "source read",
            "installation write",
            "input write",
        ]
    for entry in [[cli], module]:
        help_text = run(entry + ["--help"]).stdout
        require(
            b"inspect" in help_text
            and b"import" in help_text
            and b"review" in help_text,
            "help",
        )
        require(run(entry + ["import"], 2).stdout == b"", "bad arguments")
    require(
        data(module + ["inspect", "absent.csv"], 1)["status"] == "io_error",
        "missing file",
    )
    # Reference answers are deliberately absent on the receiver.
    results["outputs"] = {}
    for src in sorted((root / "valid").iterdir()):
        info = data([cli, "inspect", src])
        require(info == data(module + ["inspect", src]), "CLI mismatch")
        api = run(
            [
                py,
                "-I",
                "-c",
                "import json,sys,actilca;print(json.dumps(actilca.inspect_file(sys.argv[1])))",
                src,
            ]
        )
        require(
            info == json.loads(api.stdout) and info["input_sha256"] == originals[src],
            info,
        )
        first = work / src.name
        supplied = data([cli, "import", src, "--output-dir", first])
        require(supplied["status"] == "imported", supplied)
        receipt = json.loads((first / "receipt.json").read_bytes())
        require(set(receipt["artifacts"]) == {"records.csv", "records.json"}, receipt)
        require(
            all(sha(first / f) == h for f, h in supplied["artifacts"].items()),
            "digest mismatch",
        )
        for f in receipt["artifacts"]:
            require(
                data(module + ["inspect", first / f])["counts"]["conversions"] == 0, f
            )
        require(
            data(module + ["import", src, "--output-dir", first], 1)["status"]
            == "io_error",
            "overwritten",
        )
        results["outputs"][src.name] = receipt["artifacts"]
        require(receipt["input_sha256"] == originals[src], src)
    for stem in ["generic", "water", "states"]:
        require(
            results["outputs"][stem + ".csv"] == results["outputs"][stem + ".json"],
            stem,
        )
    bad = []
    for src in sorted((root / "invalid").iterdir()):
        for cmd in [
            [cli, "inspect", src],
            module + ["import", src, "--output-dir", "bad"],
        ]:
            invalid = data(cmd, 2)
            require(invalid["status"] == "invalid" and not (work / "bad").exists(), src)
            bad.append((src.name, invalid["issues"][0]))
    # Inject a dead provider configuration and a path that must not be accessed.
    fake = work / "piezoLCA"
    fake.mkdir()
    fake.chmod(0)
    env["PIEZOLCA_HOME"] = str(fake)
    env["PIEZOLCA_CONFIG"] = str(fake / "absent.json")
    try:
        for src in sorted((root / "valid").iterdir()):
            dest = work / ("offline-" + src.name)
            api = run(
                [
                    py,
                    "-I",
                    "-c",
                    "import json,sys,actilca;print(json.dumps(actilca.import_file(sys.argv[1],output_dir=sys.argv[2])))",
                    src,
                    dest,
                ]
            )
            require(json.loads(api.stdout)["status"] == "imported", "api import")
            other = json.loads((dest / "receipt.json").read_bytes())
            first = json.loads((work / src.name / "receipt.json").read_bytes())
            for field in ["read_utc", "run_id"]:
                other.pop(field)
                first.pop(field)
            require(first == other, src)
    finally:
        fake.chmod(0o700)
    for card in ["zh", "en"]:
        require(
            data(module + ["inspect", root / "valid/generic.csv"])["counts"][
                "conversions"
            ]
            == 3,
            card,
        )
        data(module + ["import", root / "valid/water.json", "--output-dir", card])
        require(
            data(module + ["inspect", work / card / "records.csv"])["counts"]["records"]
            == 4,
            card,
        )
        issue = data(module + ["inspect", root / "invalid/wrong-unit.csv"], 2)[
            "issues"
        ][0]
        require(issue["location"] == {"csv_line": 5, "column": "unit"}, issue)
    run(pip + ["uninstall", "-y", "actilca"], protect=False)
    require(not Path(cli).exists(), "uninstall")
    run(install, protect=False)
    require(
        data([cli, "inspect", work / "zh/records.json"])["counts"]["records"] == 4,
        "reinstall",
    )
    require(all(sha(p) == h for p, h in originals.items()), "changed input")
    require(sha(root / wheel.name) == sha(wheel), "changed wheel")
    accept_reviews(root, work, module, cli, py, env, run, data, results)
    results["invalid"] = {name: issue["code"] for name, issue in bad}
    require(
        len(results["outputs"]) == 6 and len(results["invalid"]) == 8,
        "fixture coverage",
    )
    env["PATH"] = str(root) + os.pathsep + env["PATH"]
    domains(root, work, cli, data, results)
    if results.get("collection"):
        return
    # Open test-side expected data only after completing all receiver operations.
    expected = json.loads((ROOT / "examples/reference/expected.json").read_bytes())
    for name, issue in bad:
        case = next(x for x in expected["invalid"] if Path(x["file"]).name == name)
        require(all(issue[k] == case[k] for k in ("code", "location")), name)
    for name, match in expected["valid"].items():
        for suffix in (".csv", ".json"):
            rows = json.loads((work / (name + suffix) / "records.json").read_bytes())[
                "records"
            ]
            require(len(rows) == match["count"], name)
            for field in ["value", "unit", "limit", "state"]:
                compare = match.get(field + "s", match.get(field))
                if compare is not None:
                    require(
                        [r[field] for r in rows]
                        == (
                            compare
                            if isinstance(compare, list)
                            else [compare] * len(rows)
                        ),
                        field,
                    )
    command = [py, "-I", "-m", "unittest", "discover", "-s", str(ROOT / "tests"), "-v"]
    sub = run(command, protect=False)
    results["unit_tests"] = sub.stderr.decode(errors="replace") + sub.stdout.decode(
        errors="replace"
    )
    print(results["unit_tests"], flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("wheel", type=Path)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--commit", required=True)
    ap.add_argument(
        "--collect",
        action="store_true",
        help="Run only on a minimal offline kit without references or source",
    )
    args = ap.parse_args()
    wheel = args.wheel.resolve()
    results = {
        "collection": args.collect,
        "system": platform.system(),
        "commit": args.commit,
        "wheel": wheel.name,
        "sha256": sha(wheel),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "commands": [],
        "status": "FAIL",
    }
    print(
        "candidate",
        args.commit,
        "wheel",
        results["sha256"],
        platform.platform(),
        sys.version,
        flush=True,
    )
    try:
        verify_wheel(wheel)
        with tempfile.TemporaryDirectory() as d:
            test(Path(d), wheel, results)
        results["status"] = "COLLECTED" if args.collect else "PASS"
        print(
            results["status"],
            "receiver checks, 6 valid inputs and 8 invalid inputs",
            flush=True,
        )
    finally:
        if results.get("collection") or os.getenv("GITHUB_ACTIONS") == "true":
            results["exit_codes"] = [code for _, code in results.pop("commands")]
        args.report.write_text(
            json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
