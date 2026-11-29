import io
import os
import random

from nestd import chunker


def test_chunks_cover_everything():
    data = random.Random(1).randbytes(500_000)
    chunks = list(chunker.chunk_bytes(data))
    assert b"".join(chunks) == data
    assert all(chunker.MIN_SIZE <= len(c) <= chunker.MAX_SIZE for c in chunks[:-1])


def test_small_input_is_one_chunk():
    assert list(chunker.chunk_bytes(b"tiny")) == [b"tiny"]
    assert list(chunker.chunk_bytes(b"")) == []


def test_deterministic():
    data = random.Random(2).randbytes(300_000)
    assert list(chunker.chunk_bytes(data)) == list(chunker.chunk_bytes(data))


def test_stream_matches_in_memory():
    data = random.Random(3).randbytes(400_000)
    streamed = list(chunker.chunk_stream(io.BytesIO(data)))
    assert streamed == list(chunker.chunk_bytes(data))


def test_shift_only_disturbs_nearby_chunks():
    data = random.Random(4).randbytes(600_000)
    before = list(chunker.chunk_bytes(data))
    shifted = list(chunker.chunk_bytes(data[:250_000] + b"insert" + data[250_000:]))
    pool = set(shifted)
    reused = sum(1 for chunk in before if chunk in pool)
    assert reused >= len(before) * 0.6


def test_chunk_file(tmp_path):
    path = tmp_path / "f.bin"
    data = random.Random(5).randbytes(200_000)
    path.write_bytes(data)
    assert b"".join(chunker.chunk_file(str(path))) == data
