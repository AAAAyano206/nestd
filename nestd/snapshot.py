"""快照与恢复：把目录切块进内容寻址存储，或者从清单还原。"""

from __future__ import annotations

import os
import shutil
import stat
from typing import Dict, List, Optional, Set, Tuple

from . import chunker, conflict, manifest
from .store import Store, StoreError, hash_bytes, hash_file

SKIP_DIRS = {".git", ".nestd", "node_modules", "__pycache__", ".venv", ".pytest_cache"}


def _walk(root: str, store: Store):
    store_root = os.path.abspath(store.root)
    for directory, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in SKIP_DIRS
            and os.path.abspath(os.path.join(directory, name)) != store_root
        )
        for name in sorted(filenames):
            yield os.path.join(directory, name)


def build(store: Store, source: str, host: str = "", tag: str = "") -> Tuple[Dict[str, object], Dict[str, int]]:
    """给目录做一份快照，返回 (清单, 统计)。"""
    source = os.path.abspath(source)
    if not os.path.isdir(source):
        raise StoreError("不是目录：%s" % source)
    store.init()
    files: List[Dict[str, object]] = []
    stats = {"files": 0, "bytes": 0, "new_chunks": 0, "reused_chunks": 0}
    for path in _walk(source, store):
        relative = os.path.relpath(path, source)
        try:
            info = os.lstat(path)
        except OSError:
            continue
        if stat.S_ISLNK(info.st_mode):
            files.append(
                {
                    "path": relative,
                    "type": "symlink",
                    "size": 0,
                    "mode": stat.S_IMODE(info.st_mode),
                    "target": os.readlink(path),
                }
            )
            stats["files"] += 1
            continue
        if not stat.S_ISREG(info.st_mode):
            continue
        shas: List[str] = []
        with open(path, "rb") as handle:
            for chunk in chunker.chunk_stream(handle):
                sha = store.hash_chunk(chunk)
                existed = store.has(sha)
                if not existed:
                    store.put(chunk)
                stats["reused_chunks" if existed else "new_chunks"] += 1
                shas.append(sha)
        files.append(
            {
                "path": relative,
                "type": "file",
                "size": int(info.st_size),
                "mode": stat.S_IMODE(info.st_mode),
                "mtime": int(info.st_mtime),
                "sha256": hash_file(path),
                "chunks": shas,
            }
        )
        stats["files"] += 1
        stats["bytes"] += int(info.st_size)
    payload = manifest.new(store, source, host or _hostname(), files, tag)
    manifest.save(store, payload)
    return payload, stats


def _hostname() -> str:
    import socket

    return socket.gethostname().split(".")[0]


def verify(store: Store, payload: Dict[str, object]) -> List[str]:
    missing = []
    for entry in payload.get("files", []):
        if entry.get("type") != "file":
            continue
        for sha in entry.get("chunks", []):
            if not store.has(str(sha)):
                missing.append(str(sha))
    return missing


def restore(
    store: Store,
    payload: Dict[str, object],
    target: str,
    only: Optional[str] = None,
    dry_run: bool = False,
    keep_conflicts: bool = True,
) -> Dict[str, int]:
    """把快照还原到目录；目标里被改过的文件会被另存为冲突副本。"""
    target = os.path.abspath(target)
    stats = {"written": 0, "skipped": 0, "conflicts": 0, "bytes": 0}
    entries = [entry for entry in payload.get("files", []) if _matches(entry, only)]
    for entry in entries:
        relative = str(entry.get("path"))
        destination = os.path.join(target, relative)
        if entry.get("type") == "symlink":
            target_value = str(entry.get("target"))
            if os.path.islink(destination) and os.readlink(destination) == target_value:
                stats["skipped"] += 1
                continue
            if dry_run:
                stats["written"] += 1
                continue
            os.makedirs(os.path.dirname(destination) or target, exist_ok=True)
            if os.path.islink(destination) or os.path.exists(destination):
                if keep_conflicts:
                    _backup(destination, relative, payload, stats)
            if os.path.lexists(destination):
                os.unlink(destination)
            os.symlink(target_value, destination)
            stats["written"] += 1
            continue
        data: Optional[bytes] = None
        if os.path.exists(destination) and not os.path.islink(destination):
            try:
                if hash_file(destination) == entry.get("sha256"):
                    stats["skipped"] += 1
                    continue
            except OSError:
                pass
            if keep_conflicts:
                _backup(destination, relative, payload, stats)
        if dry_run:
            stats["written"] += 1
            stats["bytes"] += int(entry.get("size") or 0)
            continue
        os.makedirs(os.path.dirname(destination) or target, exist_ok=True)
        handle = open(destination, "wb")
        try:
            for sha in entry.get("chunks", []):
                handle.write(store.get(str(sha)))
        finally:
            handle.close()
        try:
            mode = int(entry.get("mode") or 0o644)
            os.chmod(destination, mode & 0o777)
        except OSError:
            pass
        stats["written"] += 1
        stats["bytes"] += int(entry.get("size") or 0)
    return stats


def _matches(entry: Dict[str, object], only: Optional[str]) -> bool:
    if not only:
        return True
    path = str(entry.get("path") or "")
    return path == only or path.startswith(only.rstrip("/") + "/")


def _backup(destination: str, relative: str, payload: Dict[str, object], stats: Dict[str, int]) -> None:
    name = conflict.conflict_name(os.path.basename(relative), str(payload.get("host") or "remote"))
    backup = conflict.unique_path(os.path.join(os.path.dirname(destination), name))
    if os.path.isdir(destination):
        shutil.copytree(destination, backup)
    else:
        shutil.move(destination, backup)
    stats["conflicts"] += 1


def used_chunks(payloads: List[Dict[str, object]]) -> Set[str]:
    used: Set[str] = set()
    for payload in payloads:
        for sha in manifest.chunks_of(payload):
            used.add(sha)
    return used
