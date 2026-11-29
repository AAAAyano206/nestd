import os

import pytest

from nestd import cli


def run(capsys, *argv):
    code = cli.main(list(argv))
    out = capsys.readouterr().out
    return code, out


def test_init_creates_repo_and_token(tmp_path, capsys):
    root = str(tmp_path / "repo")
    code, out = run(capsys, "init", "--root", root)
    assert code == 0
    assert "仓库就绪" in out
    assert os.path.exists(os.path.join(root, "token"))
    assert oct(os.stat(os.path.join(root, "token")).st_mode & 0o777) == "0o600"


def test_snapshot_list_show_restore(tmp_path, capsys):
    root = str(tmp_path / "repo")
    run(capsys, "init", "--root", root)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_text("nestd", encoding="utf-8")
    code, out = run(capsys, "snapshot", "--root", root, str(src))
    assert code == 0 and "快照" in out
    code, out = run(capsys, "list", "--root", root)
    assert code == 0 and "a.txt" not in out
    snapshot_id = out.split()[0]
    code, out = run(capsys, "show", "--root", root, snapshot_id)
    assert "a.txt" in out
    target = tmp_path / "out"
    code, out = run(capsys, "restore", "--root", root, snapshot_id, str(target), "--dry-run")
    assert "预演" in out and not target.exists()
    code, out = run(capsys, "restore", "--root", root, snapshot_id, str(target))
    assert (target / "a.txt").read_text() == "nestd"


def test_verify_status_gc(tmp_path, capsys):
    root = str(tmp_path / "repo")
    run(capsys, "init", "--root", root)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_text("x" * 5000, encoding="utf-8")
    run(capsys, "snapshot", "--root", root, str(src))
    code, out = run(capsys, "verify", "--root", root)
    assert code == 0 and "缺块 0" in out
    code, out = run(capsys, "status", "--root", root)
    assert "快照 1 份" in out
    code, out = run(capsys, "gc", "--root", root, "--dry-run")
    assert code == 0 and "清掉" in out


def test_restore_unknown_snapshot(tmp_path, capsys):
    root = str(tmp_path / "repo")
    run(capsys, "init", "--root", root)
    code, out = run(capsys, "restore", "--root", root, "deadbeef", str(tmp_path / "x"))
    assert code == 2


def test_version():
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
