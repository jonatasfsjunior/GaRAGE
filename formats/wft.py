"""Read-only first-pass inspector for GTA IV PC WFT resources.

This is an independent implementation based on public reverse-engineering
references and observed GTA IV PC samples. It supports the observed RSC
version word 0x70, CPU pointers tagged 0x5, graphics pointers tagged 0x6,
triangle-list geometry, and Float3 vertex positions.

It does not modify input files, create Blender data, decode all vertex
attributes, or apply skeleton transforms.

Reference layouts consulted:
- GTA4Unity/RageLib FragTypeModel.cs (GPL-3.0; layout reference only)
- GTA4Unity/RageLib DrawableModel.cs
- GTA4Unity/RageLib Geometry.cs
- GTA4Unity/RageLib VertexBuffer.cs and IndexBuffer.cs
- GTA4Unity/RageLib ResourceUtil.cs
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path


RSC5_MAGIC = 0x05435352
WFT_MAGIC = 0x00695238
SUPPORTED_RSC_VERSION = 0x70

MAX_INFLATED_BYTES = 512 * 1024 * 1024
MAX_COLLECTION_ITEMS = 4096
MAX_BUFFER_ELEMENTS = 2_000_000

# These are observed/derived WFT offsets for the supported PC variant.
ROOT_MAIN_DRAWABLE = 0xB4
ROOT_CHILD_ARRAY = 0xD4
ROOT_CHILD_COUNT = 0x1F3

CHILD_RECORD_SIZE = 0xC0
CHILD_FLAGS = 0x0C
CHILD_BONE_INDEX = 0x0E
CHILD_DRAWABLE = 0x90


class WFTError(Exception):
    """Raised when a resource is malformed or outside this inspector's scope."""


@dataclass
class MeshData:
    name: str
    lod_index: int
    vertex_stride: int
    declaration_usage: int
    declaration_types: int
    positions: list[tuple[float, float, float]]
    indices: tuple[int, ...]
    matrix_palette: tuple[int, ...]
    bounds: tuple[
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
    ]
    child_index: int | None = None
    attachment_bone_index: int | None = None

@dataclass(frozen=True)
class WFTBone:
    """One named bone and its verified bind-pose transforms."""

    index: int
    tag_id: int
    name: str
    parent_index: int
    local_position: tuple[float, float, float]
    local_rotation: tuple[float, float, float, float]
    global_position: tuple[float, float, float]

@dataclass
class WFTData:
    resource_version: int
    cpu_size: int
    graphics_size: int
    skeleton_offset: int | None
    child_count: int
    meshes: list[MeshData]
    bones: tuple[WFTBone, ...] = ()


def checked_span(data: bytes, offset: int, size: int, label: str) -> bytes:
    if offset < 0 or size < 0 or offset > len(data) or size > len(data) - offset:
        raise WFTError(
            f"{label}: span {offset:#x}+{size:#x} exceeds block size {len(data):#x}"
        )
    return data[offset : offset + size]


def read_u8(data: bytes, offset: int, label: str) -> int:
    return struct.unpack("<B", checked_span(data, offset, 1, label))[0]


def read_u16(data: bytes, offset: int, label: str) -> int:
    return struct.unpack("<H", checked_span(data, offset, 2, label))[0]


def read_i16(data: bytes, offset: int, label: str) -> int:
    return struct.unpack("<h", checked_span(data, offset, 2, label))[0]


def read_u32(data: bytes, offset: int, label: str) -> int:
    return struct.unpack("<I", checked_span(data, offset, 4, label))[0]


def read_u64(data: bytes, offset: int, label: str) -> int:
    return struct.unpack("<Q", checked_span(data, offset, 8, label))[0]


