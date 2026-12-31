"""Inspect WDR geometry records and report buffer and index validation."""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from formats.rsc import decompress_rsc


def read_u16(data: bytes, offset: int) -> int:
    return struct.unpack_from("<H", data, offset)[0]


def read_u32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def cpu_offset(pointer: int) -> int:
    if pointer == 0 or pointer >> 28 != 0x5:
        raise ValueError(f"Not a CPU pointer: 0x{pointer:08X}")
    return pointer & 0x0FFFFFFF


def graphics_offset(pointer: int, cpu_size: int) -> int:
    if pointer == 0 or pointer >> 28 != 0x6:
        raise ValueError(f"Not a graphics pointer: 0x{pointer:08X}")
    return cpu_size + (pointer & 0x0FFFFFFF)


def in_range(data: bytes, offset: int, size: int) -> bool:
    return offset >= 0 and size >= 0 and offset + size <= len(data)


def inspect_file(path: Path, cpu_size: int) -> dict:
    raw = path.read_bytes()
    data, trailing = decompress_rsc(raw)
    report = {
        "file": str(path),
        "file_size": len(raw),
        "decompressed_size": len(data),
        "cpu_size_assumption": cpu_size,
        "trailing_compressed_bytes": trailing,
        "status": "inspected",
        "errors": [],
        "geometries": [],
    }

    try:
        collection_offset = cpu_offset(read_u32(data, 0x40))
        model_count = read_u16(data, collection_offset + 4)
        model_array_offset = cpu_offset(read_u32(data, collection_offset))

        if not in_range(data, model_array_offset, model_count * 4):
            raise ValueError("Model pointer array is outside the decompressed data")

        report["model_count"] = model_count

        for model_index in range(model_count):
            model_offset = cpu_offset(
                read_u32(data, model_array_offset + model_index * 4)
            )
            geometry_count = read_u16(data, model_offset + 0x08)
            geometry_array_offset = cpu_offset(read_u32(data, model_offset + 0x04))

            if not in_range(data, geometry_array_offset, geometry_count * 4):
                raise ValueError(
                    f"Model {model_index} geometry pointer array is out of range"
                )

            for geometry_index in range(geometry_count):
                geometry_offset = cpu_offset(
                    read_u32(data, geometry_array_offset + geometry_index * 4)
                )
                vertex_count = read_u16(data, geometry_offset + 0x34)
                index_count = read_u32(data, geometry_offset + 0x2C)
                face_count = read_u32(data, geometry_offset + 0x30)
                stride = read_u16(data, geometry_offset + 0x3C)

                vertex_buffer_offset = cpu_offset(
                    read_u32(data, geometry_offset + 0x0C)
                )
                index_buffer_offset = cpu_offset(
                    read_u32(data, geometry_offset + 0x1C)
                )
                vertex_data_pointer = read_u32(data, vertex_buffer_offset + 0x08)
                index_data_pointer = read_u32(data, index_buffer_offset + 0x08)

                vertex_data_offset = graphics_offset(
                    vertex_data_pointer, cpu_size
                )
                index_data_offset = graphics_offset(
                    index_data_pointer, cpu_size
                )
                vertex_bytes = vertex_count * stride
                index_bytes = index_count * 2

                vertex_range_ok = in_range(data, vertex_data_offset, vertex_bytes)
                index_range_ok = in_range(data, index_data_offset, index_bytes)

                item = {
                    "model_index": model_index,
                    "geometry_index": geometry_index,
                    "geometry_offset": f"0x{geometry_offset:X}",
                    "vertex_count": vertex_count,
                    "index_count": index_count,
                    "face_count": face_count,
                    "stride": stride,
                    "vertex_pointer": f"0x{vertex_data_pointer:08X}",
                    "index_pointer": f"0x{index_data_pointer:08X}",
                    "vertex_data_offset": f"0x{vertex_data_offset:X}",
                    "index_data_offset": f"0x{index_data_offset:X}",
                    "vertex_range_ok": vertex_range_ok,
                    "index_range_ok": index_range_ok,
                    "layout_status": (
                        "known_stride" if stride in (36, 52) else "unsupported_stride"
                    ),
                }

                if stride >= 36 and vertex_range_ok:
                    positions = []
                    non_finite_positions = 0
                    for vertex_index in range(vertex_count):
                        offset = vertex_data_offset + vertex_index * stride
                        xyz = struct.unpack_from("<3f", data, offset)
                        if all(math.isfinite(value) for value in xyz):
                            positions.append(xyz)
                        else:
                            non_finite_positions += 1

                    item["non_finite_positions"] = non_finite_positions
                    if positions:
                        item["bounds_min"] = [
                            min(point[axis] for point in positions)
                            for axis in range(3)
                        ]
                        item["bounds_max"] = [
                            max(point[axis] for point in positions)
                            for axis in range(3)
                        ]

                if index_range_ok:
                    indices = struct.unpack_from(
                        f"<{index_count}H", data, index_data_offset
                    ) if index_count else ()
                    regular = [value for value in indices if value != 0xFFFF]
                    item["sentinel_0xffff_count"] = len(indices) - len(regular)
                    item["index_min"] = min(regular) if regular else None
                    item["index_max"] = max(regular) if regular else None
                    item["indices_out_of_vertex_range"] = sum(
                        value >= vertex_count for value in regular
                    )
                else:
                    item["indices_out_of_vertex_range"] = None

                item["face_count_matches"] = (
                    index_count % 3 == 0 and face_count == index_count // 3
                )
                report["geometries"].append(item)

        report["status"] = (
            "needs_review"
            if any(
                not item["vertex_range_ok"]
                or not item["index_range_ok"]
                or item["layout_status"] == "unsupported_stride"
                or item["indices_out_of_vertex_range"] not in (0, None)
                for item in report["geometries"]
            )
            else "structurally_consistent"
        )

    except (ValueError, struct.error, IndexError) as exc:
        report["status"] = "inspection_error"
        report["errors"].append(str(exc))

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wdr", nargs="+", type=Path)
    parser.add_argument(
        "--cpu-size",
        type=lambda value: int(value, 0),
        default=0x1000,
        help="Assumed CPU segment size; 0x1000 is verified only for w_bat.wdr",
    )
    parser.add_argument("--json", type=Path, help="Write a JSON report")
    args = parser.parse_args()

    reports = []
    for path in args.wdr:
        try:
            result = inspect_file(path, args.cpu_size)
        except Exception as exc:
            result = {"file": str(path), "status": "file_error", "errors": [str(exc)]}
        reports.append(result)

        print(f"\n{path.name}: {result['status']}")
        for key in ("model_count", "cpu_size_assumption"):
            if key in result:
                print(f"  {key}: {result[key]}")
        for geometry in result.get("geometries", []):
            print(
                "  model {model_index}, geometry {geometry_index}: "
                "{vertex_count} vertices, {index_count} indices, stride {stride}, "
                "vertex range={vertex_range_ok}, index range={index_range_ok}, "
                "index max={index_max}, out-of-range={indices_out_of_vertex_range}, "
                "layout={layout_status}".format(**geometry)
            )
        for error in result.get("errors", []):
            print(f"  ERROR: {error}")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(reports, indent=2), encoding="utf-8")
        print(f"\nJSON report: {args.json}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())