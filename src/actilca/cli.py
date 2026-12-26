import argparse
import json

from . import __version__, import_file, inspect_file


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
    args = parser.parse_args()
    try:
        result = (
            inspect_file(args.file)
            if args.action == "inspect"
            else import_file(args.file, output_dir=args.output_dir)
        )
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    except KeyboardInterrupt:
        return 130
    return {"valid": 0, "imported": 0, "invalid": 2, "io_error": 1}[result["status"]]