def resolve_pointer_value(
    value: int,
    expected_tag: int,
    target_block: bytes,
    label: str,
    *,
    nullable: bool = True,
) -> int | None:
    if value == 0:
        if nullable:
            return None
        raise WFTError(f"{label}: null pointer is not allowed")

    tag = value >> 28
    if tag != expected_tag:
        raise WFTError(
            f"{label}: pointer tag {tag:#x}, expected {expected_tag:#x}"
        )

    offset = value & 0x0FFFFFFF
    if offset >= len(target_block):
        raise WFTError(
            f"{label}: pointer offset {offset:#x} is outside "
            f"block size {len(target_block):#x}"
        )
    return offset


def read_pointer(
    source_block: bytes,
    field_offset: int,
    expected_tag: int,
    target_block: bytes,
    label: str,
    *,
    nullable: bool = True,
) -> int | None:
    value = read_u32(source_block, field_offset, label)
    return resolve_pointer_value(
        value,
        expected_tag,
        target_block,
        label,
        nullable=nullable,
    )


def read_collection(
    cpu: bytes,
    descriptor_offset: int,
    label: str,
) -> list[int]:
    """Read a pointer collection: pointer-to-list, uint16 count, uint16 size."""
    checked_span(cpu, descriptor_offset, 8, f"{label} descriptor")

    list_offset = read_pointer(
        cpu,
        descriptor_offset,
        5,
        cpu,
        f"{label} list pointer",
    )
    count = read_u16(cpu, descriptor_offset + 4, f"{label} count")
    _entry_size = read_u16(cpu, descriptor_offset + 6, f"{label} entry size")

    if count > MAX_COLLECTION_ITEMS:
        raise WFTError(f"{label}: unreasonable item count {count}")

    if count == 0:
        return []
    if list_offset is None:
        raise WFTError(f"{label}: nonzero count with null list pointer")

    checked_span(cpu, list_offset, count * 4, f"{label} pointer list")
    return [
        read_pointer(cpu, list_offset + i * 4, 5, cpu, f"{label}[{i}]",
                     nullable=False)
        for i in range(count)
    ]

BONE_RECORD_SIZE = 0xE0


