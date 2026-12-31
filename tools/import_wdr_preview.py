"""Import a verified GTA IV WDR sample into Blender as preview meshes."""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

import bpy

_SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from formats.rsc import decompress_rsc


def u16(data: bytes, offset: int) -> int:
    return struct.unpack_from("<H", data, offset)[0]


def u32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def f32(data: bytes, offset: int) -> float:
    return struct.unpack_from("<f", data, offset)[0]


def cpu_offset(pointer: int, data_size: int) -> int:
    if pointer == 0 or pointer >> 28 != 0x5:
        raise ValueError(f"Expected CPU pointer, got 0x{pointer:08X}")
    offset = pointer & 0x0FFFFFFF
    if offset + 4 > data_size:
        raise ValueError(f"CPU pointer 0x{pointer:08X} is outside the resource")
    return offset


def gpu_offset(pointer: int, cpu_size: int, data_size: int, size: int) -> int:
    if pointer == 0 or pointer >> 28 != 0x6:
        raise ValueError(f"Expected graphics pointer, got 0x{pointer:08X}")
    offset = cpu_size + (pointer & 0x0FFFFFFF)
    if offset < 0 or offset + size > data_size:
        raise ValueError(
            f"Graphics pointer 0x{pointer:08X} with size {size} "
            "is outside the resource"
        )
    return offset


def read_geometry(data: bytes, geometry_offset: int, cpu_size: int):
    vertex_buffer_offset = cpu_offset(u32(data, geometry_offset + 0x0C), len(data))
    index_buffer_offset = cpu_offset(u32(data, geometry_offset + 0x1C), len(data))

    vertex_count = u16(data, geometry_offset + 0x34)
    index_count = u32(data, geometry_offset + 0x2C)
    face_count = u32(data, geometry_offset + 0x30)
    geometry_stride = u16(data, geometry_offset + 0x3C)

    buffer_vertex_count = u16(data, vertex_buffer_offset + 0x04)
    vertex_data_pointer = u32(data, vertex_buffer_offset + 0x08)
    buffer_stride = u32(data, vertex_buffer_offset + 0x0C)

    buffer_index_count = u32(data, index_buffer_offset + 0x04)
    index_data_pointer = u32(data, index_buffer_offset + 0x08)

    if vertex_count != buffer_vertex_count:
        raise ValueError("Geometry and vertex buffer vertex counts differ")
    if index_count != buffer_index_count:
        raise ValueError("Geometry and index buffer index counts differ")
    if geometry_stride != buffer_stride:
        raise ValueError("Geometry and vertex buffer strides differ")
    if geometry_stride < 36:
        raise ValueError(f"Unsupported vertex stride: {geometry_stride}")
    if index_count % 3:
        raise ValueError(f"Index count {index_count} is not divisible by 3")
    if face_count != index_count // 3:
        raise ValueError("Geometry face count does not match its index count")

    vertex_data_offset = gpu_offset(
        vertex_data_pointer, cpu_size, len(data), vertex_count * geometry_stride
    )
    index_data_offset = gpu_offset(
        index_data_pointer, cpu_size, len(data), index_count * 2
    )

    vertices = []
    uvs = []
    for index in range(vertex_count):
        offset = vertex_data_offset + index * geometry_stride
        vertices.append((
            f32(data, offset),
            f32(data, offset + 4),
            f32(data, offset + 8),
        ))
        # This preview preserves the game's stored UV values without flipping V.
        uvs.append((
            f32(data, offset + 0x1C),
            f32(data, offset + 0x20),
        ))

    indices = [
        u16(data, index_data_offset + index * 2)
        for index in range(index_count)
    ]
    if any(index >= vertex_count for index in indices):
        raise ValueError("Index buffer refers to a missing vertex")

    faces = [
        tuple(indices[index:index + 3])
        for index in range(0, index_count, 3)
    ]
    return vertices, uvs, faces


def make_mesh_object(collection, name, vertices, uvs, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()

    uv_layer = mesh.uv_layers.new(name="UVMap")
    for polygon in mesh.polygons:
        for loop_index in polygon.loop_indices:
            vertex_index = mesh.loops[loop_index].vertex_index
            uv_layer.data[loop_index].uv = uvs[vertex_index]

    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def import_wdr(path: Path, cpu_size: int):
    data, _ = decompress_rsc(path.read_bytes())
    if len(data) < 0x90:
        raise ValueError("Resource is too small for a WDR header")

    collection_pointer = u32(data, 0x40)
    collection_offset = cpu_offset(collection_pointer, len(data))
    model_array_pointer = u32(data, collection_offset)
    model_count = u16(data, collection_offset + 4)
    model_array_offset = cpu_offset(model_array_pointer, len(data))

    import_collection = bpy.data.collections.new(f"{path.stem}")
    bpy.context.scene.collection.children.link(import_collection)

    imported = 0
    for model_index in range(model_count):
        model_pointer = u32(data, model_array_offset + model_index * 4)
        model_offset = cpu_offset(model_pointer, len(data))

        geometry_array_pointer = u32(data, model_offset + 0x04)
        geometry_count = u16(data, model_offset + 0x08)
        geometry_array_offset = cpu_offset(geometry_array_pointer, len(data))

        for geometry_index in range(geometry_count):
            geometry_pointer = u32(
                data, geometry_array_offset + geometry_index * 4
            )
            geometry_offset = cpu_offset(geometry_pointer, len(data))
            vertices, uvs, faces = read_geometry(data, geometry_offset, cpu_size)

            name = f"{path.stem}_model{model_index}_geometry{geometry_index}"
            make_mesh_object(import_collection, name, vertices, uvs, faces)
            imported += 1

    return imported


def main() -> int:
    blender_args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wdr", type=Path)
    parser.add_argument(
        "--cpu-size",
        type=lambda value: int(value, 0),
        required=True,
        help="CPU segment size in bytes; use 0x1000 for the verified w_bat sample",
    )
    parser.add_argument("--save-blend", type=Path)
    args = parser.parse_args(blender_args)

    count = import_wdr(args.wdr, args.cpu_size)
    print(f"Imported {count} mesh objects from {args.wdr}")

    if args.save_blend:
        args.save_blend.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(args.save_blend.resolve()))
        print(f"Saved Blender file: {args.save_blend}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())