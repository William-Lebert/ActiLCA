"""Offline inspection of private A13 execution records. Never run recorded commands."""

import json
import os
import re
import stat
from datetime import datetime
from pathlib import PurePosixPath, PureWindowsPath
from uuid import UUID

from . import _native
from ._native import require, same
from ._reconcile import rebuild
from .exchange import digest, encoded
from .provider import ENTRY, NATIVE, PIN, TREE, document, receipt
from .run import inputs


class Snapshot:
    """Small immutable-by-convention file view shared with the native readers."""

    def __init__(self, data, key=None):
        self.data = data
        self.key = key or PurePosixPath()

    def __truediv__(self, part):
        return Snapshot(self.data, self.key / part)

    @property
    def parent(self):
        return Snapshot(self.data, self.key.parent)

    def read_bytes(self):
        return self.data[self.key.as_posix()]

    def is_symlink(self):
        return False


def read_tree(folder):
    """Enumerate real members, never follow paths supplied by a manifest."""
    data = {}
    seen = set()

    def visit(directory):
        for f in directory.iterdir():
            k = f.relative_to(folder).as_posix()
            info = f.lstat()
            require(
                f.name.isprintable()
                and not f.name.endswith((".", " "))
                and ":" not in f.name
                and "\\" not in f.name
                and k.casefold() not in seen,
                "invalid_member_path",
            )
            seen.add(k.casefold())
            require(
                not getattr(info, "st_file_attributes", 0)
                & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                "linked_member",
            )
            if stat.S_ISDIR(info.st_mode):
                size = len(data)
                visit(f)
                require(len(data) > size, "empty_directory")
            else:
                require(
                    stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
                    "linked_or_special_member",
                )
                with f.open("rb") as stream:
                    require(
                        os.path.samestat(info, os.fstat(stream.fileno())),
                        "member_changed",
                    )
                    data[k] = stream.read()

    visit(folder)
    return data


def is_hash(text):
    return isinstance(text, str) and re.fullmatch("[0-9a-f]{64}", text) is not None


def run_id(text):
    return isinstance(text, str) and str(UUID(text, version=4)) == text


def provider_record(p):
    fixed = {
        **receipt("provider check"),
        "stage": "source",
        "status": "checked",
        "available": ["prepare", *NATIVE],
        "unavailable": [],
        "file_count": 67,
        "version": PIN["version"],
        "commit": PIN["commit"],
        "provider_ref": PIN["provider_ref"],
        "source_sha256": TREE,
        "entry": ENTRY.as_posix(),
        "native_contract": list(NATIVE),
    }
    fixed["entry_sha256"] = (
        "a7d208286d6ad1e54f2e82d03d1f8cba2969ffb689933b506035a3f6ff4efd19"
    )
    for field in ("python_sha256", "config_sha256"):
        require(is_hash(p[field]), "invalid_provider_digest")
        fixed[field] = p[field]
    require(
        re.fullmatch(r"\d+\.\d+\.\d+", p["python_version"]), "invalid_python_version"
    )
    fixed["python_version"] = p["python_version"]
    require(same(p, fixed), "provider_record")


def read_steps(files, core, manifest, selected, timeout):
    """Compare argv and cwd as historical strings, including their obsolete staging root."""
    steps = core["steps"]
    first = files["evidence/inventory/argv.json"]
    argv = json.loads(first)
    py, worker = argv[0], argv[4]
    entry = json.loads(files["evidence/preflight/argv.json"])[4]
    cwd = json.loads(files["evidence/inventory/cwd.json"])
    path = PureWindowsPath if PureWindowsPath(cwd).drive else PurePosixPath
    base = path(cwd).parent
    require(
        base.is_absolute()
        and base.name == ".incomplete"
        and path(worker).name == "_snapshot.py"
        and path(entry).parts[-len(ENTRY.parts) :] == ENTRY.parts
        and all(path(v).is_absolute() for v in (py, entry, worker)),
        "recorded_command",
    )
    inp = str(base / "source" / manifest)
    out = base / "batch-output"
    args = [py, "-B", "-s", "-S", entry]
    rid = core["run_id"]
    expected = {
        "inventory": [py, "-I", "-B", "-S", worker, "inventory", rid],
        "seal": [py, "-I", "-B", "-S", worker, "seal", rid],
        "preflight": [*args, "preflight-batch", inp],
        "batch": [*args, "batch", inp, "--output-dir", str(out)],
        "verify-batch": [*args, "verify-batch", str(out), "--evidence"],
        **{
            "verify-" + side: [
                *args,
                "verify-delivery",
                str(out / selected[side] / "delivery"),
            ]
            for side in ("pc", "ppc")
        },
    }
    require([s["step"] for s in steps] == list(expected), "step_sequence")
    responses = {}
    for step in steps:
        name = step["step"]
        basekey = "evidence/" + name + "/"
        start, end = map(datetime.fromisoformat, (step["started"], step["ended"]))
        require(
            start.tzinfo
            and end.tzinfo
            and start <= end
            and type(step["pid"]) is int
            and step["pid"] > 0
            and type(step["elapsed_s"]) in (int, float)
            and step["elapsed_s"] >= 0,
            "execution_metadata",
        )
        require(
            files[basekey + "cwd.json"] == encoded(str(base / name))
            and files[basekey + "argv.json"] == encoded(expected[name]),
            "step_binding",
        )
        # These pinned, successful A13 commands are silent on stderr. Preserve any
        # diagnostic in the private evidence, but never attest to a clean run.
        require(not files[basekey + "stderr.bin"], "unexpected_step_diagnostic")
        record = {k: step[k] for k in ("started", "ended", "pid", "elapsed_s")}
        record.update(
            step=name,
            timeout_s=timeout,
            termination="exited",
            exit_code=0,
            cleanup_requested=False,
        )
        for kind, file in [
            ("argv", "argv.json"),
            ("stdout", "stdout.bin"),
            ("stderr", "stderr.bin"),
        ]:
            record[kind + "_sha256"] = digest(files[basekey + file])
        if name in ("verify-pc", "verify-ppc"):
            record["case_id"] = selected[name[7:]]
        require(same(record, step), "step_metadata")
        responses[name] = document(files[basekey + "stdout.bin"], output=True)
    inventory = {"step": "inventory", "run_id": rid, "files": core["snapshot"]}
    require(
        same(responses["inventory"], inventory)
        and same(
            responses["seal"],
            dict(inventory, step="seal", inventory_sha256=steps[0]["stdout_sha256"]),
        ),
        "input_seal",
    )
    return responses


