"""内容寻址存储：每个块按 sha256 存一次，天然去重。"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from typing import Dict, Iterator, List, Optional, Set


class StoreError(RuntimeError):
    pass


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_file(path: str, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


class Store:
    def __init__(self, root: str) -> None:
        self.root = os.path.abspath(os.path.expanduser(root))
        self.objects_dir = os.path.join(self.root, "objects")
        self.manifests_dir = os.path.join(self.root, "manifests")
        self.tmp_dir = os.path.join(self.root, "tmp")

    def init(self) -> None:
        for path in (self.objects_dir, self.manifests_dir, self.tmp_dir):
            os.makedirs(path, exist_ok=True)

    def object_path(self, sha: str) -> str:
        if len(sha) < 4:
            raise StoreError("不是合法的块哈希：%r" % sha)
        return os.path.join(self.objects_dir, sha[:2], sha[2:])

    def hash_chunk(self, data: bytes) -> str:
        return hash_bytes(data)

    def has(self, sha: str) -> bool:
        return os.path.exists(self.object_path(sha))

    def put(self, data: bytes) -> str:
        sha = hash_bytes(data)
        target = self.object_path(sha)
        if os.path.exists(target):
            return sha
        os.makedirs(os.path.dirname(target), exist_ok=True)
        handle, tmp = tempfile.mkstemp(dir=self.tmp_dir)
        try:
            with os.fdopen(handle, "wb") as out:
                out.write(data)
            os.replace(tmp, target)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return sha

    def get(self, sha: str) -> bytes:
        path = self.object_path(sha)
        with open(path, "rb") as handle:
            data = handle.read()
        if hash_bytes(data) != sha:
            raise StoreError("块校验失败：%s" % sha)
        return data

    def size(self, sha: str) -> int:
        return os.path.getsize(self.object_path(sha))

    def all_objects(self) -> Iterator[str]:
        for bucket in sorted(os.listdir(self.objects_dir)) if os.path.isdir(self.objects_dir) else []:
            bucket_dir = os.path.join(self.objects_dir, bucket)
            if not os.path.isdir(bucket_dir):
                continue
            for name in sorted(os.listdir(bucket_dir)):
                yield bucket + name

    def stats(self) -> Dict[str, int]:
        count = total = 0
        for sha in self.all_objects():
            count += 1
            total += self.size(sha)
        return {"objects": count, "bytes": total}

    def gc(self, keep: Set[str], dry_run: bool = False) -> Dict[str, int]:
        removed = freed = 0
        for sha in list(self.all_objects()):
            if sha in keep:
                continue
            path = self.object_path(sha)
            freed += os.path.getsize(path)
            removed += 1
            if not dry_run:
                os.unlink(path)
        return {"removed": removed, "bytes": freed}
