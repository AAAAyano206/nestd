<p align="center">
  <img src="https://github.com/AAAAyano206/nestd/actions/workflows/test.yml/badge.svg" alt="test">
  <img src="https://img.shields.io/github/v/release/AAAAyano206/nestd" alt="release">
</p>

# nestd

把几台机器上的目录，同步成一条可以回溯的时间线。没有云账号，没有中转服务器，两台机器在同一个局域网里就能对上暗号。

- **内容寻址**：每个块按 sha256 存，同样的内容只存一份
- **块级去重**：buzhash 滚动哈希切块（平均 64 KB），插一段文字只影响附近的块
- **版本历史**：每次快照是一份 JSON 清单，随时回到任意一版
- **局域网同步**：TLS + 同步口令，push / pull 都走加密连接
- **mDNS 发现**：同网段的机器可以按 `_nestd._tcp` 找到彼此（可选装 `zeroconf`）
- **冲突不丢数据**：还原时本地改过的文件会被备份成 `.conflict-<主机>-<时间>` 副本
- **纯标准库**：不装依赖也能跑；只有 mDNS 发现需要可选的 `zeroconf`

## 安装

```bash
pipx install git+https://github.com/AAAAyano206/nestd
# 想开 mDNS 发现
pipx install "git+https://github.com/AAAAyano206/nestd[mdns]"
```

## 快速开始

```bash
# 1. 初始化仓库（默认 ~/.nestd，可用 --root 或 NESTD_ROOT 换）
nestd init

# 2. 给目录做一份快照
nestd snapshot ~/Documents --tag daily

# 3. 看快照、看文件
nestd list
nestd show <快照id前几位>

# 4. 还原到别处（先预演）
nestd restore <id> /tmp/restore --dry-run
nestd restore <id> /tmp/restore
```

### 两台机器同步

在 A 机器上起服务（会打印局域网地址和口令）：

```bash
nestd serve --host 0.0.0.0 --port 8760 --mdns
```

在 B 机器上：

```bash
nestd pull 192.168.1.23:8760 <快照id> --to ~/Documents-copy
```

反过来把 B 的新快照推给 A：

```bash
nestd snapshot ~/Documents --tag from-b
nestd push <快照id> 192.168.1.23:8760
```

口令默认存在 `~/.nestd/token`（0600），也可以用 `--token` 或 `NESTD_TOKEN` 指定。

## 命令

| 命令 | 作用 |
| --- | --- |
| `nestd init` | 建仓库、生成同步口令 |
| `nestd snapshot <目录> [-t 标签]` | 做快照，块级去重 |
| `nestd list` | 列出所有快照 |
| `nestd show <id> [-n N]` | 看快照里的文件 |
| `nestd restore <id> <目录> [--only 前缀] [--dry-run]` | 还原 |
| `nestd verify [id]` | 检查块是否齐全 |
| `nestd gc [--dry-run]` | 清掉没有快照引用的块 |
| `nestd status` | 仓库占用与快照数 |
| `nestd serve [--host] [--port] [--mdns]` | 起局域网同步服务 |
| `nestd push <id> <host[:port]>` | 把快照推过去 |
| `nestd pull <host[:port]> <id> --to <目录>` | 拉快照并还原 |

## 它是怎么存的

```
~/.nestd/
  objects/ab/cdef…     # 块，sha256 命名，只读
  manifests/<id>.json  # 快照清单：路径、大小、权限、块列表
  tmp/                 # 原子写入用的临时文件
  token                # 同步口令
  certs/               # 自签 TLS 证书（首次 serve 时生成）
```

一份清单长这样：

```json
{
  "version": 1,
  "id": "3f2a…",
  "root": "/Users/ayano/Documents",
  "host": "macbook",
  "created_at": "2026-11-29T09:30:00",
  "files": [
    {"path": "notes/a.md", "size": 1024, "mode": 420, "chunks": ["ab12…", "cd34…"]}
  ]
}
```

去重的效果：同一份 900 KB 的文件改一行再快照，通常只会多存一个块。

## 安全与边界

- TLS 是自签证书，客户端默认不校验证书链；安全边界是**同步口令 + 只在你信任的局域网里用**。
- 服务是只读内容 + 写入接口，不执行远端命令；`push` 只传块和清单。
- 冲突副本永远保留，不会静默覆盖本地修改。
- 适合个人几台机器、几十 GB 级别；没有做增量墓碑、多写者并发合并。

## 开发

```bash
git clone https://github.com/AAAAyano206/nestd
cd nestd
uv venv --python 3.9 && uv pip install -e ".[dev]"
pytest -q
```

模块：`chunker`（切块）、`store`（内容寻址）、`manifest`（清单）、`snapshot`（快照/还原）、`conflict`（冲突命名）、`net`（TLS 服务与客户端）、`cli`。

## 发版

改 `nestd/__init__.py` 与 `pyproject.toml` 里的版本号，写进 `CHANGELOG.md`，然后：

```bash
git tag -a v0.2.0 -m "nestd v0.2.0"
git push origin v0.2.0
```

tag 会触发 `release.yml`：跑测试、构建 wheel/sdist、把 CHANGELOG 对应段落作为 Release 说明。

## License

MIT