def validate_execution(files, core):
    """Recompute without access to any saved answer before comparing provider output."""
    from ._water import recompute, transform

    rid = core["run_id"]
    require(
        run_id(rid) and files[".actilca-run"] == rid.encode("ascii"), "run_identity"
    )
    provider_record(core["provider"])
    src = "evidence/source/"
    live = {}
    timeout, raw, manifest, batch = inputs(
        files[src + "request.json"], lambda k: files[src + k], live
    )
    snap = {name: digest(blob) for name, blob in raw.items()}
    require(same(snap, core["snapshot"]), "source_identity")
    selected = _native.select(batch, live["pair_id"])
    paths = {
        c["id"]: (PurePosixPath(manifest).parent / c["input"]).as_posix()
        for c in batch["cases"]
    }
    refs = {selected[k]: paths[selected[k]] for k in ("pc", "ppc")}
    # Only the registered inputs, never the old review or the provider's intensity.
    from decimal import Decimal

    sources = {
        cid: json.loads(raw[name], parse_float=Decimal) for cid, name in refs.items()
    }
    _, ns, nd = transform(sources, refs, live["variant"])
    independent = recompute(ns, nd)
    responses = read_steps(files, core, manifest, selected, timeout)
    work = Snapshot(files) / "evidence"
    folder = work / "batch-output"
    native_names = {"summary.json", "batch-input.json"}
    for c in batch["cases"]:
        cid = c["id"]
        native_names.update(
            cid + "/" + item
            for item in (
                *_native.ARTIFACTS,
                "input/" + c["input"],
                "delivery/delivery-manifest.json",
            )
        )
        native_names.update(cid + "/delivery/" + item for item in _native.FILES)
    hashes = {name: digest((folder / name).read_bytes()) for name in native_names}
    require(same(hashes, core["native_files"]), "native_members")
    _native.preflight(responses["preflight"], batch, live["manifest_sha256"])
    result = responses["batch"]
    cases, pairs = _native.summary(
        result, folder, work / "source" / manifest, batch, live["manifest_sha256"]
    )
    _native.evidence(responses["verify-batch"], result)
    deliveries = {}
    for side in ("pc", "ppc"):
        cid = selected[side]
        require(
            same(responses["verify-" + side], cases[cid]["verification"]),
            "delivery_record",
        )
        deliveries[cid] = hashes[cid + "/delivery/delivery-manifest.json"]
    water = {}
    live.update(run_id=rid, snapshot=snap, native_files=hashes)
    decision = rebuild(work, manifest, batch, live, water.__setitem__)
    calc = document(water["calculation.json"], output=True)
    require(
        all(same(val, calc[key]) for key, val in independent.items()),
        "independent_result",
    )
    require(
        all(files["evidence/water/" + k] == data for k, data in water.items()),
        "water_reconstruction",
    )
    expected = {
        **receipt("run"),
        **live,
        "status": "native_verified",
        "stage": "native_verified",
        "last_completed": "verify-ppc",
        "provider": core["provider"],
        "steps": core["steps"],
        "native_executed": True,
        "delivery_manifests": deliveries,
        "water_comparison": decision,
        "scientific_result": _native.scientific_result(batch, selected, cases, pairs),
    }
    require(same(core, expected), "native_receipt")
    members = (
        {".actilca-run"}
        | {src + name for name in snap}
        | {"evidence/batch-output/" + k for k in hashes}
        | {"evidence/water/" + k for k in water}
    )
    members.update(
        "evidence/" + r["step"] + "/" + f
        for r in core["steps"]
        for f in ("argv.json", "cwd.json", "stdout.bin", "stderr.bin")
    )
    require(set(files) == members, "unexpected_execution_member")
    return water
