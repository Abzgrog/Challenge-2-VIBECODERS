from __future__ import annotations

import argparse
import json
from pathlib import Path

from .api import analyze, serve
from .catalog import DEFAULT_CATALOG, validate_catalog
from .data import read_config, read_csv_files


def main() -> None:
    parser = argparse.ArgumentParser(description="Dr. House manufacturing backend")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    commands = parser.add_subparsers(dest="command", required=True)
    diagnosis = commands.add_parser("diagnose")
    diagnosis.add_argument("--incident", type=Path, required=True)
    diagnosis.add_argument("--top", type=int, default=4)
    prediction = commands.add_parser("forecast")
    prediction.add_argument("--request", type=Path, required=True)
    for command in (diagnosis, prediction):
        command.add_argument("--csv", type=Path, nargs="+", required=True)
    api = commands.add_parser("serve")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        catalog = validate_catalog(read_config(args.catalog))
        if args.command == "serve":
            serve(args.host, args.port, catalog)
            return
        events = read_csv_files(args.csv)
        payload = {"events": events}
        if args.command == "diagnose":
            payload.update(incident=read_config(args.incident), top=args.top)
        else:
            payload["request"] = read_config(args.request)
        print(json.dumps(analyze(args.command, payload, catalog), indent=2, ensure_ascii=True, allow_nan=False))
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError) as exc:
        parser.exit(2, f"Error: {exc}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
