"""局域网同步：HTTPS + token，可选 mDNS 广播。"""

from __future__ import annotations

import http.client
import json
import os
import socket
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, List, Optional, Tuple

from . import manifest as manifest_mod
from .store import Store

TOKEN_HEADER = "X-Nestd-Token"
SERVICE_TYPE = "_nestd._tcp.local."


class NetError(RuntimeError):
    pass


def ensure_cert(cert_dir: str, common_name: str = "nestd.local") -> Tuple[str, str]:
    os.makedirs(cert_dir, exist_ok=True)
    key = os.path.join(cert_dir, "server.key")
    cert = os.path.join(cert_dir, "server.pem")
    if os.path.exists(key) and os.path.exists(cert):
        return key, cert
    try:
        subprocess.run(
            [
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", key, "-out", cert, "-days", "3650",
                "-subj", "/CN=%s" % common_name,
            ],
            check=True, capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise NetError("生成自签名证书失败（需要 openssl）：%s" % exc)
    return key, cert


def make_handler(store: Store, token: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "nestd"

        def log_message(self, fmt, *args):  # 安静一点
            pass

        def _authorized(self) -> bool:
            return self.headers.get(TOKEN_HEADER) == token

        def _send(self, status: int, body: bytes = b"", ctype: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _json(self, status: int, payload) -> None:
            self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"))

        def do_GET(self) -> None:  # noqa: N802
            if not self._authorized():
                self._send(401)
                return
            path = self.path.split("?")[0]
            if path == "/v1/ping":
                self._json(200, {"name": socket.gethostname(), "version": 1})
            elif path == "/v1/manifests":
                self._json(200, [item.get("id") for item in manifest_mod.list_all(store)])
            elif path.startswith("/v1/manifest/"):
                mid = path.rsplit("/", 1)[-1]
                try:
                    payload = manifest_mod.load(store, mid)
                except FileNotFoundError:
                    self._send(404)
                    return
                self._json(200, payload)
            elif path.startswith("/v1/objects/"):
                sha = path.rsplit("/", 1)[-1]
                if not store.has(sha):
                    self._send(404)
                    return
                self._send(200, store.get(sha), "application/octet-stream")
            else:
                self._send(404)

        def do_HEAD(self) -> None:  # noqa: N802
            if not self._authorized():
                self._send(401)
                return
            path = self.path.split("?")[0]
            if path.startswith("/v1/objects/"):
                sha = path.rsplit("/", 1)[-1]
                self._send(200 if store.has(sha) else 404)
            else:
                self._send(404)

        def do_PUT(self) -> None:  # noqa: N802
            if not self._authorized():
                self._send(401)
                return
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            path = self.path.split("?")[0]
            if path.startswith("/v1/objects/"):
                sha = path.rsplit("/", 1)[-1]
                if store.hash_chunk(body) != sha:
                    self._json(400, {"error": "块哈希不匹配"})
                    return
                store.put(body)
                self._send(201)
            elif path.startswith("/v1/manifest/"):
                mid = path.rsplit("/", 1)[-1]
                try:
                    payload = json.loads(body.decode("utf-8"))
                except Exception:
                    self._json(400, {"error": "清单不是合法 JSON"})
                    return
                if payload.get("id") and payload["id"] != mid:
                    self._json(400, {"error": "清单 id 不匹配"})
                    return
                payload["id"] = mid
                manifest_mod.save(store, payload)
                self._send(201)
            else:
                self._send(404)

    return Handler


def serve(
    store: Store,
    host: str = "0.0.0.0",
    port: int = 8760,
    token: str = "",
    cert_dir: Optional[str] = None,
    mdns: bool = False,
) -> int:
    store.init()
    cert_dir = cert_dir or os.path.join(store.root, "certs")
    key, cert = ensure_cert(cert_dir)
    httpd = ThreadingHTTPServer((host, port), make_handler(store, token))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    zeroconf = None
    if mdns:
        zeroconf = _advertise(port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        if zeroconf is not None:
            try:
                zeroconf.close()
            except Exception:
                pass
    return 0


def _advertise(port: int):
    try:
        from zeroconf import ServiceInfo, Zeroconf
    except Exception:
        print("没装 zeroconf，跳过 mDNS 广播：pip install 'nestd[mdns]'")
        return None
    name = socket.gethostname()
    info = ServiceInfo(
        SERVICE_TYPE,
        "%s.%s" % (name, SERVICE_TYPE),
        addresses=[socket.inet_aton(_local_ip())],
        port=port,
        properties={"version": "1"},
    )
    zc = Zeroconf()
    zc.register_service(info)
    print("mDNS 已广播：%s" % name)
    return zc


def _local_ip() -> str:
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


class Client:
    def __init__(self, host: str, port: int = 8760, token: str = "", timeout: float = 30.0) -> None:
        self.host = host
        self.port = port
        self.token = token
        self.timeout = timeout

    def _request(self, method: str, path: str, body: Optional[bytes] = None) -> Tuple[int, bytes]:
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE  # 自签名证书 + token 鉴权
        conn = http.client.HTTPSConnection(self.host, self.port, context=context, timeout=self.timeout)
        headers = {TOKEN_HEADER: self.token}
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def ping(self) -> Dict[str, object]:
        status, body = self._request("GET", "/v1/ping")
        if status != 200:
            raise NetError("对方没回应（HTTP %d）" % status)
        return json.loads(body.decode("utf-8"))

    def has_object(self, sha: str) -> bool:
        status, _ = self._request("HEAD", "/v1/objects/" + sha)
        return status == 200

    def get_object(self, sha: str) -> bytes:
        status, body = self._request("GET", "/v1/objects/" + sha)
        if status != 200:
            raise NetError("拿不到块 %s（HTTP %d）" % (sha[:8], status))
        return body

    def put_object(self, sha: str, data: bytes) -> None:
        status, _ = self._request("PUT", "/v1/objects/" + sha, data)
        if status not in (200, 201):
            raise NetError("上传块 %s 失败（HTTP %d）" % (sha[:8], status))

    def put_manifest(self, payload: Dict[str, object]) -> None:
        mid = str(payload["id"])
        status, _ = self._request(
            "PUT", "/v1/manifest/" + mid,
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        )
        if status not in (200, 201):
            raise NetError("上传清单失败（HTTP %d）" % status)

    def get_manifest(self, mid: str) -> Dict[str, object]:
        status, body = self._request("GET", "/v1/manifest/" + mid)
        if status != 200:
            raise NetError("拿不到清单 %s（HTTP %d）" % (mid[:8], status))
        return json.loads(body.decode("utf-8"))

    def manifests(self) -> List[str]:
        status, body = self._request("GET", "/v1/manifests")
        if status != 200:
            raise NetError("拿不到清单列表（HTTP %d）" % status)
        return json.loads(body.decode("utf-8"))


def push(store: Store, client: Client, payload: Dict[str, object]) -> Dict[str, int]:
    stats = {"uploaded": 0, "skipped": 0}
    seen = set()
    for sha in manifest_mod.chunks_of(payload):
        if sha in seen:
            continue
        seen.add(sha)
        if client.has_object(sha):
            stats["skipped"] += 1
            continue
        client.put_object(sha, store.get(sha))
        stats["uploaded"] += 1
    client.put_manifest(payload)
    return stats


def pull(store: Store, client: Client, mid: str) -> Tuple[Dict[str, object], Dict[str, int]]:
    payload = client.get_manifest(mid)
    store.init()
    stats = {"downloaded": 0, "skipped": 0}
    seen = set()
    for sha in manifest_mod.chunks_of(payload):
        if sha in seen:
            continue
        seen.add(sha)
        if store.has(sha):
            stats["skipped"] += 1
            continue
        store.put(client.get_object(sha))
        stats["downloaded"] += 1
    manifest_mod.save(store, payload)
    return payload, stats


def serve_in_thread(store: Store, port: int = 0, token: str = "", host: str = "127.0.0.1"):
    """给测试用：起在后台线程，返回 (thread, port)。"""
    key, cert = ensure_cert(os.path.join(store.root, "certs"))
    httpd = ThreadingHTTPServer((host, port), make_handler(store, token))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    actual_port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, thread, actual_port
