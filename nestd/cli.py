"""命令行入口。"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from typing import List, Optional

from . import __version__, conflict, manifest, net, snapshot
from .store import Store, StoreError

DEFAULT_ROOT = os.environ.get("NESTD_ROOT", os.path.join("~", ".nestd"))


class NestdError(RuntimeError):
    pass


def human(size: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return ("%.1f %s" % (value, unit)) if unit != "B" else ("%d B" % int(value))
        value /= 1024
    return "%.1f TB" % value


def token_path(store: Store) -> str:
    return os.path.join(store.root, "token")


def load_token(store: Store) -> str:
    path = token_path(store)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read().strip()
    return ""


def ensure_token(store: Store) -> str:
    token = load_token(store)
    if token:
        return token
    os.makedirs(store.root, exist_ok=True)
    token = secrets.token_urlsafe(24)
    with open(token_path(store), "w", encoding="utf-8") as handle:
        handle.write(token + "\n")
    try:
        os.chmod(token_path(store), 0o600)
    except OSError:
        pass
    return token


def open_store(args: argparse.Namespace) -> Store:
    store = Store(args.root)
    store.init()
    return store


def cmd_init(args: argparse.Namespace) -> int:
    store = open_store(args)
    token = ensure_token(store)
    print("仓库就绪：%s" % store.root)
    print("同步口令：%s" % token)
    print("下一步：nestd snapshot ~/Documents")
    return 0


def cmd_snapshot(args: argparse.Namespace) -> int:
    store = open_store(args)
    payload, stats = snapshot.build(store, args.source, tag=args.tag)
    print("快照 %s" % payload["id"])
    print(
        "  %d 个文件 / %s · 新块 %d · 复用块 %d"
        % (stats["files"], human(stats["bytes"]), stats["new_chunks"], stats["reused_chunks"])
    )
    payloads = manifest.list_all(store)
    logical = sum(manifest.total_bytes(item) for item in payloads)
    physical = store.stats()["bytes"]
    print(
        "  仓库共 %d 份快照：逻辑 %s / 实际 %s，去重省下 %s"
        % (len(payloads), human(logical), human(physical), human(max(0, logical - physical)))
    )
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    store = open_store(args)
    items = manifest.list_all(store)
    if not items:
        print("还没有快照，先跑 nestd snapshot <目录>")
        return 0
    for item in items:
        print(
            "%s  %s  %4d 个文件  %s  %s"
            % (
                item["id"][:10],
                item.get("created_at", ""),
                len(item.get("files", [])),
                human(manifest.total_bytes(item)),
                ("[%s] " % item.get("tag")) if item.get("tag") else "",
            )
        )
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    store = open_store(args)
    payload = manifest.load(store, args.snapshot)
    print("快照 %s" % payload["id"])
    print("  目录：%s" % payload.get("root"))
    print("  主机：%s" % payload.get("host"))
    print("  创建：%s" % payload.get("created_at"))
    for entry in payload.get("files", [])[: max(0, args.limit)]:
        kind = entry.get("type")
        size = human(entry.get("size") or 0)
        print("  %-6s %10s  %s" % (kind, size, entry.get("path")))
    if len(payload.get("files", [])) > args.limit:
        print("  …… 还有 %d 个" % (len(payload["files"]) - args.limit))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    store = open_store(args)
    payloads = manifest.list_all(store)
    if args.snapshot:
        payloads = [manifest.load(store, args.snapshot)]
    if not payloads:
        print("没有可校验的快照")
        return 0
    bad = 0
    for payload in payloads:
        missing = snapshot.verify(store, payload)
        if missing:
            bad += len(missing)
            print("  %s 缺 %d 个块" % (payload["id"][:10], len(missing)))
    print("校验完成：%d 份快照，缺块 %d" % (len(payloads), bad))
    return 1 if bad else 0


def cmd_restore(args: argparse.Namespace) -> int:
    store = open_store(args)
    payload = manifest.load(store, args.snapshot)
    stats = snapshot.restore(store, payload, args.target, only=args.only, dry_run=args.dry_run)
    prefix = "[预演] " if args.dry_run else ""
    print(
        "%s还原 %d 个文件 / %s（跳过 %d，冲突副本 %d）"
        % (prefix, stats["written"], human(stats["bytes"]), stats["skipped"], stats["conflicts"])
    )
    return 0


def cmd_gc(args: argparse.Namespace) -> int:
    store = open_store(args)
    used = snapshot.used_chunks(manifest.list_all(store))
    result = store.gc(used, dry_run=args.dry_run)
    prefix = "[预演] " if args.dry_run else ""
    print("%s清掉 %d 个块，释放 %s" % (prefix, result["removed"], human(result["bytes"])))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    store = open_store(args)
    stats = store.stats()
    payloads = manifest.list_all(store)
    print("仓库：%s" % store.root)
    print("  块 %d 个 / %s" % (stats["objects"], human(stats["bytes"])))
    print("  快照 %d 份" % len(payloads))
    if payloads:
        latest = payloads[-1]
        print("  最新：%s（%s 个文件）" % (latest["id"][:10], len(latest.get("files", []))))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    store = open_store(args)
    token = args.token or load_token(store)
    if not token:
        raise NestdError("没有同步口令：先 nestd init，或用 --token 指定")
    if args.host == "0.0.0.0":
        print("监听 https://%s:%d（局域网可访问）" % (_local_ip(), args.port))
    else:
        print("监听 https://%s:%d" % (args.host, args.port))
    return net.serve(store, args.host, args.port, token, mdns=args.mdns)


def cmd_push(args: argparse.Namespace) -> int:
    store = open_store(args)
    payload = manifest.load(store, args.snapshot)
    host, port = parse_host(args.target, args.port)
    client = net.Client(host, port, args.token or load_token(store))
    info = client.ping()
    stats = net.push(store, client, payload)
    print(
        "推送 %s 到 %s：上传 %d 个块，对方已有 %d 个"
        % (payload["id"][:10], info.get("name", host), stats["uploaded"], stats["skipped"])
    )
    return 0


def cmd_pull(args: argparse.Namespace) -> int:
    store = open_store(args)
    host, port = parse_host(args.target, args.port)
    client = net.Client(host, port, args.token or load_token(store))
    payload, stats = net.pull(store, client, args.snapshot)
    print(
        "拉取 %s：下载 %d 个块，本地已有 %d 个"
        % (payload["id"][:10], stats["downloaded"], stats["skipped"])
    )
    result = snapshot.restore(store, payload, args.to)
    print(
        "还原到 %s：%d 个文件（跳过 %d，冲突副本 %d）"
        % (args.to, result["written"], result["skipped"], result["conflicts"])
    )
    return 0


def parse_host(target: str, default_port: int) -> "tuple[str, int]":
    if ":" in target:
        host, raw_port = target.rsplit(":", 1)
        return host, int(raw_port)
    return target, default_port


def _local_ip() -> str:
    return net._local_ip()


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=DEFAULT_ROOT, help="仓库目录（默认 ~/.nestd）")

    parser = argparse.ArgumentParser(prog="nestd", description="个人云同步")
    parser.add_argument("--version", action="version", version="nestd %s" % __version__)
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("init", parents=[common], help="初始化仓库和同步口令")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("snapshot", parents=[common], help="给目录做一份快照")
    p.add_argument("source")
    p.add_argument("-t", "--tag", default="")
    p.set_defaults(func=cmd_snapshot)

    p = sub.add_parser("list", parents=[common], help="列出快照")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("show", parents=[common], help="看某份快照的文件")
    p.add_argument("snapshot")
    p.add_argument("-n", "--limit", type=int, default=40)
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("verify", parents=[common], help="检查块是否齐全")
    p.add_argument("snapshot", nargs="?", default="")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("restore", parents=[common], help="把快照还原到目录")
    p.add_argument("snapshot")
    p.add_argument("target")
    p.add_argument("--only", default="")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("gc", parents=[common], help="清掉没有快照引用的块")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_gc)

    p = sub.add_parser("status", parents=[common], help="仓库状态")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("serve", parents=[common], help="启动局域网同步服务")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8760)
    p.add_argument("--token", default="")
    p.add_argument("--mdns", action="store_true")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("push", parents=[common], help="把快照推到另一台机器")
    p.add_argument("snapshot")
    p.add_argument("target", help="host 或 host:port")
    p.add_argument("--port", type=int, default=8760)
    p.add_argument("--token", default="")
    p.set_defaults(func=cmd_push)

    p = sub.add_parser("pull", parents=[common], help="从另一台机器拉快照并还原")
    p.add_argument("target", help="host 或 host:port")
    p.add_argument("snapshot")
    p.add_argument("--to", required=True)
    p.add_argument("--port", type=int, default=8760)
    p.add_argument("--token", default="")
    p.set_defaults(func=cmd_pull)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return int(args.func(args))
    except (NestdError, StoreError, net.NetError, FileNotFoundError, ValueError) as exc:
        print("出错：%s" % exc, file=sys.stderr)
        return 2
