import os

import pytest

from nestd import conflict, manifest, snapshot
from nestd.store import Store


def make_store(tmp_path):
    store = Store(str(tmp_path / "repo"))
    store.init()
    return store


def test_roundtrip(source_tree, tmp_path):
    store = make_store(tmp_path)
    payload, stats = snapshot.build(store, str(source_tree))
    assert stats["files"] == 4
    assert stats["new_chunks"] > 0
    target = tmp_path / "restored"
    result = snapshot.restore(store, payload, str(target))
    assert result["written"] == 4
    assert (target / "docs" / "a.md").read_text() == "hello nestd\n"
    assert (target / "big.bin").read_bytes() == (source_tree / "big.bin").read_bytes()
    assert os.readlink(target / "link.md") == "docs/a.md"


def test_second_snapshot_reuses_chunks(source_tree, tmp_path):
    store = make_store(tmp_path)
    snapshot.build(store, str(source_tree))
    (source_tree / "docs" / "a.md").write_text("hello again\n", encoding="utf-8")
    payload, stats = snapshot.build(store, str(source_tree))
    assert stats["reused_chunks"] > 0
    assert payload["id"]


def test_restore_backs_up_changed_file(source_tree, tmp_path):
    store = make_store(tmp_path)
    payload, _ = snapshot.build(store, str(source_tree))
    target = tmp_path / "restored"
    snapshot.restore(store, payload, str(target))
    (target / "docs" / "a.md").write_text("local edit\n", encoding="utf-8")
    result = snapshot.restore(store, payload, str(target))
    assert result["conflicts"] == 1
    assert (target / "docs" / "a.md").read_text() == "hello nestd\n"
    names = [n for n in os.listdir(str(target / "docs")) if ".conflict-" in n]
    assert names


def test_dry_run_writes_nothing(source_tree, tmp_path):
    store = make_store(tmp_path)
    payload, _ = snapshot.build(store, str(source_tree))
    target = tmp_path / "dry"
    result = snapshot.restore(store, payload, str(target), dry_run=True)
    assert result["written"] == 4
    assert not target.exists()


def test_verify_reports_missing_chunk(source_tree, tmp_path):
    store = make_store(tmp_path)
    payload, _ = snapshot.build(store, str(source_tree))
    assert snapshot.verify(store, payload) == []
    sha = manifest.chunks_of(payload)[0]
    os.unlink(store.object_path(sha))
    assert snapshot.verify(store, payload) == [sha]


def test_restore_only_prefix(source_tree, tmp_path):
    store = make_store(tmp_path)
    payload, _ = snapshot.build(store, str(source_tree))
    target = tmp_path / "partial"
    snapshot.restore(store, payload, str(target), only="docs/")
    assert (target / "docs" / "a.md").exists()
    assert not (target / "big.bin").exists()


def test_conflict_name_shape():
    name = conflict.conflict_name("docs/a.md", "laptop")
    assert name.startswith("docs/a.conflict-laptop-")
    assert name.endswith(".md")