def parse_skeleton_bones(
    cpu: bytes,
    skeleton_offset: int,
) -> tuple[WFTBone, ...]:
    """Decode the named bone records referenced by a WFT skeleton."""
    checked_span(cpu, skeleton_offset, 0x24, "skeleton header")

    bone_count = read_u16(cpu, skeleton_offset + 0x14, "skeleton bone count")
    if bone_count == 0 or bone_count > MAX_COLLECTION_ITEMS:
        raise WFTError(f"Invalid skeleton bone count: {bone_count}")

    records_offset = read_pointer(
        cpu,
        skeleton_offset,
        5,
        cpu,
        "skeleton bone records",
        nullable=False,
    )
    parent_table_offset = read_pointer(
        cpu,
        skeleton_offset + 0x04,
        5,
        cpu,
        "skeleton parent table",
        nullable=False,
    )
    tag_table_offset = read_pointer(
        cpu,
        skeleton_offset + 0x20,
        5,
        cpu,
        "skeleton tag table",
        nullable=False,
    )

    checked_span(
        cpu,
        records_offset,
        bone_count * BONE_RECORD_SIZE,
        "skeleton bone records",
    )
    checked_span(
        cpu,
        parent_table_offset,
        bone_count * 4,
        "skeleton parent table",
    )
    checked_span(
        cpu,
        tag_table_offset,
        bone_count * 4,
        "skeleton tag table",
    )

    parents = tuple(
        read_u32(cpu, parent_table_offset + index * 4, "bone parent index")
        for index in range(bone_count)
    )
    if any(parent >= bone_count for parent in parents):
        raise WFTError("Skeleton parent table contains an invalid bone index")

    tags_by_index: list[int | None] = [None] * bone_count
    for entry in range(bone_count):
        tag_id = read_u16(cpu, tag_table_offset + entry * 4, "bone tag")
        bone_index = read_u16(
            cpu, tag_table_offset + entry * 4 + 2, "bone tag index"
        )
        if bone_index >= bone_count or tags_by_index[bone_index] is not None:
            raise WFTError("Skeleton tag table is not a unique bone-index map")
        tags_by_index[bone_index] = tag_id

    if any(tag is None for tag in tags_by_index):
        raise WFTError("Skeleton tag table does not cover every bone")

    bones: list[WFTBone] = []
    for index in range(bone_count):
        record_offset = records_offset + index * BONE_RECORD_SIZE

        name_offset = read_pointer(
            cpu,
            record_offset,
            5,
            cpu,
            f"bone {index} name",
            nullable=False,
        )
        name_end = cpu.find(b"\0", name_offset)
        if name_end < 0:
            raise WFTError(f"Bone {index} name is not null-terminated")
        try:
            name = cpu[name_offset:name_end].decode("ascii")
        except UnicodeDecodeError as exc:
            raise WFTError(f"Bone {index} name is not ASCII") from exc

        packed_index_tag = read_u32(
            cpu, record_offset + 0x14, f"bone {index} index/tag"
        )
        record_index = packed_index_tag & 0xFFFF
        tag_id = packed_index_tag >> 16
        if record_index != index:
            raise WFTError(
                f"Bone record {index} stores index {record_index}"
            )
        if tag_id != tags_by_index[index]:
            raise WFTError(
                f"Bone {index} tag disagrees with the skeleton tag table"
            )

        parent_record = read_pointer(
            cpu,
            record_offset + 0x10,
            5,
            cpu,
            f"bone {index} parent record",
            nullable=(index == 0),
        )

        if index == 0:
            if parents[index] != 0:
                raise WFTError("Skeleton root must be bone 0")
            if parent_record is not None:
                raise WFTError("Root bone parent pointer must be null")
        else:
            expected_parent_record = (
                records_offset + parents[index] * BONE_RECORD_SIZE
            )
            if parent_record != expected_parent_record:
                raise WFTError(
                    f"Bone {index} parent pointer disagrees with "
                    "the parent table"
                )

        local_position = struct.unpack_from(
            "<3f", checked_span(cpu, record_offset + 0x20, 12, "local position")
        )
        local_rotation = struct.unpack_from(
            "<4f", checked_span(cpu, record_offset + 0x40, 16, "local rotation")
        )
        global_position = struct.unpack_from(
            "<3f", checked_span(cpu, record_offset + 0x60, 12, "global position")
        )

        values = (*local_position, *local_rotation, *global_position)
        if not all(math.isfinite(value) for value in values):
            raise WFTError(f"Bone {index} has a non-finite transform")

        quaternion_length = math.sqrt(
            sum(component * component for component in local_rotation)
        )
        if abs(quaternion_length - 1.0) > 1e-3:
            raise WFTError(
                f"Bone {index} local quaternion is not normalized"
            )

        bones.append(
            WFTBone(
                index=index,
                tag_id=tag_id,
                name=name,
                parent_index=parents[index],
                local_position=local_position,
                local_rotation=local_rotation,
                global_position=global_position,
            )
        )

    return tuple(bones)

def decompress_rsc5(file_bytes: bytes) -> tuple[int, bytes, bytes]:
    checked_span(file_bytes, 0, 12, "RSC5 header")
    magic, version, flags = struct.unpack_from("<III", file_bytes, 0)

    if magic != RSC5_MAGIC:
        raise WFTError(f"Not an RSC5 resource: magic is {magic:#010x}")
    if version != SUPPORTED_RSC_VERSION:
        raise WFTError(
            f"Unsupported RSC version word {version:#x}; "
            f"this inspector currently supports {SUPPORTED_RSC_VERSION:#x}"
        )

    cpu_size = (flags & 0x7FF) << (((flags >> 11) & 0xF) + 8)
    graphics_size = ((flags >> 15) & 0x7FF) << (((flags >> 26) & 0xF) + 8)
    expected_size = cpu_size + graphics_size

    if expected_size <= 0 or expected_size > MAX_INFLATED_BYTES:
        raise WFTError(f"Declared inflated size is outside limit: {expected_size}")

    inflater = zlib.decompressobj()
    inflated = inflater.decompress(file_bytes[12:], expected_size + 1)

    if len(inflated) > expected_size or inflater.unconsumed_tail:
        raise WFTError("Compressed payload expands beyond its declared size")

    inflated += inflater.flush()

    if not inflater.eof:
        raise WFTError("Compressed payload is incomplete")
    if inflater.unused_data:
        raise WFTError("Unexpected bytes follow the compressed payload")
    if len(inflated) != expected_size:
        raise WFTError(
            f"Inflated size {len(inflated)} does not match declared "
            f"size {expected_size}"
        )

    return version, inflated[:cpu_size], inflated[cpu_size:]


