# L2 · 协议与进出站适配

L2 回答协议在哪里终止。CLI handler、GUI host、独立 HTTP 入口、MCP、Pi extension 与 IM adapter 各自承担转换。L2 传递已授权的会话上下文；用户身份的可信依据是 daemon 完成认证并提交的账号绑定。打开浏览器和显示用户码属于交互端，OIDC 验证及令牌读取由 daemon 侧适配器承担。

代码清单来自 [历史快照 `9bc60dfa`](https://github.com/Hyprial/hyprial/tree/9bc60dfabdfa55e8101d39ceed7db1267a5ea182)。User Cell 的目标与[完整设计](../../design/user-cell/architecture-and-implementation.md)一致。

```text
CLI                     -> shell CLI handler                 -> daemon socket
Web / Tauri WebView     -> shell GUI session host            -> embedded HTTP projection -> daemon
Local HTTP client       -> shell standalone HTTP listener    -> admitted daemon handle
Harness tool invocation -> daemon MCP server                 -> exposed tool implementation
Daemon harness runtime  -> Codex app-server / Pi RPC         -> harness session
Pi extension            -> local daemon IPC                  -> daemon method
IM platform             -> daemon adapter / worker           -> inbound route & delivery
Message delivery        -> daemon outbound adapter           -> IM platform
```

## 协议端点与调用方向

| 接缝 | Hyprial 侧职责 | 对端及证据 |
| --- | --- | --- |
| CLI handler | 投影参数和输出，传递 operation ID；部分已有命令持有 L4 写入权，见下。 | daemon catalog、CLI inventory。<br>[shell/cli/inventory.py · 15](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/shell/impl/cli/inventory.py#L15) [shell/cli/surface.py · 19](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/shell/impl/cli/surface.py#L19) |
| GUI session / HTTP | 会话鉴权、方法投影、转交已绑定 principal 的 daemon handle；写入结果不明时保留 unknown。 | 前端 live client、本地 ASGI 或显式配置的上游。<br>[shell/gui/host/session.py · 43](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/shell/impl/gui/host/session.py#L43) [shell/gui/host/upstream.py · 14](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/shell/impl/gui/host/upstream.py#L14) [shell/request_http/server.py · 4](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/shell/impl/request_http/server.py#L4) |
| MCP / harness | 工具调用与接收 harness 事件、启动 turn 分别处理。Codex app-server 是外部协议端点；Pi extension 是运行在 Pi 内的 Hyprial 胶水。 | MCP tool server、Codex transport、Pi RPC / local IPC。<br>[daemon/mcp/server.py · 42](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/mcp/server.py#L42) [daemon/harnesses/codex/transport/connection.py · 48](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/harnesses/codex/transport/connection.py#L48) [daemon/harnesses/pi/rpc_client.py · 59](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/harnesses/pi/rpc_client.py#L59) [daemon/harnesses/pi/resources/pi_daemon_ipc.ts · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/harnesses/pi/resources/pi_daemon_ipc.ts#L1) |
| IM | 平台事件转入内部投递；出站按 route 选择适配器。授权流程可能调用本机第三方 lark-cli。 | SDK、平台 API 或已安装的工具。启动第三方 CLI 由 daemon 实现，不产生对 Python shell/ 包的导入。<br>[daemon/adapters/lark/credentials/reauth.py · 303](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/adapters/lark/credentials/reauth.py#L303) [daemon/adapters/lark/outbound/sdk_base.py · 14](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/adapters/lark/outbound/sdk_base.py#L14) [daemon/adapters/worker/process.py · 332](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/adapters/worker/process.py#L332) |

邀请短链和部分 workflow 命令存在 shell 直接进行在线 I/O 或本地写入的路径。#147 将账号提交、外部认证和恢复放在 daemon 侧；客户端继续呈现登录进度、选择及错误。

[六层索引与原始证据包](README.md)
