import os

from nestd.store import Store, hash_bytes


def test_put_dedupes(tmp_path):
    store = Store(str(tmp_path / "repo"))
    store.init()
    sha = store.put(b"hello world")
    assert sha == hash_bytes(b"hello world")
    assert store.put(b"hello world") == sha
    assert store.get(sha) == b"hello world"
    assert store.stats()["objects"] == 1
    assert store.size(sha) == 11


def test_gc_removes_unreferenced(tmp_path):
    store = Store(str(tmp_path / "repo"))
    store.init()
    keep = store.put(b"keep me")
    store.put(b"drop me")
    result = store.gc({keep})
    assert result["removed"] == 1
    assert store.has(keep)
    assert store.stats()["objects"] == 1


def test_gc_dry_run(tmp_path):
    store = Store(str(tmp_path / "repo"))
    store.init()
    store.put(b"x")
    result = store.gc(set(), dry_run=True)
    assert result["removed"] == 1
    assert store.stats()["objects"] == 1


def test_missing_object(tmp_path):
    store = Store(str(tmp_path / "repo"))
    store.init()
    try:
        store.get("0" * 64)
    except Exception as exc:
        assert "块" in str(exc) or "object" in str(exc).lower()
    else:
        raise AssertionError("expected error")