def parse_vertex_positions(
    graphics: bytes,
    data_offset: int,
    vertex_count: int,
    stride: int,
) -> tuple[
    list[tuple[float, float, float]],
    tuple[
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
    ],
]:
    if vertex_count > MAX_BUFFER_ELEMENTS:
        raise WFTError(f"Unreasonable vertex count {vertex_count}")
    if stride < 12:
        raise WFTError(f"Vertex stride {stride} is too small for Float3 position")

    vertex_bytes = checked_span(
        graphics, data_offset, vertex_count * stride, "vertex buffer"
    )

    positions: list[tuple[float, float, float]] = []
    for index in range(vertex_count):
        position = struct.unpack_from("<3f", vertex_bytes, index * stride)
        if not all(math.isfinite(component) for component in position):
            raise WFTError(f"Vertex {index} contains a non-finite position")
        positions.append(position)

    if not positions:
        bounds = ((0.0, 0.0), (0.0, 0.0), (0.0, 0.0))
    else:
        bounds = tuple(
            (
                min(position[axis] for position in positions),
                max(position[axis] for position in positions),
            )
            for axis in range(3)
        )

    return positions, bounds


def parse_geometry(
    cpu: bytes,
    graphics: bytes,
    geometry_offset: int,
    name: str,
    lod_index: int,
    child_index: int | None = None,
    attachment_bone_index: int | None = None,
) -> MeshData:
    checked_span(cpu, geometry_offset, 0x48, f"{name} geometry record")

    vertex_buffer = read_pointer(
        cpu, geometry_offset + 0x0C, 5, cpu, f"{name} vertex-buffer object",
        nullable=False,
    )
    index_buffer = read_pointer(
        cpu, geometry_offset + 0x1C, 5, cpu, f"{name} index-buffer object",
        nullable=False,
    )

    index_count = read_u32(cpu, geometry_offset + 0x2C, f"{name} index count")
    face_count = read_u32(cpu, geometry_offset + 0x30, f"{name} face count")
    geometry_vertex_count = read_u16(cpu, geometry_offset + 0x34, f"{name} vertex count")
    primitive_type = read_u16(cpu, geometry_offset + 0x36, f"{name} primitive type")
    palette_value = read_u32(cpu, geometry_offset + 0x38, f"{name} matrix palette")
    matrix_count = read_u16(cpu, geometry_offset + 0x3E, f"{name} matrix count")

    if primitive_type != 3:
        raise WFTError(
            f"{name}: primitive type {primitive_type} is unsupported "
            "(this pass handles triangle lists)"
        )
    if index_count > MAX_BUFFER_ELEMENTS:
        raise WFTError(f"{name}: unreasonable index count {index_count}")
    if index_count % 3 != 0 or face_count * 3 != index_count:
        raise WFTError(f"{name}: triangle and index counts disagree")

    checked_span(cpu, vertex_buffer, 0x20, f"{name} vertex-buffer descriptor")
    checked_span(cpu, index_buffer, 0x0C, f"{name} index-buffer descriptor")

    vertex_count = read_u16(cpu, vertex_buffer + 4, f"{name} VB vertex count")
    vertex_data_offset = read_pointer(
        cpu,
        vertex_buffer + 8,
        6,
        graphics,
        f"{name} vertex-data pointer",
        nullable=False,
    )
    vertex_stride = read_u32(cpu, vertex_buffer + 0x0C, f"{name} VB stride")
    declaration_offset = read_pointer(
        cpu,
        vertex_buffer + 0x10,
        5,
        cpu,
        f"{name} vertex-declaration pointer",
        nullable=False,
    )

    if vertex_count != geometry_vertex_count:
        raise WFTError(f"{name}: geometry and vertex-buffer counts disagree")

    declaration_usage = read_u32(cpu, declaration_offset, f"{name} declaration usage")
    declaration_stride = read_u16(cpu, declaration_offset + 4, f"{name} declaration stride")
    declaration_types = read_u64(cpu, declaration_offset + 8, f"{name} declaration types")
    position_type = declaration_types & 0xF

    # The observed GTA IV declaration uses usage bit 0 for positions and
    # type code 6 for Float3. Other position encodings need a separate decoder.
    if not (declaration_usage & 1) or position_type != 6:
        raise WFTError(
            f"{name}: unsupported position declaration "
            f"(usage={declaration_usage:#x}, type={position_type})"
        )
    if declaration_stride != vertex_stride:
        raise WFTError(
            f"{name}: declaration stride {declaration_stride} differs from "
            f"buffer stride {vertex_stride}"
        )

    positions, bounds = parse_vertex_positions(
        graphics, vertex_data_offset, vertex_count, vertex_stride
    )

    index_buffer_count = read_u32(cpu, index_buffer + 4, f"{name} IB index count")
    index_data_offset = read_pointer(
        cpu,
        index_buffer + 8,
        6,
        graphics,
        f"{name} index-data pointer",
        nullable=False,
    )
    if index_buffer_count != index_count:
        raise WFTError(f"{name}: geometry and index-buffer counts disagree")

    index_bytes = checked_span(
        graphics, index_data_offset, index_count * 2, f"{name} index buffer"
    )
    indices = tuple(
        value[0] for value in struct.iter_unpack("<H", index_bytes)
    )
    if indices and max(indices) >= vertex_count:
        raise WFTError(f"{name}: an index exceeds the vertex count")

    palette: tuple[int, ...] = ()
    if matrix_count:
        if matrix_count > MAX_COLLECTION_ITEMS:
            raise WFTError(f"{name}: unreasonable matrix-palette count")
        palette_offset = resolve_pointer_value(
            palette_value, 5, cpu, f"{name} matrix-palette pointer",
            nullable=False,
        )
        palette_bytes = checked_span(
            cpu, palette_offset, matrix_count * 2, f"{name} matrix palette"
        )
        palette = tuple(
            value[0] for value in struct.iter_unpack("<H", palette_bytes)
        )

    return MeshData(
        name=name,
        lod_index=lod_index,
        vertex_stride=vertex_stride,
        declaration_usage=declaration_usage,
        declaration_types=declaration_types,
        positions=positions,
        indices=indices,
        matrix_palette=palette,
        bounds=bounds,
        child_index=child_index,
        attachment_bone_index=attachment_bone_index,
    )


