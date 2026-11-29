import os
import random
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture()
def source_tree(tmp_path):
    root = tmp_path / "src"
    (root / "docs").mkdir(parents=True)
    random.seed(7)
    (root / "big.bin").write_bytes(random.randbytes(900_000))
    (root / "docs" / "a.md").write_text("hello nestd\n", encoding="utf-8")
    (root / "docs" / "b.md").write_text("第二份文档\n", encoding="utf-8")
    os.symlink("docs/a.md", root / "link.md")
    return root
