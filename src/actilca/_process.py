"""Execute a fixed local step in a private work directory and retain raw streams."""

import os
import signal
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from .exchange import digest, encoded
from .provider import Stopped, document


def _stop(process):
    """Stop this job only, including children that survived their parent."""
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            return False
    elif process.poll() is None:
        # No shell, command lookup or caller-provided arguments.
        tool = Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"
        try:
            subprocess.run(
                [tool, "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            process.kill()
    else:
        return False
    return True


def capture(argv, folder, timeout, step):
    """The caller supplies a built-in argv, never a field from a request."""
    step.update(
        started=datetime.now(UTC).isoformat(),
        exit_code=None,
        termination="not_started",
        timeout_s=timeout,
    )
    folder.mkdir()
    # This metadata stays with private diagnostics, never in the JSON response.
    (folder / "argv.json").write_bytes(encoded(argv))
    step["argv_sha256"] = digest(encoded(argv))
    (folder / "cwd.json").write_bytes(encoded(str(folder)))
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    env.update(
        HOME=str(folder),
        USERPROFILE=str(folder),
        TMPDIR=str(folder),
        TEMP=str(folder),
        TMP=str(folder),
    )
    out, err = folder / "stdout.bin", folder / "stderr.bin"
    raw = b""
    start = time.monotonic()
    try:
        with out.open("xb") as stdout, err.open("xb") as stderr:
            start = time.monotonic()
            proc = subprocess.Popen(
                argv,
                cwd=folder,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                start_new_session=os.name == "posix",
            )
            step["pid"] = proc.pid
            try:
                proc.wait(timeout=max(0, timeout - (time.monotonic() - start)))
                step["termination"] = "exited"
            except subprocess.TimeoutExpired:
                step["termination"] = "timeout"
                raise Stopped("step_timeout", "io_error") from None
            except KeyboardInterrupt:
                step["termination"] = "interrupted"
                raise
            finally:
                killed = _stop(proc)
                step["exit_code"] = proc.wait()
                step["cleanup_requested"] = killed
            if killed:
                raise Stopped("residual_process", "io_error")
    finally:
        step.update(
            ended=datetime.now(UTC).isoformat(), elapsed_s=time.monotonic() - start
        )
        if out.is_file():
            raw = out.read_bytes()
            step["stdout_sha256"] = digest(raw)
        if err.is_file():
            step["stderr_sha256"] = digest(err.read_bytes())
    return raw


def execute(argv, folder, timeout, step):
    raw = capture(argv, folder, timeout, step)
    if step["exit_code"] != 0:
        raise Stopped("step_failed", "io_error")
    return document(raw, output=True)