def parse_drawable(
    cpu: bytes,
    graphics: bytes,
    drawable_offset: int,
    name: str,
    child_index: int | None,
    bone_index: int | None,
) -> list[MeshData]:
    checked_span(cpu, drawable_offset, 0x50, f"{name} drawable header")

    # Shader and skeleton references are CPU pointers. This first pass records
    # the skeleton reference but does not decode the skeleton or material data.
    _shader_group = read_pointer(
        cpu, drawable_offset + 8, 5, cpu, f"{name} shader-group pointer"
    )
    _skeleton = read_pointer(
        cpu, drawable_offset + 0x0C, 5, cpu, f"{name} skeleton pointer"
    )

    meshes: list[MeshData] = []
    for lod_index in range(4):
        lod_collection = read_pointer(
            cpu,
            drawable_offset + 0x40 + lod_index * 4,
            5,
            cpu,
            f"{name} LOD{lod_index} collection pointer",
        )
        if lod_collection is None:
            continue

        models = read_collection(cpu, lod_collection, f"{name} LOD{lod_index} models")
        for model_index, model_offset in enumerate(models):
            geometry_collection = read_collection(
                cpu, model_offset + 4, f"{name} LOD{lod_index} model{model_index} geoms"
            )
            for geometry_index, geometry_offset in enumerate(geometry_collection):
                mesh_name = (
                    f"{name}.model{model_index}.geom{geometry_index}"
                )
                meshes.append(
                    parse_geometry(
                        cpu,
                        graphics,
                        geometry_offset,
                        mesh_name,
                        lod_index,
                        child_index=child_index,
                        attachment_bone_index=bone_index,
                    )
                )

    return meshes


