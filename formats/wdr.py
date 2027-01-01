"""Parser for the verified subset of GTA IV WDR drawable resources."""

from __future__ import annotations

import struct
import math
from dataclasses import dataclass
from pathlib import Path

from .binary_reader import BinaryReadError
from .rsc import decompress_rsc, parse_rsc_header


WDR_VTABLE = bytes.fromhex("54 52 69 00")
MODEL_VTABLE = bytes.fromhex("34 02 6B 00")
GEOMETRY_VTABLE = bytes.fromhex("F4 48 6B 00")

SUPPORTED_VERTEX_STRIDES = {36, 52, 60}
MAX_COLLECTION_ITEMS = 65535
WDR_BONE_RECORD_SIZE = 0xE0


class WDRParseError(BinaryReadError):
    """Raised when a WDR resource uses an invalid or unsupported structure."""


@dataclass(frozen=True)
class WDRVertex:
    position: tuple[float, float, float]
    normal: tuple[float, float, float]
    uv: tuple[float, float]
    color: tuple[float, float, float, float]
    tangent: tuple[float, float, float, float] | None
    skin_influences: tuple[tuple[int, float], ...] = ()


@dataclass(frozen=True)
class WDRBone:
    """One named WDR skeleton bone with its bind-pose transforms."""

    index: int
    parent_index: int
    tag_id: int
    name: str
    local_position: tuple[float, float, float]
    local_rotation: tuple[float, float, float, float]
    global_position: tuple[float, float, float]


@dataclass(frozen=True)
class WDRSkeleton:
    """Hierarchy and tag mapping decoded from a WDR skeleton block."""

    bones: tuple[WDRBone, ...]


@dataclass(frozen=True)
class WDRGeometry:
    model_index: int
    geometry_index: int
    vertex_stride: int
    vertices: tuple[WDRVertex, ...]
    triangles: tuple[tuple[int, int, int], ...]
    bone_palette: tuple[int, ...] = ()


@dataclass(frozen=True)
class WDRAsset:
    source_name: str
    decompressed_size: int
    object_count: int
    geometries: tuple[WDRGeometry, ...]
    skeleton: WDRSkeleton | None = None


