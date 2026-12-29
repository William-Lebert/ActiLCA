import argparse
import json

from . import __version__, import_file, inspect_file, review_file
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
    args = parser.parse_args()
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
            )
        elif args.action == "review":
            result = review_file(args.file, spec=args.spec, output_dir=args.output_dir)
        elif args.action == "inspect":
            result = inspect_file(args.file)
        else:
            result = import_file(args.file, output_dir=args.output_dir)
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    except KeyboardInterrupt:
        return 130
    return {
        **EXIT,
        "reviewed": 0,
        "internal_error": 1,
        "valid": 0,
        "imported": 0,
        "invalid": 2,
        "io_error": 1,
    }[result["status"]]
