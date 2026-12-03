# Hyprial 架构资料 · 2026-12-03

六篇文稿按一次请求的职责分层。现状清单及源码链接固定在 `9bc60dfa`；涉及 User Cell 的目标按 [PR #147](https://github.com/Hyprial/hyprial/pull/147) 校订，实施设计的代码基线为 `7325e9a1`。

| 层 | 文稿 | 主要问题 |
| --- | --- | --- |
| L1 | [客户端](L1-clients.md) | 谁在发起请求？ |
| L2 | [协议与进出站适配](L2-adapters.md) | 协议由哪个模块转换？ |
| L3 | [请求分派](L3-dispatch.md) | 哪个进程阶段和 handler 可以接收请求？ |
| L4 | [应用逻辑与三个 Cell](L4-application.md) | 谁有权决定身份、服务授权与消息状态？ |
| L5 | [运行时执行](L5-runtime.md) | daemon、Actor Engine 和适配器各执行什么？ |
| L6 | [持久化与数据边界](L6-persistence.md) | 哪份数据由谁持有，副本与本机状态如何恢复？ |

**当前 User Cell 文稿**包括数据格式、L1–L6 登录路径、提交与恢复、与 Org/Agent/Provider/messaging 的边界、迁移批次、验收和四项待裁定问题。[完整设计](../../design/user-cell/architecture-and-implementation.md)

| 版本 | L1–L6 | User Cell |
| --- | --- | --- |
| 与 #147 对齐的离线包 | [六篇正文、存储图与代码证据](hyprial-L1-L6-pr147.zip) | [实施设计、首登示例](hyprial-user-cell-pr147.zip) |
| 早期原包，按原字节保留 | [六篇 HTML 及完整历史证据](archive/mobe-L1-L6-9bc60dfa.zip) | [早期 HTML、JSON、撤销用例及证据](archive/mobe-user-cell-9bc60dfa.zip) |

原包用于追溯。早期的 `keyed/account` 示例、通用凭据 consent 账本，以及单列 User Runtime 的图反映了讨论过程。#147 采用 subject binding，区分暴露服务的授权与模型凭据管理，由通用 Engine 承载 Cell。服务撤销在长期离线设备上的收敛仍是验收条件。
