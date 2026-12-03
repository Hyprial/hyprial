# L5 · 运行时执行

L5 回答谁去执行 I/O、承载 actor、记录未完成操作和恢复。多条 L4 路径会共用这里的能力。现有 Cell runtime 同时缓存/复制文档并承载 actor。#147 采用 #142 的目标划分：Cell 的持久化由 cells 领域经 Storage Port 完成；激活、邮箱和迁移由 Actor Engine 承担。User Cell 是领域类型，首登不引入一个独立运行时进程。

代码清单来自 [历史快照 `9bc60dfa`](https://github.com/Hyprial/hyprial/tree/9bc60dfabdfa55e8101d39ceed7db1267a5ea182)。User Cell 的目标与[完整设计](../../design/user-cell/architecture-and-implementation.md)一致。

```text
Application commands      Startup / recovery       Timers / inbound events
           └───────────────────────┼────────────────────────┘
                     Domain or host runtime
      ┌────────────────────┬───────┴─────────────┬─────────────────┐
  Login / credentials   Cell / Org / OrgFS   Delivery / Sessions   Routine / PAC
      │                    │                     │                   │
      ├────────────────────┴── Shared mechanisms ┴───────────────────┤
      │        ActorHost    Completion matching    Local event bus   │
      │        Process control    Zenoh sessions    Device forwarding│
      └───────────────┬──────────────────────┬───────────────────────┘
                  L6 local stores       External process / peer / issuer
```

## 同一身份在四条执行路径上的作用

| 操作 | 执行顺序与故障边界 |
| --- | --- |
| 登录及设备登记 | daemon 侧认证适配器核验 issuer/sub → 先提交账号绑定 → cells 经 Storage Port 确保 owner 范围的 User Cell。设备持有证明就绪后才登记；进程在两次提交之间退出可恢复。 |
| 给人发消息 | cells 提供可信主体和设备投影，messaging 选择接收端并拥有投递及回执。跨设备切换未确认时暂停远端推送；本机 durable inbox 仍可工作。 |
| 授权暴露服务 | User Cell 校验签发与撤销，Org Cell 提供成员资格及受保护段，暴露设备执行准入，接收端按 grant 来源移除本机派生凭据。组织状态、授权状态、设备是否已执行撤销可在不同时点发生变化。 |
| 模型与 Teleport | Agent Runtime 经 Provider Port 访问模型。Teleport 迁移 Agent 的可搬运状态；目标侧还须验证设备与授权。缺凭据时重新授权。 |

## 各业务使用的执行器

| L4 组 | 使用的 L5 执行器 | 路径说明 |
| --- | --- | --- |
| Identity & Onboarding | Login & credential operations · Daemon lifecycle & recovery | 首次登录轮询和启动接力；纯设备记录可直接落盘。 |
| Agents, Cells & Sessions | Agent sessions & harnesses · Cell runtime · Agent transfer · OrgFS space & document runtime | Agent 托管会话，Cell 对账时可写 OrgFS 镜像；迁移另有源端与目标端。 |
| Providers & Credentials | Login & credential operations | 模型账号认证有自己的 actor；配置读取和授权判断可同步完成。 |
| Organizations | Organization membership · Cell runtime · OrgFS space & document runtime | 名册写入由组织 actor 协调；组织 Cell 和共享空间各自有实现。 |
| OrgFS | OrgFS space & document runtime | 文档提交、checkout、空间同步；持久化止于各空间的 store。 |
| Messaging & Conversations | Message delivery & conversations | 消息托管、回执、收件箱重试、会话记录；远端投递选用传输会话。 |
| IM Adapters & Routes | IM adapter workers · Message delivery & conversations | 平台 worker 与原生 session 由适配器管理；进入内部投递路径后使用消息能力。 |
| Services & Network | Named service connections · OrgFS space & document runtime | 连接管理器设置端口映射；从 OrgFS 取目录时使用共享空间。 |
| Routines | Routine scheduler · Workflow & PAC execution | 例程注册表负责到期、暂停和恢复；PAC 类型的动作进入图执行。 |
| Workflows & PAC | Workflow & PAC execution · Message delivery & conversations | 图和 worker 生命周期由 PAC 管理；需要发通知时使用已有消息投递。 |
| Event Policies & Usage | Event consumers & usage | 本机事件通过 HookBus 到消费者，用量采样和告警由各自模块处理。 |
| Operations & Diagnostics | Daemon lifecycle & recovery · Event consumers & usage | 启停、恢复、更新与采样；状态读取可能只是查询已有快照。 |

### Login & credential operations · daemon/ · identity/

polling · operation receipts · auth retries

首次登录的后台 driver 在两次 issuer 轮询之间释放锁；BootstrapRuntime 和操作记录服务跟踪进度、接力与恢复。模型提供方认证另有 ProviderAuthAuthority 管理并发命令和重试。

用户登录和模型账号登录是两条独立路径。设备记录还有同步文件写入路径。

[daemon/application/onboarding/first_login/driver.py · 230](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/application/onboarding/first_login/driver.py#L230) · [daemon/onboarding/runtime.py · 91](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/onboarding/runtime.py#L91) · [daemon/onboarding/operations/service.py · 143](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/onboarding/operations/service.py#L143) · [identity/onboarding/service.py · 216](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/identity/impl/onboarding/service.py#L216) · [identity/provider_auth/actor/_authority.py · 112](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/identity/impl/provider_auth/actor/_authority.py#L112) · [identity/device/store.py · 106](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/identity/impl/device/store.py#L106)

### Agent sessions & harnesses · identity/ · daemon/

agent state · session ownership · process I/O

AgentActor 持有单个 Agent 的执行状态；SessionActor 管会话。进程 I/O 端口提交启动、停止和调用，HarnessLauncher 选定对应机制并取得可管理的进程句柄。

Codex app-server、Claude SDK worker 和 Pi RPC 有各自的交互协议。具体 harness 的执行边界在 Hyprial 调用端之外。

[identity/agents/actor/_core.py · 115](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/identity/impl/agents/actor/_core.py#L115) · [daemon/session_actor/actor.py · 79](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/session_actor/actor.py#L79) · [daemon/harnesses/actor/io_port.py · 148](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/harnesses/actor/io_port.py#L148) · [daemon/harnesses/runtime/launcher.py · 299](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/harnesses/runtime/launcher.py#L299) · [daemon/harnesses/codex/client.py · 87](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/harnesses/codex/client.py#L87)

### Cell runtime · daemon/

local index · OrgFS mirror · reconciliation

CellRuntime 先更新本机缓存，标记待写，再把 Cell 版本同步到 OrgFS。Agent Cell 的成员协调器对比声明的成员和运行记录，生成启动、回收等动作。

Cell 文档含 kind、authority、scope 和 revision。组织名册有自己的 OrgCellActor。kernel 返回的 ActorCell 是给 actor 发命令的句柄，领域 Cell 文档由 daemon/cells 定义。

[daemon/cells/runtime/service.py · 403](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/cells/runtime/service.py#L403) · [daemon/cells/runtime/service.py · 437](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/cells/runtime/service.py#L437) · [daemon/cells/runtime/mirror.py · 118](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/cells/runtime/mirror.py#L118) · [daemon/cells/reconcile/actor.py · 134](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/cells/reconcile/actor.py#L134) · [daemon/cells/reconcile/planner.py · 185](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/cells/reconcile/planner.py#L185) · [daemon/cells/model.py · 286](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/cells/model.py#L286) · [daemon/org/cell_actor/sync.py · 375](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/org/cell_actor/sync.py#L375)

### Agent transfer · daemon/ · identity/

export · verify · land · restart

源节点协调导出并打包，目标节点验证包，落地工作区并按计划重新启动。源、目标操作各自跟踪提交状态，支持识别重复请求。

一次跨机迁移还会调用已有的 Agent 生命周期能力；迁移协议本身理解 Agent 和工作区。

[daemon/teleport/source/service.py · 83](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/teleport/source/service.py#L83) · [daemon/teleport/stream/pack.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/teleport/stream/pack.py#L1) · [daemon/teleport/target/service.py · 216](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/teleport/target/service.py#L216) · [daemon/teleport/target/pipeline.py · 49](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/teleport/target/pipeline.py#L49) · [daemon/teleport/target/pipeline.py · 72](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/teleport/target/pipeline.py#L72) · [identity/agents/migration/coordinator.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/identity/impl/agents/migration/coordinator.py#L1)

### Organization membership · daemon/

per-org actor · roster · reconciliation

OrgCellActor 串行处理一个组织的名册增删、邀请和修复。邀请入口直接写 OrgFS 的目录和 ACL 空间。配置 Casdoor 凭据后，旧同步器仍可发起移除流程。

Owner Org Cell 保存名册；外部发现传入 confirmed=False，确认与网络准入各有自己的检查。

[daemon/org/cell_actor/actor.py · 122](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/org/cell_actor/actor.py#L122) · [daemon/org/cell_actor/actor.py · 249](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/org/cell_actor/actor.py#L249) · [daemon/org/cell_actor/actor.py · 299](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/org/cell_actor/actor.py#L299) · [daemon/org/network/casdoor/membership.py · 91](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/org/network/casdoor/membership.py#L91) · [daemon/org/network/ipc.py · 908](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/org/network/ipc.py#L908) · [daemon/org/network/casdoor/sync.py · 538](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/org/network/casdoor/sync.py#L538) · [daemon/org/network/tailnet/__init__.py · 185](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/org/network/tailnet/__init__.py#L185)

### OrgFS space & document runtime · daemon/ · pycrdt

space state · document commits · peer sync

OrgFsRuntime 装配空间 facade、blob、状态存储和 checkout。提交时计算文档增量，按批写入空间 store，成功后才发出本地提交后续动作。跨机同步使用空间订阅。

Cell 写镜像，组织更新成员，服务目录读空间，操作的都是同一套空间和文档模型。pycrdt 是库，本地数据文件与跨机传输各有边界。

[daemon/orgfs/composition/state/runtime.py · 114](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/orgfs/composition/state/runtime.py#L114) · [daemon/orgfs/document/coordinator/commit.py · 148](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/orgfs/document/coordinator/commit.py#L148) · [daemon/orgfs/state/files.py · 182](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/orgfs/state/files.py#L182) · [daemon/orgfs/sync/space.py · 225](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/orgfs/sync/space.py#L225) · [daemon/service_connect/registry.py · 166](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/service_connect/registry.py#L166) · [pyproject.toml · 30](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/pyproject.toml#L30)

### Message delivery & conversations · daemon/

custody · receipts · retries · recording

投递协调器维护消息由谁负责、何时重试和何时确认。远端收件箱链路发布投递帧并等回执。面向本机 harness 的投递还有重试泵；会话记录器维护交互记录。

普通收件箱投递、无需回执的系统通知、本机唤醒选用不同路径。远端传输只负责递送字节，消息终态由消息代码解释。

[daemon/inbox/actor/coordinator.py · 71](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/inbox/actor/coordinator.py#L71) · [daemon/inbox/links/zenoh_link.py · 162](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/inbox/links/zenoh_link.py#L162) · [daemon/inbox/service/delivery/retry.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/inbox/service/delivery/retry.py#L1) · [daemon/runtime/reconcile.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/runtime/reconcile.py#L1) · [daemon/delivery/authority.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/delivery/authority.py#L1) · [daemon/conversations/record/recorder.py · 263](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/conversations/record/recorder.py#L263)

### IM adapter workers · daemon/

worker start · readiness · session ownership

独立 worker 路径创建子进程，用本机控制和就绪连接管理生命周期；原生 session 有单写者锁。Lark 用户重认证在需要时查找并启动外部 lark-cli。

L2 描述平台协议如何进入 Hyprial；这里只看 worker 如何活着、退出和重新启动。外部二进制调用与导入 Hyprial 的 shell/ 是两种依赖。

[daemon/adapters/worker/process.py · 332](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/adapters/worker/process.py#L332) · [daemon/adapters/worker/process.py · 421](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/adapters/worker/process.py#L421) · [daemon/adapters/worker/session.py · 46](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/adapters/worker/session.py#L46) · [daemon/adapters/lark/credentials/reauth.py · 278](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/adapters/lark/credentials/reauth.py#L278) · [daemon/adapters/lark/credentials/reauth.py · 303](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/adapters/lark/credentials/reauth.py#L303)

### Named service connections · daemon/

resolve device · map port · restore binding

ServiceManager 读取服务条目，解析受保护的目标设备，保存连接意图，请求 map_service 并记录实际端口。重新连接时核对已有映射。目录可来自 OrgFS。

命名服务理解服务名、设备身份、远端口和期望连接；转发基座把这些参数落实为端口映射。该连接路径要求控制器支持 service-connect。

[daemon/service_connect/manager.py · 601](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/service_connect/manager.py#L601) · [daemon/service_connect/manager.py](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/service_connect/manager.py) · [daemon/service_connect/manager.py · 665](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/service_connect/manager.py#L665) · [daemon/service_connect/registry.py · 166](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/service_connect/registry.py#L166) · [daemon/service_connect/io.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/service_connect/io.py#L1)

### Routine scheduler · biz/ · daemon/

timers · due work · pause / resume

RoutineFacade 接收到期时间，把带代次的命令提交给注册表。注册表剔除过期 timer，更新例程及待执行工作。daemon 接入运行中的例程服务；PAC 类型的动作可继续派到图执行。

例程间隔、暂停、恢复和重复执行的判定留在 biz/routine。通用定时器只知道何时发信号。

[biz/routine/execution/service.py · 432](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/biz/impl/routine/execution/service.py#L432) · [biz/routine/execution/registry/core.py · 159](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/biz/impl/routine/execution/registry/core.py#L159) · [biz/routine/execution/registry/core.py · 539](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/biz/impl/routine/execution/registry/core.py#L539) · [biz/routine/execution/registry/core.py · 487](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/biz/impl/routine/execution/registry/core.py#L487) · [biz/routine/execution/pac_dispatch.py · 123](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/biz/impl/routine/execution/pac_dispatch.py#L123) · [daemon/application/actors/routines.py · 850](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/application/actors/routines.py#L850)

### Workflow & PAC execution · daemon/

graph transitions · workers · notifications

工作流服务推进运行实例，PAC reactor 处理图事件与待发通知。daemon 的 PAC 接口负责 worker 启停，通知发送器可调用类型化投递端口，把通知交给收件箱。

图的节点、截止时间、运行日志和幂等键保留在 PAC；消息传输和回执复用投递模块。

[daemon/pac/workflows/runtime/core.py · 194](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/pac/workflows/runtime/core.py#L194) · [daemon/pac/workflows/runtime/core.py · 233](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/pac/workflows/runtime/core.py#L233) · [daemon/pac/graphs/reactor.py · 200](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/pac/graphs/reactor.py#L200) · [daemon/pac/actors/daemon.py · 179](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/pac/actors/daemon.py#L179) · [daemon/pac/actors/daemon.py · 280](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/pac/actors/daemon.py#L280) · [daemon/pac/storage/store.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/pac/storage/store.py#L1)

### Event consumers & usage · biz/ · daemon/

recap · reminders · usage sampling · alerts

订阅者接到事件后决定何时总结、提醒或触发配额检查。UsageAuthority 维护用量采样；daemon watchdog 处理观测值、告警及重试。诊断查询可以读取已经建立的视图。

发布和分发事件属于公共 HookBus。提醒对象、计量和配额的业务含义留在消费者。查询已有视图时不会因此重新运行采样。

[biz/hooks/recap/consumer.py · 62](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/biz/impl/hooks/recap/consumer.py#L62) · [biz/hooks/reminder/consumer.py · 80](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/biz/impl/hooks/reminder/consumer.py#L80) · [biz/hooks/quota/consumer.py · 55](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/biz/impl/hooks/quota/consumer.py#L55) · [biz/usage_actor.py · 156](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/biz/impl/usage_actor.py#L156) · [daemon/operations/watchdog_actor.py · 362](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/operations/watchdog_actor.py#L362) · [shell/daemon_wiring/hooks.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/shell/impl/daemon_wiring/hooks.py#L1)

### Daemon lifecycle & recovery · daemon/

startup · restore · drain · maintenance

宿主负责启动、恢复、停止各子系统，自动更新有单独的执行权威。StatePersistenceAuthority 串行化 desired state 和 lifecycle journal 的写入；这一处同时供多种运行操作使用。

L5 的写入协调器面向指定的状态与日志；底层数据库和其他业务自己的存储实现归 L6。启动和恢复也能自行触发后台工作。

[daemon/application/startup.py · 174](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/application/startup.py#L174) · [daemon/application/restore.py · 46](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/application/restore.py#L46) · [daemon/application/shutdown.py · 162](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/application/shutdown.py#L162) · [daemon/state_persistence/authority.py · 47](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/state_persistence/authority.py#L47) · [daemon/autoupdate/actor.py · 54](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/autoupdate/actor.py#L54) · [daemon/processes/orphan/recovery.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/processes/orphan/recovery.py#L1)

### Actor execution · kernel/ · Rust

ActorHost · mailboxes · timers · effects

只要代码提交带类型的命令、安排定时器或把慢操作移出邮箱，就可以复用同一套执行接口。每个实例仍拥有自己的状态和邮箱。默认后端经 PyO3 调 Rust，使用 Ractor、Tokio；也可显式选择 Python reference-abi。

[kernel/actor_runtime/port/host.py · 49](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/kernel/impl/actor_runtime/port/host.py#L49) · [kernel/actor_runtime/port/cell.py · 29](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/kernel/impl/actor_runtime/port/cell.py#L29) · [kernel/actor_runtime/port/engine.py · 37](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/kernel/impl/actor_runtime/port/engine.py#L37) · [daemon/composition/actors/__init__.py · 36](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/composition/actors/__init__.py#L36) · [crates/hyprial-py/Cargo.toml · 18](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/crates/hyprial-py/Cargo.toml#L18)

### Async completion matching · daemon/

waiters · generation · completion

发起方先登记等待者，再提交操作。完成事件按 correlation ID 和可选的 generation/version 找回等待者。生命周期协调和路由注册都使用这一机制。等待者使用 threading.Event 唤醒调用方；邮箱接纳和操作完成分别记录。

[daemon/correlation/correlation.py · 64](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/correlation/correlation.py#L64) · [daemon/correlation/correlation.py · 95](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/correlation/correlation.py#L95) · [daemon/application/actors/lifecycle_ops.py · 166](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/application/actors/lifecycle_ops.py#L166) · [daemon/lifecycle_manager/process.py · 668](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/lifecycle_manager/process.py#L668) · [daemon/route_registration/client.py · 35](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/route_registration/client.py#L35)

### Local event bus · kernel/

publish · subscribe · observer lanes

发布者给事件加上来源和序号，HookBus 分发给本机的订阅者。提醒、总结和配额各自解释事件；总线的订阅通道使用 ActorHost.effect_lane 依次执行该订阅者的回调。具体消费者由 shell 在启动阶段装配。

[kernel/hooks/publisher.py · 47](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/kernel/impl/hooks/publisher.py#L47) · [kernel/hooks/bus.py · 162](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/kernel/impl/hooks/bus.py#L162) · [kernel/hooks/bus.py · 82](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/kernel/impl/hooks/bus.py#L82) · [shell/daemon_wiring/hooks.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/shell/impl/daemon_wiring/hooks.py#L1) · [biz/hooks/quota/consumer.py · 55](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/biz/impl/hooks/quota/consumer.py#L55)

### Process control · kernel/ · daemon/

child groups · signals · recovery

kernel 提供进程组登记、探活、发信号与回收；daemon 追踪其负责的子进程并在恢复时处理遗留进程。Codex、Claude SDK、Lark 应用授权共用进程组。独立 IM worker 启动另走 subprocess。

[kernel/manysys/process/owned_process.py · 709](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/kernel/impl/manysys/process/owned_process.py#L709) · [kernel/manysys/process/owned_process.py · 733](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/kernel/impl/manysys/process/owned_process.py#L733) · [daemon/harnesses/agent_sdk/__init__.py · 203](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/harnesses/agent_sdk/__init__.py#L203) · [daemon/harnesses/codex/process.py · 458](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/harnesses/codex/process.py#L458) · [daemon/adapters/lark/credentials/authorization/process.py · 33](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/adapters/lark/credentials/authorization/process.py#L33) · [daemon/processes/supervisor.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/processes/supervisor.py#L1) · [daemon/processes/orphan/recovery.py · 1](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/processes/orphan/recovery.py#L1)

### Transport sessions · daemon/ · Zenoh

put · subscribe · query · recovery

Hyprial 管理 session 生命周期、订阅和重连，Zenoh 提供传输。Inbox 在自己的 key 上发消息并等回执，OrgFS 在另一个 key 上订阅空间更新；TransportSessionAuthority 通过 ActorHost.spawn 创建内部 actor，再调用 Zenoh。

[daemon/transport/session_actor.py · 421](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/transport/session_actor.py#L421) · [daemon/transport/session_actor.py · 786](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/transport/session_actor.py#L786) · [daemon/transport/zenoh/transport.py · 683](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/transport/zenoh/transport.py#L683) · [daemon/inbox/links/zenoh_link.py · 164](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/inbox/links/zenoh_link.py#L164) · [daemon/orgfs/sync/space.py · 225](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/orgfs/sync/space.py#L225) · [pyproject.toml · 20](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/pyproject.toml#L20)

### Device forwarding · daemon/ · Go sidecar

peer slots · local port mappings

启用转发时，daemon 监督本机 hyprial-tailcat 子进程，控制请求走标准输入输出。转发监督状态使用 daemon 内的 actor，Go sidecar 在独立进程中处理映射端口或 slot 上的流量。命名服务可请求映射；Zenoh 也可按配置使用转发端点。

[daemon/forwarding/supervisor.py · 104](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/forwarding/supervisor.py#L104) · [daemon/forwarding/supervisor.py · 263](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/forwarding/supervisor.py#L263) · [daemon/forwarding/controller.py · 237](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/forwarding/controller.py#L237) · [daemon/application/netendpoints/endpoints.py · 229](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/application/netendpoints/endpoints.py#L229) · [sidecar/hyprial-tailcat/internal/engine/slots.go · 225](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/sidecar/hyprial-tailcat/internal/engine/slots.go#L225) · [sidecar/hyprial-tailcat/go.mod · 6](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/sidecar/hyprial-tailcat/go.mod#L6)

## 执行层调用证据

| 调用方 | 被调用方 | 源码 |
| --- | --- | --- |
| FirstLogin._authorize | BootstrapRuntime.poll_authentication | [daemon/application/onboarding/first_login/driver.py · 279](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/application/onboarding/first_login/driver.py#L279) |
| ProcessIoPort.start | HarnessLauncher.start | [daemon/harnesses/actor/io_port.py · 148](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/harnesses/actor/io_port.py#L148) |
| CellMirror.write | OrgFs.write_text | [daemon/cells/runtime/mirror.py · 125](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/cells/runtime/mirror.py#L125) |
| land_and_start | host.activate | [daemon/teleport/target/pipeline.py · 88](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/teleport/target/pipeline.py#L88) |
| OrgCellActor.org_invite | membership service.invite | [daemon/org/cell_actor/actor.py · 313](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/org/cell_actor/actor.py#L313) |
| StateCommit._commit_many | registry.store.commit | [daemon/orgfs/document/coordinator/commit.py · 148](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/orgfs/document/coordinator/commit.py#L148) |
| ZenohDeliveryTransport.deliver | session.put | [daemon/inbox/links/zenoh_link.py · 164](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/inbox/links/zenoh_link.py#L164) |
| AdapterWorkerLauncher.spawn | subprocess.Popen | [daemon/adapters/worker/process.py · 367](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/adapters/worker/process.py#L367) |
| ServiceManager._map | I/O control (map_service) | [daemon/service_connect/manager.py · 674](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/service_connect/manager.py#L674) |
| RoutineFacade.submit_timer | submit(RoutineTimerElapsedCommand) | [biz/routine/execution/service.py · 443](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/biz/impl/routine/execution/service.py#L443) |
| DaemonPacNotificationSender.send | delivery_io.deliver | [daemon/pac/actors/daemon.py · 281](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/pac/actors/daemon.py#L281) |
| QuotaHookConsumer.observe | watchdog.observe_readings | [biz/hooks/quota/consumer.py · 59](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/biz/impl/hooks/quota/consumer.py#L59) |
| StatePersistenceAuthority | desired_store.load | [daemon/state_persistence/authority.py · 74](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/state_persistence/authority.py#L74) |

[六层索引与原始证据包](README.md)
