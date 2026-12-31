"""Inspect WDR model and geometry records without decoding vertex data."""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from formats.rsc import decompress_rsc


def u16(data: bytes, offset: int) -> int:
    return struct.unpack_from("<H", data, offset)[0]


def u32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def cpu_offset(pointer: int) -> int:
    if pointer == 0 or pointer >> 28 != 0x5:
        raise ValueError(f"Expected a non-null CPU pointer, got 0x{pointer:08X}")
    return pointer & 0x0FFFFFFF


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wdr", type=Path)
    args = parser.parse_args()

    data, _ = decompress_rsc(args.wdr.read_bytes())

    model_collection = cpu_offset(u32(data, 0x40))
    model_array = cpu_offset(u32(data, model_collection))
    model_count = u16(data, model_collection + 4)

    print(f"Models: {model_count}")

    for model_index in range(model_count):
        model_pointer = u32(data, model_array + model_index * 4)
        model_offset = cpu_offset(model_pointer)

        geometry_array = cpu_offset(u32(data, model_offset + 0x04))
        geometry_count = u16(data, model_offset + 0x08)

        print(f"\nModel {model_index}: offset=0x{model_offset:X}")
        print(f"  Geometries: {geometry_count}")

        for geometry_index in range(geometry_count):
            geometry_pointer = u32(data, geometry_array + geometry_index * 4)
            geometry_offset = cpu_offset(geometry_pointer)

            index_count = u32(data, geometry_offset + 0x2C)
            face_count = u32(data, geometry_offset + 0x30)
            vertex_count = u16(data, geometry_offset + 0x34)
            primitive_type = u16(data, geometry_offset + 0x36)
            vertex_stride = u16(data, geometry_offset + 0x3C)

            print(f"  Geometry {geometry_index}: offset=0x{geometry_offset:X}")
            print(f"    Vertex buffer pointer: 0x{u32(data, geometry_offset + 0x0C):08X}")
            print(f"    Index buffer pointer:  0x{u32(data, geometry_offset + 0x1C):08X}")
            print(f"    Vertices: {vertex_count}")
            print(f"    Indices: {index_count}")
            print(f"    Faces: {face_count}")
            print(f"    Primitive type: {primitive_type}")
            print(f"    Vertex stride: {vertex_stride}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())