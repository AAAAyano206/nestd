"""快照清单：一份 JSON，记录目录里每个文件的块列表。"""

from __future__ import annotations

import json
import os
import time
from typing import Dict, List, Optional

from .store import Store, hash_bytes

VERSION = 1


def canonical(payload: Dict[str, object]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def manifest_id(payload: Dict[str, object]) -> str:
    body = dict(payload)
    body.pop("id", None)
    return hash_bytes(canonical(body))


def new(store: Store, root: str, host: str, files: List[Dict[str, object]], tag: str = "") -> Dict[str, object]:
    payload: Dict[str, object] = {
        "version": VERSION,
        "root": os.path.abspath(root),
        "host": host,
        "tag": tag,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "files": files,
    }
    payload["id"] = manifest_id(payload)
    return payload


def save(store: Store, payload: Dict[str, object]) -> str:
    store.init()
    mid = str(payload.get("id") or manifest_id(payload))
    payload["id"] = mid
    target = os.path.join(store.manifests_dir, mid + ".json")
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, sort_keys=True, indent=1)
    os.replace(tmp, target)
    return mid


def load(store: Store, mid: str) -> Dict[str, object]:
    path = os.path.join(store.manifests_dir, mid + ".json")
    if not os.path.exists(path):
        matches = [
            name[:-5]
            for name in sorted(os.listdir(store.manifests_dir)) if name.endswith(".json")
        ] if os.path.isdir(store.manifests_dir) else []
        matches = [name for name in matches if name.startswith(mid)]
        if len(matches) == 1:
            mid = matches[0]
            path = os.path.join(store.manifests_dir, mid + ".json")
        elif len(matches) > 1:
            raise ValueError("快照 id 前缀太短，能匹配 %d 份" % len(matches))
        else:
            raise FileNotFoundError("没有这个快照：%s" % mid)
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if payload.get("version") != VERSION:
        raise ValueError("快照版本不支持：%r" % payload.get("version"))
    return payload


def list_all(store: Store) -> List[Dict[str, object]]:
    if not os.path.isdir(store.manifests_dir):
        return []
    result = []
    for name in sorted(os.listdir(store.manifests_dir)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(store.manifests_dir, name), "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except Exception:
            continue
        payload["id"] = payload.get("id") or name[:-5]
        result.append(payload)
    result.sort(key=lambda item: str(item.get("created_at") or ""))
    return result


def chunks_of(payload: Dict[str, object]) -> List[str]:
    shas: List[str] = []
    for entry in payload.get("files", []):
        if entry.get("type") != "file":
            continue
        for sha in entry.get("chunks", []):
            shas.append(str(sha))
    return shas


def total_bytes(payload: Dict[str, object]) -> int:
    return sum(int(entry.get("size") or 0) for entry in payload.get("files", []))
