"""Isolated standard-library worker. Only inspect the private copy of the job."""

import hashlib
import json
import sys
from pathlib import Path


def inventory(directory):
    result = {}
    for item in directory.rglob("*"):
        if item.is_dir() and not item.is_symlink():
            continue
        if item.is_symlink() or not item.is_file():
            raise ValueError("Unexpected snapshot member")
        result[item.relative_to(directory).as_posix()] = hashlib.sha256(
            item.read_bytes()
        ).hexdigest()
    return result


if __name__ == "__main__":
    action, run_id = sys.argv[1:]
    data = inventory(Path("../source"))
    evidence = {"step": action, "run_id": run_id, "files": data}
    if action == "seal":
        first = Path("../inventory/stdout.bin").read_bytes()
        evidence["inventory_sha256"] = hashlib.sha256(first).hexdigest()
    print(json.dumps(evidence, sort_keys=True))
