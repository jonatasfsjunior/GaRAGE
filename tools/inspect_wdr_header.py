"""Inspect the documented top-level fields of one decompressed GTA IV WDR."""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from formats.rsc import decompress_rsc


def read_u32(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise ValueError(f"read outside data at 0x{offset:X}")
    return struct.unpack_from("<I", data, offset)[0]


def read_floats(data: bytes, offset: int, count: int) -> tuple[float, ...]:
    end = offset + count * 4
    if offset < 0 or end > len(data):
        raise ValueError(f"read outside data at 0x{offset:X}")
    return struct.unpack_from("<" + "f" * count, data, offset)


def cpu_offset(pointer: int) -> int:
    """Decode a GTA IV CPU pointer while leaving other pointer types unsupported."""
    if pointer == 0:
        return 0
    if pointer >> 28 != 0x5:
        raise ValueError(f"expected a CPU pointer, got 0x{pointer:08X}")
    return pointer & 0x0FFFFFFF


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wdr", type=Path)
    args = parser.parse_args()

    raw = args.wdr.read_bytes()
    data, trailing = decompress_rsc(raw)

    if len(data) < 0x90:
        raise ValueError("decompressed resource is too small for a WDR header")

    vtable = read_u32(data, 0x00)
    header_length_pointer = read_u32(data, 0x04)
    shader_pointer = read_u32(data, 0x08)
    skeleton_pointer = read_u32(data, 0x0C)
    center = read_floats(data, 0x10, 4)
    bounds_min = read_floats(data, 0x20, 4)
    bounds_max = read_floats(data, 0x30, 4)
    model_collection_pointer = read_u32(data, 0x40)
    object_count = read_u32(data, 0x60)

    print(f"File: {args.wdr}")
    print(f"Decompressed size: 0x{len(data):X} bytes")
    print(f"Trailing compressed bytes: {trailing}")
    print(f"VTable: 0x{vtable:08X}")
    print(f"Header length pointer: 0x{header_length_pointer:08X}")
    print(f"Shader group pointer: 0x{shader_pointer:08X}")
    print(f"Skeleton pointer: 0x{skeleton_pointer:08X}")
    print(f"Center: {center}")
    print(f"Bounds min: {bounds_min}")
    print(f"Bounds max: {bounds_max}")
    print(f"Model collection pointer: 0x{model_collection_pointer:08X}")
    print(f"Object count: {object_count}")

    if model_collection_pointer:
        collection_offset = cpu_offset(model_collection_pointer)
        if collection_offset + 8 > len(data):
            raise ValueError("model collection header points outside the resource")
        array_pointer = read_u32(data, collection_offset)
        pointer_count = struct.unpack_from("<H", data, collection_offset + 4)[0]
        print(f"Model pointer array: 0x{array_pointer:08X}")
        print(f"Model pointer count: {pointer_count}")

        if array_pointer and pointer_count:
            array_offset = cpu_offset(array_pointer)
            end = array_offset + pointer_count * 4
            if end > len(data):
                raise ValueError("model pointer array points outside the resource")
            for index in range(pointer_count):
                pointer = read_u32(data, array_offset + index * 4)
                print(f"  Model {index}: pointer=0x{pointer:08X}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())