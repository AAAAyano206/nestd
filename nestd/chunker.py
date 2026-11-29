"""内容定义分块：用滚动哈希找边界，插入/删除不会让后面所有块都变。"""

from __future__ import annotations

from typing import IO, Iterator, List, Optional

WINDOW = 48
MIN_SIZE = 16 * 1024
MAX_SIZE = 256 * 1024
BITS = 16  # 平均块大小 = 2^BITS = 64 KB

_MASK = (1 << 64) - 1
_TABLE: List[int] = []


def _table() -> List[int]:
    global _TABLE
    if not _TABLE:
        seed = 0x9E3779B97F4A7C15
        values = []
        for index in range(256):
            seed = (seed * 6364136223846793005 + 1442695040888963407) & _MASK
            values.append(seed ^ (index * 0x1000193))
        _TABLE = values
    return _TABLE


class RollingHash:
    """buzhash：窗口内每个字节只做一次异或 + 旋转。"""

    def __init__(self) -> None:
        self._table = _table()
        self._window: List[int] = []
        self.hash = 0

    def push(self, byte: int) -> int:
        table = self._table
        if len(self._window) >= WINDOW:
            old = self._window.pop(0)
            self.hash ^= _rotl(table[old], len(self._window) % 64)
        self._window.append(byte)
        self.hash = _rotl(self.hash, 1) ^ table[byte]
        self.hash &= _MASK
        return self.hash

    def reset(self) -> None:
        self._window = []
        self.hash = 0


def _rotl(value: int, shift: int) -> int:
    shift %= 64
    return ((value << shift) | (value >> (64 - shift))) & _MASK if shift else value


def chunk_bytes(
    data: bytes,
    min_size: int = MIN_SIZE,
    max_size: int = MAX_SIZE,
    bits: int = BITS,
) -> Iterator[bytes]:
    """把 bytes 切成内容定义的块。同样的内容永远切出同样的块。"""
    mask = (1 << bits) - 1
    rolling = RollingHash()
    start = 0
    for index, byte in enumerate(data):
        rolling.push(byte)
        size = index + 1 - start
        if size < min_size:
            continue
        if size >= max_size or (rolling.hash & mask) == 0:
            yield data[start : index + 1]
            start = index + 1
            rolling.reset()
    if start < len(data):
        yield data[start:]


def chunk_stream(
    reader: IO[bytes],
    block_size: int = 1 << 20,
    min_size: int = MIN_SIZE,
    max_size: int = MAX_SIZE,
    bits: int = BITS,
) -> Iterator[bytes]:
    """流式版本：边读边切，内存里最多留一个块多一点。"""
    mask = (1 << bits) - 1
    rolling = RollingHash()
    buffer = bytearray()
    start = 0
    while True:
        block = reader.read(block_size)
        if not block:
            break
        buffer.extend(block)
        index = start
        while index < len(buffer):
            rolling.push(buffer[index])
            index += 1
            size = index - start
            if size < min_size:
                continue
            if size >= max_size or (rolling.hash & mask) == 0:
                yield bytes(buffer[start:index])
                del buffer[:index]
                start = 0
                index = 0
                rolling.reset()
    if start < len(buffer):
        yield bytes(buffer[start:])


def chunk_file(path: str, **kwargs) -> Iterator[bytes]:
    with open(path, "rb") as handle:
        for chunk in chunk_stream(handle, **kwargs):
            yield chunk