class WDRParser:
    """Read WDR CPU structures and referenced graphics buffers."""

    def __init__(self, data: bytes, cpu_size: int, source_name: str = "<memory>"):
        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")
        if cpu_size <= 0 or cpu_size > len(data):
            raise WDRParseError("CPU segment size is outside the decompressed resource")
        self.data = data
        self.cpu_size = cpu_size
        self.source_name = source_name

    @classmethod
    def from_file(
        cls,
        path: str | Path,
        cpu_size: int | None = None,
    ) -> "WDRParser":
        source = Path(path)
        try:
            raw = source.read_bytes()
        except OSError as exc:
            raise WDRParseError(f"Cannot read {source}: {exc}") from exc

        try:
            header = parse_rsc_header(raw)
            data, _ = decompress_rsc(raw)
        except BinaryReadError as exc:
            raise WDRParseError(str(exc)) from exc

        expected_size = header.cpu_size + header.gpu_size
        if len(data) != expected_size:
            raise WDRParseError(
                f"RSC segment sizes total 0x{expected_size:X}, "
                f"but decompressed data is 0x{len(data):X} bytes"
            )

        if cpu_size is not None and cpu_size != header.cpu_size:
            raise WDRParseError(
                f"Provided CPU size 0x{cpu_size:X} conflicts with "
                f"RSC header size 0x{header.cpu_size:X}"
            )

        return cls(
            data,
            cpu_size=header.cpu_size,
            source_name=source.name,
        )

    def _require_range(self, offset: int, size: int, label: str) -> None:
        if offset < 0 or size < 0 or offset + size > len(self.data):
            raise WDRParseError(
                f"{label} range 0x{offset:X}..0x{offset + size:X} "
                f"is outside a 0x{len(self.data):X}-byte resource"
            )

    def _u16(self, offset: int) -> int:
        self._require_range(offset, 2, "u16")
        return struct.unpack_from("<H", self.data, offset)[0]

    def _u32(self, offset: int) -> int:
        self._require_range(offset, 4, "u32")
        return struct.unpack_from("<I", self.data, offset)[0]

    def _f32(self, offset: int) -> float:
        self._require_range(offset, 4, "float")
        return struct.unpack_from("<f", self.data, offset)[0]

    def _cpu_offset(self, pointer: int, size: int, label: str) -> int:
        if pointer == 0 or pointer >> 28 != 0x5:
            raise WDRParseError(f"{label} is not a non-null CPU pointer: 0x{pointer:08X}")
        offset = pointer & 0x0FFFFFFF
        self._require_range(offset, size, label)
        return offset

    def _gpu_offset(self, pointer: int, size: int, label: str) -> int:
        if pointer == 0 or pointer >> 28 != 0x6:
            raise WDRParseError(f"{label} is not a non-null graphics pointer: 0x{pointer:08X}")
        offset = self.cpu_size + (pointer & 0x0FFFFFFF)
        self._require_range(offset, size, label)
        return offset

    def _check_vtable(self, offset: int, expected: bytes, label: str) -> None:
        self._require_range(offset, 4, label)
        actual = self.data[offset:offset + 4]
        if actual != expected:
            raise WDRParseError(
                f"Unexpected {label} signature at 0x{offset:X}: "
                f"{actual.hex(' ')}"
            )

    def parse(self) -> WDRAsset:
        self._require_range(0, 0x90, "WDR header")
        self._check_vtable(0, WDR_VTABLE, "WDR")
        object_count = self._u32(0x60)
        skeleton_pointer = self._u32(0x0C)
        skeleton = (
            self._parse_skeleton(skeleton_pointer)
            if skeleton_pointer
            else None
        )

        # The model collection pointer is stored in the drawable header.
        collection_offset = self._cpu_offset(self._u32(0x40), 8, "model collection")
        model_count = self._u16(collection_offset + 4)
        if model_count > MAX_COLLECTION_ITEMS:
            raise WDRParseError(f"Unreasonable model count: {model_count}")

        model_array_offset = self._cpu_offset(
            self._u32(collection_offset), model_count * 4, "model pointer array"
        )

        geometries: list[WDRGeometry] = []
        for model_index in range(model_count):
            model_pointer = self._u32(model_array_offset + model_index * 4)
            model_offset = self._cpu_offset(model_pointer, 0x20, "model")
            self._check_vtable(model_offset, MODEL_VTABLE, "model")

            # The geometry PointerCollection is inline in the model record.
            geometry_count = self._u16(model_offset + 0x08)
            geometry_array_offset = self._cpu_offset(
                self._u32(model_offset + 0x04),
                geometry_count * 4,
                "geometry pointer array",
            )

            for geometry_index in range(geometry_count):
                geometry_pointer = self._u32(
                    geometry_array_offset + geometry_index * 4
                )
                geometry_offset = self._cpu_offset(
                    geometry_pointer, 0x50, "geometry"
                )
                self._check_vtable(geometry_offset, GEOMETRY_VTABLE, "geometry")
                geometries.append(
                    self._parse_geometry(
                        model_index, geometry_index, geometry_offset, skeleton
                    )
                )

        return WDRAsset(
            source_name=self.source_name,
            decompressed_size=len(self.data),
            object_count=object_count,
            geometries=tuple(geometries),
            skeleton=skeleton,
        )

    def _parse_skeleton(self, pointer: int) -> WDRSkeleton:
        """Decode named bones, hierarchy, tags, and bind-pose transforms."""
        skeleton_offset = self._cpu_offset(pointer, 0x38, "skeleton")
        if skeleton_offset + 0x38 > self.cpu_size:
            raise WDRParseError("Skeleton header extends beyond the CPU segment")

        bone_count = self._u16(skeleton_offset + 0x14)
        if bone_count == 0 or bone_count > MAX_COLLECTION_ITEMS:
            raise WDRParseError(f"Invalid skeleton bone count: {bone_count}")

        records_offset = self._cpu_offset(
            self._u32(skeleton_offset),
            bone_count * WDR_BONE_RECORD_SIZE,
            "skeleton bone records",
        )
        parent_offset = self._cpu_offset(
            self._u32(skeleton_offset + 0x04),
            bone_count * 4,
            "skeleton parent table",
        )
        tag_table_offset = self._cpu_offset(
            self._u32(skeleton_offset + 0x20),
            bone_count * 4,
            "skeleton bone tag table",
        )

        if records_offset + bone_count * WDR_BONE_RECORD_SIZE > self.cpu_size:
            raise WDRParseError("Bone records extend beyond the CPU segment")

        parents = tuple(
            self._u32(parent_offset + index * 4)
            for index in range(bone_count)
        )
        if any(parent >= bone_count for parent in parents):
            raise WDRParseError(
                "Skeleton parent table contains an invalid bone index"
            )

        tags_by_index: list[int | None] = [None] * bone_count
        for entry_index in range(bone_count):
            entry_offset = tag_table_offset + entry_index * 4
            tag_id = self._u16(entry_offset)
            bone_index = self._u16(entry_offset + 2)

            if bone_index >= bone_count or tags_by_index[bone_index] is not None:
                raise WDRParseError(
                    "Skeleton bone tag table is not a bone-index map"
                )
            tags_by_index[bone_index] = tag_id

        if any(tag is None for tag in tags_by_index):
            raise WDRParseError(
                "Skeleton bone tag table does not cover every bone"
            )

        bones: list[WDRBone] = []

        for index in range(bone_count):
            record_offset = records_offset + index * WDR_BONE_RECORD_SIZE

            name_offset = self._cpu_offset(
                self._u32(record_offset),
                1,
                f"bone {index} name",
            )
            if name_offset >= self.cpu_size:
                raise WDRParseError(f"Bone {index} name is outside the CPU segment")

            name_end = self.data.find(b"\0", name_offset, self.cpu_size)
            if name_end < 0:
                raise WDRParseError(f"Bone {index} name is not null-terminated")

            try:
                name = self.data[name_offset:name_end].decode("ascii")
            except UnicodeDecodeError as exc:
                raise WDRParseError(f"Bone {index} name is not ASCII") from exc

            packed_index_tag = self._u32(record_offset + 0x14)
            record_index = packed_index_tag & 0xFFFF
            tag_id = packed_index_tag >> 16

            if record_index != index:
                raise WDRParseError(
                    f"Bone record {index} stores index {record_index}"
                )
            if tag_id != tags_by_index[index]:
                raise WDRParseError(
                    f"Bone {index} tag disagrees with the skeleton tag table"
                )

            parent_pointer = self._u32(record_offset + 0x10)
            if index == 0:
                if parents[index] != 0 or parent_pointer != 0:
                    raise WDRParseError(
                        "Skeleton root must have a null parent pointer"
                    )
            else:
                expected_parent_offset = (
                    records_offset + parents[index] * WDR_BONE_RECORD_SIZE
                )
                expected_parent_pointer = 0x50000000 | expected_parent_offset
                if parent_pointer != expected_parent_pointer:
                    raise WDRParseError(
                        f"Bone {index} parent pointer disagrees with "
                        "the parent table"
                    )

            local_position = struct.unpack_from(
                "<3f", self.data, record_offset + 0x20
            )
            local_rotation = struct.unpack_from(
                "<4f", self.data, record_offset + 0x40
            )
            global_position = struct.unpack_from(
                "<3f", self.data, record_offset + 0x60
            )

            values = (*local_position, *local_rotation, *global_position)
            if not all(math.isfinite(value) for value in values):
                raise WDRParseError(
                    f"Bone {index} contains a non-finite transform"
                )

            quaternion_length = math.sqrt(
                sum(value * value for value in local_rotation)
            )
            if abs(quaternion_length - 1.0) > 1e-3:
                raise WDRParseError(
                    f"Bone {index} quaternion is not normalized"
                )

            bones.append(
                WDRBone(
                    index=index,
                    parent_index=parents[index],
                    tag_id=tag_id,
                    name=name,
                    local_position=local_position,
                    local_rotation=local_rotation,
                    global_position=global_position,
                )
            )

        return WDRSkeleton(bones=tuple(bones))

    def _parse_geometry(
        self,
        model_index: int,
        geometry_index: int,
        geometry_offset: int,
        skeleton: WDRSkeleton | None,
    ) -> WDRGeometry:
        vertex_count = self._u16(geometry_offset + 0x34)
        index_count = self._u32(geometry_offset + 0x2C)
        face_count = self._u32(geometry_offset + 0x30)
        geometry_stride = self._u16(geometry_offset + 0x3C)

        if geometry_stride not in SUPPORTED_VERTEX_STRIDES:
            raise WDRParseError(
                f"Unsupported vertex stride {geometry_stride} "
                f"in geometry {geometry_index}"
            )
        if index_count % 3:
            raise WDRParseError(f"Index count {index_count} is not divisible by 3")
        if face_count != index_count // 3:
            raise WDRParseError("Face count does not match the index count")

        vertex_buffer_offset = self._cpu_offset(
            self._u32(geometry_offset + 0x0C), 0x20, "vertex buffer"
        )
        index_buffer_offset = self._cpu_offset(
            self._u32(geometry_offset + 0x1C), 0x0C, "index buffer"
        )

        buffer_vertex_count = self._u16(vertex_buffer_offset + 0x04)
        vertex_data_pointer = self._u32(vertex_buffer_offset + 0x08)

        # GTA IV samples and community notes place stride at different offsets.
        # Select only a field that agrees with the geometry record.
        stride_candidates = (
            self._u32(vertex_buffer_offset + 0x0C),
            self._u32(vertex_buffer_offset + 0x1C),
        )
        if geometry_stride not in stride_candidates:
            raise WDRParseError(
                "Vertex buffer stride does not match the geometry stride"
            )
        if buffer_vertex_count != vertex_count:
            raise WDRParseError("Vertex buffer count does not match geometry count")

        buffer_index_count = self._u32(index_buffer_offset + 0x04)
        index_data_pointer = self._u32(index_buffer_offset + 0x08)
        if buffer_index_count != index_count:
            raise WDRParseError("Index buffer count does not match geometry count")

        vertex_data_offset = self._gpu_offset(
            vertex_data_pointer,
            vertex_count * geometry_stride,
            "vertex data",
        )
        index_data_offset = self._gpu_offset(
            index_data_pointer,
            index_count * 2,
            "index data",
        )

        bone_palette: tuple[int, ...] = ()
        if geometry_stride == 60:
            palette_count = self._u16(geometry_offset + 0x3E)
            palette_pointer = self._u32(geometry_offset + 0x38)
            if palette_count:
                palette_offset = self._cpu_offset(
                    palette_pointer,
                    palette_count * 2,
                    "geometry bone palette",
                )
                bone_palette = tuple(
                    self._u16(palette_offset + index * 2)
                    for index in range(palette_count)
                )
                if skeleton is None:
                    raise WDRParseError(
                        f"Geometry {geometry_index} has a bone palette but no supported skeleton"
                    )
                if any(index >= len(skeleton.bones) for index in bone_palette):
                    raise WDRParseError(
                        f"Geometry {geometry_index} bone palette refers outside the skeleton"
                    )
            elif palette_pointer:
                raise WDRParseError(
                    f"Geometry {geometry_index} has a palette pointer but zero palette entries"
                )

        vertices: list[WDRVertex] = []
        if geometry_stride == 60:
            normal_offset = 0x14
            color_offset = 0x20
            uv_offset = 0x24
            tangent_offset = 0x2C
        elif geometry_stride == 52:
            normal_offset = 0x0C
            color_offset = 0x18
            uv_offset = 0x1C
            tangent_offset = 0x24
        else:
            normal_offset = 0x0C
            color_offset = 0x18
            uv_offset = 0x1C
            tangent_offset = None

        vertices: list[WDRVertex] = []
        for index in range(vertex_count):
            offset = vertex_data_offset + index * geometry_stride

            color = tuple(
                self.data[offset + color_offset + channel] / 255.0
                for channel in range(4)
            )

            tangent = None
            if tangent_offset is not None:
                tangent = tuple(
                    self._f32(offset + tangent_offset + component * 4)
                    for component in range(4)
                )

            skin_influences: tuple[tuple[int, float], ...] = ()
            if geometry_stride == 60:
                weights = self.data[offset + 0x0C:offset + 0x10]
                local_indices = self.data[offset + 0x10:offset + 0x14]
                influences: list[tuple[int, float]] = []
                for weight_byte, local_index in zip(weights, local_indices):
                    if weight_byte == 0:
                        continue
                    if local_index >= len(bone_palette):
                        raise WDRParseError(
                            f"Geometry {geometry_index} vertex {index} uses palette slot "
                            f"{local_index}, but the palette has {len(bone_palette)} entries"
                        )
                    influences.append(
                        (bone_palette[local_index], weight_byte / 255.0)
                    )
                if influences and skeleton is None:
                    raise WDRParseError(
                        f"Geometry {geometry_index} has skin weights but no supported skeleton"
                    )
                skin_influences = tuple(influences)

            vertices.append(
                WDRVertex(
                    position=tuple(
                        self._f32(offset + axis * 4)
                        for axis in range(3)
                    ),
                    normal=tuple(
                        self._f32(offset + normal_offset + axis * 4)
                        for axis in range(3)
                    ),
                    uv=(
                        self._f32(offset + uv_offset),
                        self._f32(offset + uv_offset + 4),
                    ),
                    color=color,
                    tangent=tangent,
                    skin_influences=skin_influences,
                )
            )

        indices = [
            self._u16(index_data_offset + index * 2)
            for index in range(index_count)
        ]
        if any(index >= vertex_count for index in indices):
            raise WDRParseError("Index buffer refers to a vertex outside the geometry")

        triangles = tuple(
            (indices[index], indices[index + 1], indices[index + 2])
            for index in range(0, index_count, 3)
        )
        return WDRGeometry(
            model_index=model_index,
            geometry_index=geometry_index,
            vertex_stride=geometry_stride,
            vertices=tuple(vertices),
            triangles=triangles,
            bone_palette=bone_palette,
        )
