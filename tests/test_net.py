import pytest

from nestd import manifest, net, snapshot
from nestd.store import Store


def make_store(tmp_path, name="repo"):
    store = Store(str(tmp_path / name))
    store.init()
    return store


def test_push_and_pull_over_tls(source_tree, tmp_path):
    server_store = make_store(tmp_path, "server")
    client_store = make_store(tmp_path, "client")
    third_store = make_store(tmp_path, "third")
    payload, _ = snapshot.build(client_store, str(source_tree))

    httpd, thread, port = net.serve_in_thread(server_store, token="s3cret")
    try:
        client = net.Client("127.0.0.1", port, "s3cret", timeout=10)
        assert client.ping()["name"]
        stats = net.push(client_store, client, payload)
        assert stats["uploaded"] > 0

        pulled, down = net.pull(third_store, client, payload["id"])
        assert down["downloaded"] > 0
        target = tmp_path / "pulled"
        snapshot.restore(third_store, pulled, str(target))
        assert (target / "big.bin").read_bytes() == (source_tree / "big.bin").read_bytes()
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_wrong_token_rejected(source_tree, tmp_path):
    server_store = make_store(tmp_path, "server")
    httpd, thread, port = net.serve_in_thread(server_store, token="right")
    try:
        client = net.Client("127.0.0.1", port, "wrong", timeout=10)
        with pytest.raises(net.NetError):
            client.ping()
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_has_object(tmp_path):
    server_store = make_store(tmp_path, "server")
    httpd, thread, port = net.serve_in_thread(server_store, token="t")
    try:
        client = net.Client("127.0.0.1", port, "t", timeout=10)
        sha = server_store.put(b"abc")
        assert client.has_object(sha)
        assert not client.has_object("0" * 64)
        assert client.get_object(sha) == b"abc"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
