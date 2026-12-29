"""Stage one tests. No provider software, private data or answers required."""

import errno
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from actilca import check_provider, provider, run, run_study
from actilca._process import execute


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


class Preparation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "local source"
        self.entries = self.source / "piezocatalysis-lca-modeling" / "scripts"
        self.entries.mkdir(parents=True)
        # Synthetic pins for unit tests only. The acceptance run checks both
        # unmodified release pins with an independently supplied archive.
        self.script = self.entries / "piezolca.py"
        self.script.write_bytes(b"raise RuntimeError('must not execute')\n")
        self.helper = self.entries / "helper.py"
        self.helper.write_bytes(b"v=1\n")
        text = "".join(
            f"{sha(file.read_bytes())}  {file.name}\n"
            for file in [self.helper, self.script]
        )
        self.enterContext(patch.object(provider, "TREE", sha(text.encode())))
        self.cfg = self.root / "private.json"
        self.params = {
            **provider.PIN,
            "source_root": str(self.source),
            "python": sys.executable,
        }
        save(self.cfg, self.params)
        self.inputs = self.root / "输入 空格"
        self.inputs.mkdir()
        self.manifest = self.inputs / "paired.json"
        self.request = self.inputs / "request.json"
        cases = []
        for key in ["PC", "PPC"]:
            name = key + ".json"
            path = self.inputs / name
            save(path, {"example": key})
            cases.append({"id": key, "input": name, "sha256": sha(path.read_bytes())})
        save(
            self.manifest,
            {
                "schema_version": "piezolca.foreground-batch/2",
                "cases": cases,
                "pairs": [{"id": "pair-1", "pc": "PC", "ppc": "PPC"}],
            },
        )
        digest = sha(self.manifest.read_bytes())
        self.enterContext(patch.object(run, "A13", digest))
        self.obj = {
            **run.REQUEST,
            "timeout_s": 15,
            "input": {"manifest": "paired.json", "sha256": digest, "pair_id": "pair-1"},
        }
        save(self.request, self.obj)

    def prepare(self, name="new", **opts):
        return run_study(
            self.request,
            config=self.cfg,
            output_dir=self.root / name,
            prepare_only=True,
            **opts,
        )

    def fail_code(self, report, code):
        self.assertEqual(report["issues"][0]["code"], code)
        self.assertFalse(report["native_executed"])
        self.assertNotIn(report["status"], ("checked", "prepared"))

    def test_D02_no_discovery_and_no_fallback(self):
        self.assertEqual(check_provider()["status"], "missing")
        ready = check_provider(self.cfg)
        self.assertEqual(ready["available"], ["prepare", *provider.NATIVE])
        self.assertEqual(ready["unavailable"], [])
        self.assertFalse(ready["native_executed"])
        self.assertNotIn(str(self.root), json.dumps(ready))
        native = run_study(
            self.request, config=self.root / "absent", output_dir=self.root / "blocked"
        )
        self.fail_code(native, "configuration_missing")
        self.assertEqual(native["status"], "missing")
        self.assertFalse((self.root / "blocked").exists())
        for key, wanted in [
            ("source_root", "entry_missing"),
            ("python", "interpreter_missing"),
        ]:
            save(self.cfg, {**self.params, key: str(self.root / "absent")})
            self.fail_code(self.prepare(), wanted)
        self.cfg.unlink()
        self.fail_code(self.prepare(), "configuration_missing")

    def test_D03_hash_all_sources_again_on_each_call(self):
        self.assertEqual(check_provider(self.cfg)["status"], "checked")
        self.helper.write_bytes(b"v=2\n")
        self.fail_code(self.prepare(), "source_mismatch")
        self.helper.write_bytes(b"v=1\n")
        self.script.write_bytes(b"print('2.7.0')")
        self.fail_code(check_provider(self.cfg), "source_mismatch")

    def test_D04_D05_trust_only_registration(self):
        for key, val in [
            ("version", "main"),
            ("version", "2.7.1"),
            ("commit", "main"),
            ("python", str(self.request)),
            ("source_root", "../repo"),
            ("schema_version", "actilca.provider/2"),
            ("command", "other"),
            ("entry", str(self.request)),
        ]:
            with self.subTest(key=key, val=val):
                save(self.cfg, {**self.params, key: val})
                self.assertEqual(self.prepare()["status"], "invalid")
        save(self.cfg, self.params)
        for key, val in [
            ("provider_ref", "elsewhere"),
            ("operation", str(self.request)),
            ("profile", "other"),
            ("command", "batch"),
            ("python", sys.executable),
            ("run_id", "old"),
            ("timeout_s", False),
            ("timeout_s", 0),
            ("timeout_s", 1.5),
            ("timeout_s", 86401),
        ]:
            with self.subTest(key=key, val=val):
                save(self.request, {**self.obj, key: val})
                self.assertEqual(self.prepare()["status"], "invalid")
        self.assertFalse((self.root / "new").exists())

    def test_D05_ambiguous_command_line(self):
        args = [
            sys.executable,
            "-I",
            "-m",
            "actilca",
            "run",
            self.request,
            "--prepare-only",
            "--config",
            self.cfg,
            "--output-dir",
            self.root / "out",
        ]
        for suffix in (
            ["--config", self.cfg],
            ["--output-dir", self.root / "other"],
            ["--command", "batch"],
        ):
            result = subprocess.run(args + suffix, check=False, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)
        self.assertFalse((self.root / "out").exists())
        self.assertFalse((self.root / "other").exists())

    def test_D05_D11_references_are_relative_and_do_not_follow_links(self):
        for path in [
            "..",
            "../paired.json",
            "/tmp/data",
            "C:/data",
            r"..\x.json",
            "./paired.json",
            "a//b",
            "",
            None,
            "x\u0000y",
            str(self.manifest),
        ]:
            save(
                self.request,
                {**self.obj, "input": {**self.obj["input"], "manifest": path}},
            )
            self.fail_code(self.prepare(), "invalid_reference")
        if os.name == "posix":
            alias = self.inputs / "alias"
            alias.symlink_to(self.manifest)
            save(
                self.request,
                {**self.obj, "input": {**self.obj["input"], "manifest": "alias"}},
            )
            self.fail_code(self.prepare(), "linked_input")
            self.helper.rename(self.root / "saved")
            self.helper.symlink_to(self.root / "saved")
            self.fail_code(check_provider(self.cfg), "linked_source")

    def test_D06_study_pair_and_byte_binding(self):
        save(self.request, {**self.obj, "study_id": "other"})
        self.fail_code(self.prepare(), "study_id_mismatch")
        for key, val, code in [
            ("pair_id", "pair-2", "pair_mismatch"),
            ("sha256", "0" * 64, "manifest_digest_mismatch"),
        ]:
            save(self.request, {**self.obj, "input": {**self.obj["input"], key: val}})
            report = self.prepare()
            self.fail_code(report, code)
            self.assertEqual(report["manifest_sha256"], sha(self.manifest.read_bytes()))
        altered = self.manifest.read_bytes() + b" "
        self.manifest.write_bytes(altered)
        save(
            self.request,
            {**self.obj, "input": {**self.obj["input"], "sha256": sha(altered)}},
        )
        self.fail_code(self.prepare(), "unregistered_study_input")
        self.manifest.write_bytes(altered[:-1])
        save(self.request, self.obj)
        target = self.inputs / "PPC.json"
        target.write_bytes(b"{}")
        r = self.prepare()
        self.fail_code(r, "case_digest_mismatch")
        self.assertEqual(r["cases"][-1]["sha256"], sha(b"{}"))
        self.assertFalse(r["steps"])

    def test_D07_D08_repetition_and_no_overwrite(self):
        before = {x: sha(x.read_bytes()) for x in self.inputs.iterdir()}
        first = self.prepare("第 一")
        second = self.prepare("第 二")
        self.assertEqual(first["status"], "prepared")
        self.assertEqual(second["status"], "prepared")
        self.assertNotEqual(first["run_id"], second["run_id"])
        self.assertEqual(first["snapshot"], second["snapshot"])
        self.assertIsNone(first["scientific_result"])
        self.assertEqual(first["last_completed"], "seal")
        dest = self.root / "第 一"
        self.fail_code(self.prepare("第 一"), "FileExistsError")
        self.assertEqual(first, json.loads((dest / "prepared.json").read_bytes()))
        self.assertNotIn(str(self.root), json.dumps(first))
        for step in first["steps"]:
            step_path = dest / "evidence" / step["step"]
            for stream in ("stderr", "stdout"):
                self.assertEqual(
                    step[stream + "_sha256"],
                    sha((step_path / (stream + ".bin")).read_bytes()),
                )
        self.assertEqual(
            before, {x: sha(x.read_bytes()) for x in self.inputs.iterdir()}
        )

    def test_D11_cross_run_and_existing_input(self):
        self.assertEqual(self.prepare()["status"], "prepared")
        self.fail_code(self.prepare(self.request), "FileExistsError")
        self.fail_code(self.prepare(self.inputs), "FileExistsError")
        self.fail_code(self.prepare(self.source / "overwrite"), "output_in_provider")
        self.fail_code(self.prepare("new/evidence/second"), "cross_run_path")
        self.request = self.root / "new/evidence/source/request.json"
        self.fail_code(self.prepare("second"), "cross_run_path")

    def test_D11_closed_packages_remain_verifiable(self):
        import actilca

        example = Path(__file__).resolve().parents[1] / "examples"
        reviewed = self.root / "review"
        src = example / "review/14-water"
        result = actilca.review_file(
            src / "source.json", spec=src / "review.json", output_dir=reviewed
        )
        imported = self.root / "import"
        exported = actilca.import_file(
            example / "valid/generic.json", output_dir=imported
        )
        self.assertEqual(exported["status"], "imported")
        for folder in (reviewed, imported):
            self.fail_code(self.prepare(folder / "new"), "cross_run_path")
            self.assertFalse((folder / "new").exists())
        self.assertTrue(
            actilca.verify_package(reviewed, manifest_sha256=result["manifest_sha256"])
        )

    def test_D11_source_change_and_snapshot_change(self):
        external = self.inputs / "PC.json"
        original = external.read_bytes()
        for where in ("original", "snapshot"):

            def replace(argv, folder, timeout, step, where=where):
                result = execute(argv, folder, timeout, step)
                if step["step"] == "inventory":
                    change = (
                        external
                        if where == "original"
                        else folder.parent / "source/PC.json"
                    )
                    change.write_bytes(b"changed")
                return result

            with patch.object(run, "execute", replace):
                result = self.prepare(where)
            if where == "original":
                self.assertEqual(result["status"], "prepared")
                self.assertEqual(
                    (self.root / where / "evidence/source/PC.json").read_bytes(),
                    original,
                )
                self.fail_code(self.prepare("retry"), "case_digest_mismatch")
                external.write_bytes(original)
            else:
                self.fail_code(result, "snapshot_mismatch")
                self.assertEqual(result["last_completed"], "inventory")
                self.assertFalse((self.root / where / "prepared.json").exists())

    def fault(self, name, argv, timeout=8):
        # Only replace the second command in the test process. The actual launcher,
        # files, process group, signal handling and response validation are exercised.
        def inject(args, folder, seconds, step):
            if step["step"] == "seal":
                return execute(argv, folder, timeout, step)
            return execute(args, folder, seconds, step)

        with patch.object(run, "execute", inject):
            report = self.prepare(name)
        path = self.root / name
        self.assertEqual(report["last_completed"], "inventory")
        self.assertEqual(report["stage"], "seal")
        self.assertFalse((path / "prepared.json").exists())
        self.assertFalse((path / "run.json").exists())
        self.assertEqual(json.loads((path / "failure.json").read_bytes()), report)
        return report

    def test_D09_failed_launch_exit_and_retry(self):
        report = self.fault("launch", [str(self.root / "no-program")])
        self.fail_code(report, "FileNotFoundError")
        self.assertIsNone(report["steps"][-1]["exit_code"])
        report = self.fault(
            "exit",
            [
                sys.executable,
                "-I",
                "-c",
                "import sys;sys.stderr.buffer.write(b'error\\xff');sys.exit(8)",
            ],
        )
        self.fail_code(report, "step_failed")
        self.assertEqual(report["steps"][-1]["exit_code"], 8)
        self.assertEqual(
            (self.root / "exit/.incomplete/seal/stderr.bin").read_bytes(), b"error\xff"
        )
        self.fail_code(self.prepare("exit"), "FileExistsError")
        self.assertEqual(self.prepare("retry")["status"], "prepared")

    def test_D09_write_full(self):
        write = Path.write_bytes

        def full(path, data):
            if path.name == ".receipt.tmp":
                raise OSError(errno.ENOSPC, "No space")
            return write(path, data)

        with patch.object(Path, "write_bytes", full):
            report = self.prepare("disk")
        self.assertEqual(report["status"], "io_error")
        self.fail_code(report, "disk_full")
        self.assertEqual(report["issues"][-1]["code"], "failure_record_unwritable")
        self.assertNotIn("prepared.json", os.listdir(self.root / "disk"))
        self.assertEqual(self.prepare("retry")["status"], "prepared")

    def test_D09_timeout_and_descendants(self):
        cmd = [sys.executable, "-I", "-c", "import time;time.sleep(30)"]
        if os.name == "posix":
            cmd[-1] = (
                "import time,sys,subprocess\n"
                "child=subprocess.Popen([sys.executable,'-I','-c','import time; time.sleep(30)'])\n"
                "print(child.pid,flush=True)\n"
                "time.sleep(30)"
            )
        report = self.fault("late", cmd, 1)
        self.fail_code(report, "step_timeout")
        step = report["steps"][-1]
        self.assertEqual(step["termination"], "timeout")
        self.assertIsNotNone(step["exit_code"])
        self.assertTrue(step["cleanup_requested"])
        if os.name == "posix":
            self.assert_child_stopped("late")

    def assert_child_stopped(self, name):
        pid = int((self.root / name / ".incomplete/seal/stdout.bin").read_text())
        for _ in range(100):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            # An orphaned zombie in a container can await reaping by PID 1.
            if sys.platform.startswith("linux"):
                try:
                    stat = Path(f"/proc/{pid}/stat").read_text()
                except (FileNotFoundError, ProcessLookupError):
                    # Reaped between kill(0) and read. Confirm with the next PID probe.
                    pass
                else:
                    if stat.rsplit(")", 1)[1].split()[0] == "Z":
                        return
            time.sleep(0.02)
        self.fail("Step left a running child")

    @unittest.skipUnless(os.name == "posix", "POSIX group and SIGINT")
    def test_D09_leftover_and_interrupt(self):
        report = self.fault(
            "residual",
            [
                sys.executable,
                "-I",
                "-c",
                "import sys,subprocess;print(subprocess.Popen([sys.executable,'-I','-c','import time;time.sleep(30)']).pid)",
            ],
        )
        self.fail_code(report, "residual_process")
        self.assert_child_stopped("residual")
        report = self.fault(
            "interrupt",
            [
                sys.executable,
                "-I",
                "-c",
                "import os,signal,time;os.kill(os.getppid(),signal.SIGINT);time.sleep(30)",
            ],
        )
        self.fail_code(report, "interrupted")
        self.assertEqual(report["status"], "interrupted")
        self.assertEqual(report["steps"][-1]["termination"], "interrupted")
        self.assertTrue(report["steps"][-1]["cleanup_requested"])
        self.assertIsNotNone(report["steps"][-1]["exit_code"])
        self.assertEqual(self.prepare("retry")["status"], "prepared")

    def test_D10_strict_input_and_step_bytes(self):
        inputs = [
            b'{"a":1,"a":1}',
            b'{"a":NaN}',
            b'{"a":1e999}',
            b"{}{}",
            b'{"a":',
            b'{"a":"\xff"}',
        ]
        original = self.request.read_bytes()
        for i, bad in enumerate(inputs):
            with self.subTest(i=i):
                self.request.write_bytes(bad)
                self.fail_code(self.prepare(), "invalid_json")
                self.request.write_bytes(original)
                reply = self.fault(
                    str(i),
                    [
                        sys.executable,
                        "-I",
                        "-c",
                        f"import sys;sys.stdout.buffer.write({bad!r})",
                    ],
                )
                self.fail_code(reply, "invalid_step_json")
                self.assertEqual(reply["steps"][-1]["exit_code"], 0)
                self.assertEqual(
                    (self.root / str(i) / ".incomplete/seal/stdout.bin").read_bytes(),
                    bad,
                )
        reply = self.fault(
            "bool", [sys.executable, "-I", "-c", "print('{\"files\":true}')"]
        )
        self.fail_code(reply, "snapshot_mismatch")
