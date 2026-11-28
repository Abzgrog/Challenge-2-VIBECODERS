"""Local JSON transport for the Windows desktop client."""

import json
import sys
from pathlib import Path

from .__main__ import DEFAULT_CATALOG, analyze, validate_catalog
from .data import read_config, read_csv_files


def dispatch(request: dict) -> dict:
    action = request["action"]
    if action == "import_csv":
        return {"events": read_csv_files([Path(name) for name in request["paths"]])}
    catalog = validate_catalog(read_config(DEFAULT_CATALOG))
    if action == "catalog":
        return {"templates": [{"id": item["id"], "label": item["label"]}
                              for item in catalog["templates"]]}
    if action in {"diagnose", "forecast"}:
        return analyze(action, request, catalog)
    raise ValueError(f"Unknown desktop action: {action}")


def main() -> None:
    try:
        result = dispatch(json.load(sys.stdin))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError) as exc:
        result = {"error": str(exc)}
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))


if __name__ == "__main__":
    main()
