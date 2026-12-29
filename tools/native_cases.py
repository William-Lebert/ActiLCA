"""Build reproducible, synthetic acceptance variants from a local PiezoLCA 2.7.0 A13.

No source from the provider is imported or executed. Nothing is downloaded.
"""

import argparse
import hashlib
import json
from pathlib import Path

ORIGINAL = "2a86776c6f96304877cfff41169ad66b675a40a30fa96b82d5745fda35c3e95d"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return (json.dumps(data, indent=2, ensure_ascii=True) + "\n").encode()


def create(source, output):
    raw = (source / "paired-batch.json").read_bytes()
    if sha(raw) != ORIGINAL:
        raise ValueError("Expected original 2.7.0 synthetic manifest")
    inputs = {}
    for case in json.loads(raw)["cases"]:
        blob = (source / case["input"]).read_bytes()
        if sha(blob) != case["sha256"]:
            raise ValueError("Case input mismatch")
        inputs[case["id"]] = blob
    output.mkdir()
    for name in ("criterion", "two", "reordered", "shared"):
        dst = output / name
        dst.mkdir()
        batch = json.loads(raw)
        for case in list(batch["cases"]):
            mode = case["id"]
            data = json.loads(inputs[mode])
            if name == "criterion" and mode == "PPC":
                data["service"]["criterion"]["value"] = 3.1
                payload = encode(data)
                case["sha256"] = sha(payload)
            else:
                payload = inputs[mode]
            (dst / case["input"]).write_bytes(payload)
            if name == "criterion" or (name == "shared" and mode == "PC"):
                continue
            # Keep the declared service and common stock. Assign distinct
            # observation, water, meter, attempt, delivery and run identities.
            second = json.loads(inputs[mode])
            water = second["water_batches"][0]
            attempt = water["attempts"][0]
            terminal = second["terminal_deliveries"][0]
            second["run_id"] = attempt["attempt_id"] = terminal[
                "terminal_attempt_id"
            ] = f"SYN-{mode}-02"
            water["water_batch_id"] = terminal["water_batch_id"] = (
                f"SYN-WATER-{mode}-02"
            )
            terminal["delivery_id"] = f"SYN-DELIVERY-{mode}-02"
            for sample in [*attempt["samples"], terminal["sample"]]:
                sample["source"] = sample["sample_id"] = sample["sample_id"].replace(
                    mode + "-", mode + "2-"
                )
            meter = attempt["activities"][0]
            meter["activity_id"] = meter["flow_name"] = mode + "2-total-meter"
            if mode == "PPC":
                meter["quantity"]["value"] = 0.9
                terminal["net_delivery"]["value"] = 0.9
            payload = encode(second)
            filename = mode.lower() + "2.json"
            (dst / filename).write_bytes(payload)
            batch["cases"].append(
                dict(case, id=mode + "2", input=filename, sha256=sha(payload))
            )
        if name != "criterion":
            batch["pairs"].append(
                {
                    "id": "pair-2",
                    "pc": "PC" if name == "shared" else "PC2",
                    "ppc": "PPC2",
                }
            )
        if name == "reordered":
            batch["cases"].reverse()
            batch["pairs"].reverse()
        data = encode(batch)
        (dst / "paired-batch.json").write_bytes(data)
        print(name, sha(data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    create(args.source, args.output)
