# Changelog

## v0.1.0 — 2026-11-29

第一个版本。

- buzhash 内容定义分块（平均 64 KB），插入/删除只影响附近的块
- 内容寻址存储，同样的块只存一份；`gc` 清理无引用块
- 快照清单 + `restore`，支持 `--only` 前缀与 `--dry-run`
- 局域网 TLS 同步：`serve` / `push` / `pull`，同步口令鉴权
- 可选 mDNS 广播（`[mdns]` extra）
- 还原时本地改动的文件自动备份成 `.conflict-<主机>-<时间>` 副本
- 25 个测试覆盖切块、存储、快照、冲突、TLS 端到端与 CLI
