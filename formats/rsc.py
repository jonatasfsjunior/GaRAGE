"""Reader for the outer GTA IV RSC5 resource container."""

from __future__ import annotations

import struct
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path

from .binary_reader import BinaryReadError


RSC_HEADER_SIZE = 12
RSC_MAGIC = b"RSC"
RSC_CONTAINER_VERSION = 5
DEFAULT_MAX_DECOMPRESSED_SIZE = 512 * 1024 * 1024


def page_size_from_flags(flags: int) -> int:
    """Decode a 15-bit GTA IV segment page descriptor."""
    if not 0 <= flags <= 0x7FFF:
        raise BinaryReadError(f"RSC page flags out of range: 0x{flags:X}")

    base_page_size = 1 << ((flags >> 11) + 8)
    large_page_count = (flags >> 4) & 0x7F
    small_page_units = sum(
        1 << bit for bit in range(4) if flags & (1 << bit)
    )
    page_units = large_page_count * 16 + small_page_units

    return base_page_size * page_units


@dataclass(frozen=True)
class RSCHeader:
    """Decoded fields from the GTA IV RSC5 header."""

    magic: str
    version: int
    resource_version: int
    packed_segment_flags: int
    system_flags: int
    graphics_flags: int
    cpu_size: int
    gpu_size: int
    header_size: int = RSC_HEADER_SIZE
    compression_offset: int = RSC_HEADER_SIZE

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class RSCResource:
    """Summary of an RSC resource read from disk."""

    path: str
    file_size: int
    header: RSCHeader
    decompressed_size: int
    trailing_compressed_bytes: int

    def to_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "file_size": self.file_size,
            "header": self.header.to_dict(),
            "decompressed_size": self.decompressed_size,
            "trailing_compressed_bytes": self.trailing_compressed_bytes,
        }


def parse_rsc_header(data: bytes) -> RSCHeader:
    """Parse the RSC5 header and decode its CPU and graphics segment sizes."""
    if len(data) < RSC_HEADER_SIZE:
        raise BinaryReadError(
            f"RSC resource is shorter than {RSC_HEADER_SIZE} bytes"
        )
    if data[:3] != RSC_MAGIC:
        raise BinaryReadError(f"Invalid RSC signature: {data[:4].hex(' ')}")
    if data[3] != RSC_CONTAINER_VERSION:
        raise BinaryReadError(
            f"Unsupported RSC container version {data[3]}; "
            f"expected {RSC_CONTAINER_VERSION}"
        )

    resource_version = struct.unpack_from("<I", data, 4)[0]
    packed_flags = struct.unpack_from("<I", data, 8)[0]

    # The low 15 bits describe the CPU segment. The next 15 describe graphics.
    system_flags = packed_flags & 0x7FFF
    graphics_flags = (packed_flags >> 15) & 0x7FFF

    return RSCHeader(
        magic="RSC",
        version=data[3],
        resource_version=resource_version,
        packed_segment_flags=packed_flags,
        system_flags=system_flags,
        graphics_flags=graphics_flags,
        cpu_size=page_size_from_flags(system_flags),
        gpu_size=page_size_from_flags(graphics_flags),
    )


def decompress_rsc(
    data: bytes,
    max_output_size: int = DEFAULT_MAX_DECOMPRESSED_SIZE,
) -> tuple[bytes, int]:
    """Inflate the zlib stream after the RSC5 header with an output-size cap."""
    parse_rsc_header(data)
    if max_output_size <= 0:
        raise ValueError("max_output_size must be positive")

    inflater = zlib.decompressobj()
    try:
        output = inflater.decompress(
            data[RSC_HEADER_SIZE:],
            max_output_size + 1,
        )
    except zlib.error as exc:
        raise BinaryReadError(f"Invalid RSC zlib stream: {exc}") from exc

    if len(output) > max_output_size or inflater.unconsumed_tail:
        raise BinaryReadError(
            f"Decompressed resource exceeds {max_output_size} bytes"
        )
    if not inflater.eof:
        raise BinaryReadError("Truncated RSC zlib stream")

    return output, len(inflater.unused_data)


def inspect_rsc_file(
    path: str | Path,
    max_output_size: int = DEFAULT_MAX_DECOMPRESSED_SIZE,
) -> RSCResource:
    """Validate and summarize one RSC resource without modifying it."""
    source = Path(path)
    try:
        raw = source.read_bytes()
    except OSError as exc:
        raise BinaryReadError(f"Cannot read {source}: {exc}") from exc

    header = parse_rsc_header(raw)
    decoded, trailing = decompress_rsc(raw, max_output_size=max_output_size)

    return RSCResource(
        path=str(source),
        file_size=len(raw),
        header=header,
        decompressed_size=len(decoded),
        trailing_compressed_bytes=trailing,
    )