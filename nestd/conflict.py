"""冲突处理：恢复时不覆盖用户改过的文件，而是留一份冲突副本。"""

from __future__ import annotations

import os
import time


def stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def conflict_name(relative: str, host: str) -> str:
    base, ext = os.path.splitext(relative)
    return "%s.conflict-%s-%s%s" % (base, host or "remote", stamp(), ext)


def unique_path(path: str) -> str:
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    index = 1
    while True:
        candidate = "%s-%d%s" % (base, index, ext)
        if not os.path.exists(candidate):
            return candidate
        index += 1
