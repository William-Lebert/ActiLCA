import argparse
import json

from . import __version__, import_file, inspect_file, review_file, verify_run
from .provider import EXIT, check_provider
from .run import run_study


def main():
    parser = argparse.ArgumentParser(
        prog="actilca", description="Check and normalize exchange/1 records locally."
    )
    parser.add_argument("--version", action="version", version=f"ActiLCA {__version__}")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser(
        "inspect", help="Check CSV or JSON without writing files"
    ).add_argument("file")
    load = sub.add_parser("import", help="Export standard records and receipt")
    load.add_argument("file")
    load.add_argument("--output-dir", required=True)
    review = sub.add_parser("review", help="Review two cases and export a local report")
    review.add_argument("file")
    review.add_argument("--spec", required=True)
    review.add_argument("--output-dir", required=True)
    provider = sub.add_parser("provider", help="Check one registered local program")
    check = provider.add_subparsers(dest="provider_action", required=True)
    check.add_parser("check", allow_abbrev=False).add_argument(
        "--config", required=True, action="append"
    )
    run = sub.add_parser(
        "run",
        allow_abbrev=False,
        help="Run local PiezoLCA for registered synthetic inputs, or use --prepare-only",
    )
    run.add_argument("request")
    run.add_argument("--config", required=True, action="append")
    run.add_argument("--output-dir", required=True, action="append")
    run.add_argument(
        "--prepare-only",
        action="store_true",
        help="Check and seal inputs without native calculation",
    )
    run.add_argument(
        "--parent-run",
        action="append",
        help="Explicit, separately checked parent directory",
    )
    run.add_argument(
        "--parent-sha256",
        action="append",
        help="Independently retained parent run digest",
    )
    verify = sub.add_parser(
        "verify-run",
        allow_abbrev=False,
        help="Reconstruct stored evidence offline. No new native execution.",
    )
    verify.add_argument("folder")
    verify.add_argument(
        "--expected-sha256", action="append", help="Independently retained root digest"
    )
    args = parser.parse_args()
    for opt in ("expected_sha256", "parent_run", "parent_sha256"):
        value = getattr(args, opt, None)
        if value is not None:
            if len(value) != 1:
                parser.error("Repeated option")
            setattr(args, opt, value[0])
    if args.action in ("provider", "run"):
        if len(args.config) != 1:
            parser.error("Specify exactly one --config.")
        if args.action == "run" and len(args.output_dir) != 1:
            parser.error("Specify exactly one --output-dir.")
    try:
        if args.action == "provider":
            result = check_provider(args.config[0])
        elif args.action == "run":
            result = run_study(
                args.request,
                config=args.config[0],
                output_dir=args.output_dir[0],
                prepare_only=args.prepare_only,
                parent_run=args.parent_run,
                parent_sha256=args.parent_sha256,
            )
        elif args.action == "verify-run":
            result = verify_run(args.folder, expected_sha256=args.expected_sha256)
        elif args.action == "review":
            result = review_file(args.file, spec=args.spec, output_dir=args.output_dir)
        elif args.action == "inspect":
            result = inspect_file(args.file)
        else:
            result = import_file(args.file, output_dir=args.output_dir)
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    except BrokenPipeError:
        return 1
    except KeyboardInterrupt:
        return 130
    return {
        **EXIT,
        "reviewed": 0,
        "verified": 0,
        "internal_error": 1,
        "valid": 0,
        "imported": 0,
        "invalid": 2,
        "io_error": 1,
    }[result["status"]]
