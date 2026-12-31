"""Inventory GTA IV model resources and validate their outer RSC container."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from formats.binary_reader import BinaryReadError
from formats.rsc import inspect_rsc_file

MODEL_EXTENSIONS = {".wdr", ".wdd", ".wft"}
DEFAULT_MODELS_DIR = Path.home() / "Desktop" / "IV" / "models"


def inspect_file(path: Path) -> dict[str, object]:
    raw = path.read_bytes()
    record: dict[str, object] = {
        "name": path.name,
        "path": str(path),
        "extension": path.suffix.lower(),
        "file_size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "first_16_bytes_hex": raw[:16].hex(" "),
    }
    if path.suffix.lower() not in MODEL_EXTENSIONS:
        record["status"] = "unsupported_extension"
        return record
    try:
        resource = inspect_rsc_file(path)
    except BinaryReadError as exc:
        record["status"] = "invalid_rsc"
        record["error"] = str(exc)
        return record
    record["status"] = "rsc_container_valid"
    record["rsc"] = resource.to_dict()
    record["semantic_parse"] = "not_implemented"
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models_dir", nargs="?", type=Path, default=DEFAULT_MODELS_DIR)
    parser.add_argument("--recursive", action="store_true", help="scan subdirectories")
    parser.add_argument("--json", dest="json_path", type=Path, help="write a JSON report")
    args = parser.parse_args()

    if not args.models_dir.is_dir():
        parser.error(f"models directory does not exist: {args.models_dir}")
    iterator = args.models_dir.rglob("*") if args.recursive else args.models_dir.iterdir()
    files = sorted(
        path for path in iterator
        if path.is_file() and path.suffix.lower() in MODEL_EXTENSIONS
    )
    records = []
    for path in files:
        try:
            records.append(inspect_file(path))
        except OSError as exc:
            records.append({"name": path.name, "path": str(path), "status": "read_error", "error": str(exc)})

    counts = {extension: sum(path.suffix.lower() == extension for path in files) for extension in sorted(MODEL_EXTENSIONS)}
    valid_count = sum(record.get("status") == "rsc_container_valid" for record in records)
    report = {
        "models_directory": str(args.models_dir.resolve()),
        "file_count": len(records),
        "valid_rsc_count": valid_count,
        "extension_counts": counts,
        "files": records,
    }
    print(f"GaRAGE model inspection: {len(records)} files; {valid_count} valid RSC containers")
    for record in records:
        rsc = record.get("rsc", {})
        decoded = rsc.get("decompressed_size", "-") if isinstance(rsc, dict) else "-"
        print(f"{record['status']:20} {record['name']} ({record['file_size']} bytes; decoded={decoded})")
    if args.json_path:
        args.json_path.parent.mkdir(parents=True, exist_ok=True)
        args.json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"JSON report: {args.json_path}")
    return 0 if valid_count == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
