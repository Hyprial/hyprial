# L1 · 客户端

L1 回答谁在调用。CLI、网页、桌面壳、Agent harness 和外部 IM 各有自己的入口。客户端负责选择操作、展示进度和错误。User Cell 设计允许先登录再决定是否创建 Agent；首次可用性可用「能否给自己发出并查到一条消息」衡量。

代码清单来自 [历史快照 `9bc60dfa`](https://github.com/Hyprial/hyprial/tree/9bc60dfabdfa55e8101d39ceed7db1267a5ea182)。User Cell 的目标与[完整设计](../../design/user-cell/architecture-and-implementation.md)一致。

```text
L1  Clients        CLI     Web / Native GUI     Agent Harnesses     IM / HTTP Clients
                     │             │                   │                    │
L2  Adapters     CLI handlers   GUI host / HTTP     MCP / dedicated     IM / HTTP
                     └─────────────┴──────────┬────────┘                   │
L3  Dispatch                 Bootstrap host / Serving IPC router           │
                             Method registry / Direct branches             │
                                              │                    Adapter callbacks
L4  Application           Identity · Agents · Organizations · Messaging ◀──┘
                         Providers · OrgFS · Services · Automation · Operations
                                              │
L5  Execution             Domain runtimes · Shared actor host · External I/O*
                                              │
L6  Persistence           SQLite · Private files · OrgFS space stores / mirrors

* Target for outbound effects. Some application paths call external systems directly today.
```

## 客户端与实际下一跳

| 调用方 | 代码或进程 | 下一跳 |
| --- | --- | --- |
| CLI | Python CLI；参数、TTY 和输出归 shell。 | 多数在线操作交给 daemon；初始化和离线维护另有路径。<br>[cli.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/cli.py#L1) [shell/cli/surface.py · 19](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/shell/impl/cli/surface.py#L19) |
| Web / Desktop GUI | 共享 gui 前端；桌面程序用 Tauri 启动 GUI 会话并将同一界面装入 WebView。 | 浏览器到同源 GUI session host，然后选择 daemon 或 mock driver。<br>[gui/src/adapters/live/client.ts · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/gui/src/adapters/live/client.ts#L1) [clients/native/src-tauri/src/main.rs · 114](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/clients/native/src-tauri/src/main.rs#L114) [shell/gui/host/local/__init__.py · 3](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/shell/impl/gui/host/local/__init__.py#L3) |
| Agent harnesses | Claude、Codex、Pi、agy 在 Agent 执行时提供模型交互。Hyprial 含有对应启动、交互或投递胶水。 | harness 调工具和 daemon 驱动 harness 是两条有方向的通路。<br>[daemon/mcp/server.py · 42](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/mcp/server.py#L42) [daemon/harnesses/codex/app_server.py · 95](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/harnesses/codex/app_server.py#L95) [daemon/harnesses/pi/resources/pi_daemon_ipc.ts · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/harnesses/pi/resources/pi_daemon_ipc.ts#L1) [daemon/harnesses/agy/__init__.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/harnesses/agy/__init__.py#L1) |
| IM / HTTP clients | 飞书等客户端位于平台侧；直接 HTTP 调用方可独立于 GUI。 | IM 平台事件到 adapter；直接客户端到获授权的本地 HTTP endpoint。<br>[daemon/adapters/telegram/transport.py · 50](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/adapters/telegram/transport.py#L50) [shell/request_http/server.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/shell/impl/request_http/server.py#L1) |

## 首次使用与社区验证

| 投入 | 用户第一次能完成什么 | 社区如何参与和验证 |
| --- | --- | --- |
| 降低首次使用成本 | 现有 quickstart 依次 init、login、doctor、显式创建并启动 agent。建议让 CLI 和 GUI 均提供从登录到第一条可查询回执的短路径，失败展示同一个操作号与恢复动作。 | 发布可复现示例与无凭据的 contract mock 演示，写明切换真实服务所需条件。分别统计自愿报告的首次真实回执耗时与失败步骤。<br>[README.md · 162](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/README.md#L162) [docs/guides/onboarding-checklist.md · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/docs/guides/onboarding-checklist.md#L1) [contract/daemon-request/contract_mock/contract.py · 58](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/contract/daemon-request/contract_mock/contract.py#L58) |
| Magpie / Herdr | Magpie 草稿拟接手 provider 登录与密钥管理，可缩短模型配置；Herdr 作为交互体验的候选。接入后仍须能追到原有操作和消息回执。 | 给维护者公开适配契约、一个能跑的参考 adapter 和兼容测试。首个版本以新贡献者可独立完成接入为验收。Magpie 草稿见 [PR #97](https://github.com/Hyprial/hyprial/pull/97) ；本次基线未确立 Herdr 为公共调度入口。 |
| 维护核心边界 | CLI、GUI、IM 共享账号、归属、发送与拒绝语义，接入端决定如何呈现。 | 公开贡献说明提供了面向 dev 的分支规则。先开放带复现步骤的 issue 模板、样例、契约验收结果和版本支持表；跟踪有多少外部复现能转为已验证修复。<br>[README.md](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/README.md) [contract/daemon-request/README.md · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/contract/daemon-request/README.md#L1) |

[六层索引与原始证据包](README.md)
