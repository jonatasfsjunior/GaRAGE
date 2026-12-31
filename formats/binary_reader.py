"""Safe helpers for reading binary game resources."""

from __future__ import annotations

import struct
from dataclasses import dataclass


class BinaryReadError(ValueError):
    """Raised when a binary read would exceed the available data."""


@dataclass
class BinaryReader:
    """A bounded little-endian reader over an immutable byte buffer."""

    data: bytes
    offset: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.data, bytes):
            raise TypeError("data must be bytes")
        if self.offset < 0 or self.offset > len(self.data):
            raise BinaryReadError("initial offset is outside the buffer")

    @property
    def size(self) -> int:
        return len(self.data)

    @property
    def remaining(self) -> int:
        return self.size - self.offset

    def seek(self, offset: int) -> None:
        if offset < 0 or offset > self.size:
            raise BinaryReadError(f"offset {offset} is outside a {self.size}-byte buffer")
        self.offset = offset

    def read(self, size: int) -> bytes:
        if size < 0:
            raise BinaryReadError("read size cannot be negative")
        end = self.offset + size
        if end > self.size:
            raise BinaryReadError(
                f"need {size} bytes at offset {self.offset}, only {self.remaining} remain"
            )
        result = self.data[self.offset:end]
        self.offset = end
        return result

    def _unpack(self, fmt: str, size: int) -> int | float:
        return struct.unpack(fmt, self.read(size))[0]

    def u8(self) -> int:
        return int(self._unpack("<B", 1))

    def u16(self) -> int:
        return int(self._unpack("<H", 2))

    def u32(self) -> int:
        return int(self._unpack("<I", 4))

    def f32(self) -> float:
        return float(self._unpack("<f", 4))