def parse_wft(path: Path) -> WFTData:
    file_bytes = path.read_bytes()
    version, cpu, graphics = decompress_rsc5(file_bytes)

    if read_u32(cpu, 0, "WFT magic") != WFT_MAGIC:
        raise WFTError("Decompressed CPU segment does not begin with WFT magic")

    main_drawable = read_pointer(
        cpu, ROOT_MAIN_DRAWABLE, 5, cpu, "root main drawable", nullable=False
    )
    skeleton_offset = read_pointer(
        cpu,
        main_drawable + 0x0C,
        5,
        cpu,
        "main drawable skeleton pointer",
    )
    bones = (
        parse_skeleton_bones(cpu, skeleton_offset)
        if skeleton_offset is not None
        else ()
    )
    child_array = read_pointer(
        cpu, ROOT_CHILD_ARRAY, 5, cpu, "root child array"
    )
    child_count = read_u8(cpu, ROOT_CHILD_COUNT, "root child count")

    if child_count > MAX_COLLECTION_ITEMS:
        raise WFTError(f"Unreasonable child count {child_count}")
    if child_count and child_array is None:
        raise WFTError("Nonzero child count with null child-array pointer")

    meshes = parse_drawable(cpu, graphics, main_drawable, "main", None, None)

    if child_count:
        checked_span(cpu, child_array, child_count * 4, "root child pointer array")

    for child_index in range(child_count):
        child_offset = read_pointer(
            cpu,
            child_array + child_index * 4,
            5,
            cpu,
            f"child[{child_index}] pointer",
            nullable=False,
        )
        checked_span(cpu, child_offset, CHILD_RECORD_SIZE, f"child[{child_index}] record")

        bone_index = read_i16(
            cpu, child_offset + CHILD_BONE_INDEX, f"child[{child_index}] bone index"
        )
        drawable_offset = read_pointer(
            cpu,
            child_offset + CHILD_DRAWABLE,
            5,
            cpu,
            f"child[{child_index}] drawable pointer",
        )
        if drawable_offset is None:
            continue

        meshes.extend(
            parse_drawable(
                cpu,
                graphics,
                drawable_offset,
                f"child{child_index}.bone{bone_index}",
                child_index,
                bone_index,
            )
        )

    return WFTData(
        resource_version=version,
        cpu_size=len(cpu),
        graphics_size=len(graphics),
        skeleton_offset=skeleton_offset,
        child_count=child_count,
        meshes=meshes,
        bones=bones,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect GTA IV PC WFT geometry")
    parser.add_argument("wft", type=Path, help="Path to a .wft file")
    args = parser.parse_args()

    result = parse_wft(args.wft)
    summary = {
        "file": str(args.wft),
        "resource_version": f"0x{result.resource_version:08X}",
        "cpu_size": result.cpu_size,
        "graphics_size": result.graphics_size,
        "child_count": result.child_count,
        "mesh_count": len(result.meshes),
        "meshes": [
            {
                "name": mesh.name,
                "lod": mesh.lod_index,
                "vertices": len(mesh.positions),
                "triangles": len(mesh.indices) // 3,
                "stride": mesh.vertex_stride,
                "bounds": mesh.bounds,
                "matrix_palette_entries": len(mesh.matrix_palette),
            }
            for mesh in result.meshes
        ],
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
