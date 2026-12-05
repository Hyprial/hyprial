# 模型绑定与 GUI 的 Magpie 替代设计及实施台账

- 日期：2026-12-03；状态：WIP，初稿固定 `d3c541a` 独立设计评审 PASS；2026-12-04 已收到主会话改名与迁移安排，待对齐模型绑定实施分工，未实施（见第 10 节）。
- 开发：codex-gui-orgs-review；独立评审：cc-gui-orgs。
- 基线：`dev@4996472318ea17210040022247edb9c9e76e0220`；仓库：[Hyprial/mobe](https://github.com/Hyprial/mobe)。
- 责任交还：负责人 2026-12-03 指示将 #84/#85/#86 的模型绑定与 GUI 后续交还原开发位；Magpie provider 管理和模型网关服务授权适配仍由 #97 线负责。
- 上位决定：[Provider / Magpie](provider-magpie-2026-11-27.md)（#97）、[架构边界](architecture-boundaries-2026-12-03.md)（#135）、[目标模块结构](module-structure-target-2026-12-03.md)（#142）。本文不重开这些决定。

本文只提出替代设计、依赖和验收。这里的目标字段、端口和流程不是当前运行时契约；以实施 PR 同步的 MethodSpec、存储契约和实测结果为准。旧 [#71](https://github.com/Hyprial/mobe/pull/71) 按负责人留言在新方案确定后关闭，保留历史证据索引；本设计 PR 承接替代工作的执行记录，最后收口。

## 1. 现状与替代范围

固定基线已包含绑定存储、启动准入和可恢复配置操作，但并未完成 Magpie 接入。已核对的前序处置如下；关闭 PR 本身不是合入证据。

| 前序 | 当前处置 | 本线如何接续 |
|---|---|---|
| #81 | 已合入，merge `d00ba6429a2d6fc2634dec63c22d56c4c3e260ba` | 复用 incarnation/member、条件写、操作回执和销毁标记机制 |
| #82 | 由 [#129](https://github.com/Hyprial/mobe/pull/129) 替代合入，merge `ea84cb817d5f668d333ed4fee7fb272832ac4f5c` | 重写绑定启动解析，保留单一生命周期权威 |
| #83 | 由 [#130](https://github.com/Hyprial/mobe/pull/130) 合入，merge `dc8481cb5f46fa5cbedaf0c2ae6b882536fb1ccd` | 复用 configure/status/cancel 与 Cell CAS 协调语义 |
| #96 | 由 [#131](https://github.com/Hyprial/mobe/pull/131) 合入，merge `8837c505dfc49fca6f890c418ca5742d4832f1db` | 从当前声明重生成契约、客户端和清单，不摘旧快照 |
| [#84](https://github.com/Hyprial/mobe/pull/84) | 旧分支冻结，不按原案合入 | 保留显式创建、部分创建恢复意图；删除 nativeAuthRef、原生登录文件与 Key 注入方案 |
| [#85](https://github.com/Hyprial/mobe/pull/85) | 旧分支冻结，不按原案合入 | 删除在本产品保存地址/Key、connectionRef 和 provider-test 的方案；连接页改接 #97 的管理能力 |
| [#86](https://github.com/Hyprial/mobe/pull/86) | 旧分支冻结，不按原案合入 | 保留选择 harness、手填模型 ID、配置恢复、显式启动/停止与刷新回读的用户体验 |

固定基线的代码证据：

- [model MethodSpec](../../src/hyprial/daemon/impl/request_catalog/model/__init__.py) 与 [schemas](../../src/hyprial/daemon/impl/request_catalog/model/schemas.py)：三个方法存在，配置仍要求 `authKind=connection`、`connectionRef/configRevision`。
- [配置 service](../../src/hyprial/daemon/impl/application/model_binding/configure/service.py) 仍调用 Secret/grant 解析，只接受 Pi/headless；[coordinator](../../src/hyprial/daemon/impl/application/model_binding/configure/coordinator.py) 已有 durable prepare、Cell CAS、checkpoint、补偿取消。
- [绑定模型](../../src/hyprial/daemon/impl/desired_state/bindings/models.py) 与 [存储契约](../../contract/daemon-request/model-binding-storage.md) 包含旧认证引用；它们不是目标格式。
- [AgentForm](../../gui/src/features/agents/impl/AgentForm.tsx)、[CredentialsTab](../../gui/src/features/agents/impl/detail/CredentialsTab.tsx)、[连接 API](../../gui/src/features/connections/shared-credentials-api.ts) 仍有 Key/登录文件选择与旧测试入口；新模型配置页面尚未合入此基线。

不把旧分支整片 cherry-pick 到新分支。可复用组件、状态机及测试逐项核对后摘取；旧 CI、Pi 版本与厂商证据只作历史参考，新树重新验收。业务术语沿用 [GLOSSARY](../../GLOSSARY.md)；实施切换时同步其中 model binding、model credential、credential test 等旧定义，不能提前把目标写成现状。

## 2. 权威与模块边界

```text
GUI / CLI → Daemon Request（同一 MethodSpec，经既有 HTTP / IPC 投影）
          → Agent Cell 领域服务 → Agent Runtime → Provider Port
                                            └→ Harness Runtime → Harness Port
Provider / Harness Adapter 实现端口；core/app 选择并装配实现
```

| 事实或动作 | 权威 / 目标落位 | 本线范围 |
|---|---|---|
| Agent incarnation、成员身份、Cell revision、成员 kind/model | `core/domain/cells` 的公开能力 | 消费并做 CAS，不直接改其数据库 |
| 绑定、操作回执、模型选择、启动前核对 | `core/runtime/agent`，持久化经既有 authority/Storage Port | 本线负责；不另建第二份 desired state |
| 模型目录、网关就绪、provider 登录与账号 | `core/runtime/ports` 后的 `core/edge/adapters/provider` | #97 线提供；本线不直连 Magpie API |
| 真实 harness 启动、停止、会话与协议适配 | `core/runtime/harness`、Harness Port 及 adapter | 本线接入模型配置；保留已有生命周期/会话占用权威 |
| 参数、错误、准入、IPC/HTTP/MCP 投影 | `core/edge/api`；基础传输和契约类型留 kernel | 一份 MethodSpec，传输不复制业务判断 |
| 实现选择 | `core/app` | 显式注入端口；领域、Runtime 不隐式发现具体 adapter |
| 表单、等待、通知和回读展示 | CLI 与根 `gui/` | 不读凭据/配置文件，不 import core，不写第二份操作真相 |

这些是 #142 的目标位置。固定基线仍是五模块结构，没有完成迁移。先按第 10 节与主会话对齐最小骨架/端口的承接和并行顺序，再固定各片实际依赖提交，核对路径映射与 import 门；不把全部架构迁移完成当作本线统一开工前置，不在旧结构和新结构各留一个活跃实现。

模型绑定存储归 Agent Runtime；Cell 的模型意图仍由领域权威拥有。Runtime 与 Cell 的协调经公开端口传递不可变身份、revision、意图和结果；不得把当前 coordinator 中的 Cell 实现 import 原样搬入 Runtime。Storage Adapter 只执行存储操作，不解释领域语义。

公开请求遵循 A8：不返回原生登录路径、凭据位置、启动环境、SDK 类型或以 harness/provider 命名的错误码。失败使用中性分类与必要的 `harness` 标识。用户主动选择的工作目录沿用既有启动输入，不借此公开 agent 私有原生目录。

## 3. 绑定、恢复与版本切换

### 3.1 目标配置

用户配置仅包含 `harness`、`mode` 和精确的 `model` ID。服务端派生 `intentDigest`；记录仍绑定不可变的 `Agent.agent_id` 与稳定 member ID，并保留 `bindingRef/bindingRevision`、`operationId`。显示名不能作为 incarnation 键。

删除 `authKind`、`connectionRef`、`configRevision`、`nativeAuthRef`。不存 endpoint、模型 Key、网关 Key、provider 账号 ID 或实际命中的分组后端。所有模型凭据包括 OAuth 均由 Magpie 管理；daemon 的本机管理 key 是 #97 的私有管理资源，永不进入本线公开结果、绑定或 worker。

模型 ID 按网关目录核对，包括 `group/...`；不硬编码厂商/模型列表，不修剪或改写 ID。空值、首尾空白和控制字符拒绝。harness/mode 的可用组合由 daemon 能力决定；GUI 可呈现该能力，后端仍独立校验。

### 3.2 保留可恢复协调

1. 先核调用者与 owned Agent incarnation、cleanup 标记、既有 operation，再核 revision 和目标能力。新配置的模型目录核对经 Provider Port，不能持全局存储锁等网络。
2. 新操作仍为 `prepare → Cell CAS → proof → applied checkpoint → finalize`；参数摘要包含 configuration 与协调计划。一个 binding 只能有一个未终结操作。
3. 同 operationId、同摘要的终态返回原回执，不因网关暂不可用而变成失败；未完成操作继续时重新核当前能力。相同 ID 不同参数拒绝。
4. cancel 先持久化 cancelling，再只补偿本操作改变的成员 kind/model，保留其他字段/成员；证明成功后写 compensated/cancelled。网关故障不阻止本地取消补偿；Cell 结果不明仍保留 blocker。finalized 不能 cancel。
5. status 只读，不启动网关或 Agent，不写 checkpoint。当前绑定、指定操作的历史回执、Cell 观测与运行观测分开呈现；未知不折算成空、失败或成功。
6. 传输断连不取消已接受的 durable configure。客户端保留 operationId，先回读，再由用户显式续办同一操作或取消；不生成新 ID 盲重发。关闭对话框也不是 durable cancel。
7. 保留 10,000 默认操作容量、已有 ID 在满额时仍可重放/终结、agent 级 cleanupPending、同名新 incarnation 不受旧 purge 影响。stop 不删除绑定。

### 3.3 启动与恢复

启动入口由 Agent Runtime 读取最终绑定及 Cell 意图，检查没有 pending/cleanup，取得 Provider Port 的本机网关就绪结果，再交 Harness Runtime。绑定在外部检查后改变须重新拒绝或核验，不能把旧准备结果配给新 revision。新的启动只读最终绑定，不接受临时 provider/模型覆盖来绕过配置流程。

配置成功不启动 Agent、不发模型推理；网关就绪也不等于厂商回复成功。只有实际 start 回执和运行观测才能显示运行状态；聊天成功另有真实回复证据。worker 只取得网关地址、模型 ID 与占位符；实际文件/env 写法限于 Harness Adapter，每个 Agent 独立，不改用户全局 harness 配置。

会话恢复的**模型一致性**只比较绑定的模型 ID（#97 第 12 条），不比较 Magpie 账号、物理模型、Key 或分组成员。`bindingRef/bindingRevision` 继续防止启动请求用陈旧配置，但不把 revision 变化本身当作模型 ID 改变。harness 自身会话格式、单 writer、receipt、stop/dispose 释放和失败留占用仍由 Harness Runtime 检查。

分组切换实际模型后的 thinking/会话兼容性必须实测；失败按中性 runtime 错误报告，不偷偷改回固定厂商或旧凭据。没有支持能力时明确拒绝对应组合，不回退到 ambient credentials 或原生登录材料。

### 3.4 不自动迁移旧认证状态

新配置使用新的封闭格式版本；具体 schema/envelope 版本号在 S1 的存储契约评审中一并确定，旧 reader 必须拒绝新形状。未知格式不能降级解析。

不读取、转换、复制、删除旧 Key 或登录文件，不提供 native/connection 的认证兼容分支。旧绑定不能靠去掉认证字段自动成为新绑定。旧环境的人工处置与 [产品改名的全新 home 方案](product-rename-mobe-2026-12-03.md) 对齐：用户在新的安装/home 中重新配置 Magpie 和模型，旧 home 留存。该发布切换是依赖，不是假定已执行。

S1 在隔离新 home 验证目标格式；若产品改名切换尚未完成，不把此树部署到旧生产 home。存储格式切换、人工操作指南及失败拒绝必须在 S1 定稿，不能留到 GUI 完成后，也不能用清空整个 desired-state 库规避旧状态。

## 4. Daemon Request、IPC、HTTP 和 CLI

| 入口 | 目标改动 | 不承担的职责 |
|---|---|---|
| `agent.model.configure` | 保留 name/member/operationId 与两类 expected revision；configuration 改为 harness/mode/model；派生摘要，经 Runtime 提交 | 不录入 Key、不测试推理、不启动 Agent |
| `agent.model.status` | 保留绑定、操作、Cell 观测；提供中性配置/能力状态，查询失败可识别为 unknown | 不自动续办/取消，不把 not-verified 当 running |
| `agent.model.cancel` | 保留同操作的 durable 取消及补偿，不依赖凭据和网关可达性 | 不停止进程、不删除 Agent |
| `agent.create` | 显式 harness + model 配置路径；创建身份后通过同一 Runtime 协调绑定；没有完整绑定则返回可恢复的部分结果 | 不自动启动、不 seed 默认 Key/Auth |
| `agent.start/stop` | start 消费最终绑定并保留 cwd/approve 信任；stop 复用 owned 生命周期能力 | 不建立另一套 provider 控制器 |
| `user.provider.login/logout/list` | #97 线定义账号管理、登录进度和无秘密列表；本线 GUI 消费公开契约 | 本线不重新实现 provider 管理或服务授权 |

`agent.create` 的身份写入与配置不是一个原子事务。配置失败时保留已创建的 agentId 与 model operationId，明确配置未完成；GUI 回到该 Agent 续办，不重复创建、不自动销毁。创建请求本身结果未知时沿用既有确认/回读语义，不能把同名记录未经 incarnation 核对当作本次创建成功。

接口形状与错误映射在 S2 同一 PR 原子更新：MethodSpec、IPC registry、HTTP 投影、OpenAPI、GeneratedClient、Contract Mock、CLI/方法清单和例子。每项语义只有一个 daemon 实现；不新建 GUI HTTP 路由或 IPC wire 协议。

保留 MODEL_CONFIGURATION_INVALID/CONFLICT/INCOMPLETE、MODEL_OPERATION_CAPACITY_EXCEEDED 等中性词汇；去掉 invalid-connection 等旧认证专属 reason，增加目标配置的封闭分类。网关不可达、模型不存在、harness/mode 不支持、模型调用失败分别报告，原始上游正文不进入公开 error.data。最终 code、phase、reason、HTTP status 与 `harness` 可选字段须由 S2 的 schema 和负例锁定，不能各端各造。

CLI 保留 `agent model configure/status/cancel`；删除 `--connection` 与 `--config-revision`，不再接受 native Auth 选项。provider 命令族与登录交互由 #97 线交付。文中现存 `hyprial` 命令/包路径仅用于定位基线，实施时跟随产品改名提交统一命名，不保留旧命令别名。

## 5. GUI 用户旅程

界面沿用 [共享入口](../../gui/docs/shared-ui-entry.zh-CN.md) 与 [单套 GUI 规则](../../gui/docs/ui-development-standard.zh-CN.md)：正式 Web、预览与原生壳共用根 `gui/` 的页面、字段和状态组件。新契约的模拟应答来自 Contract Mock/OpenAPI 示例；启动预览只有确实支持模型方法时才暴露对应能力，防止重现 #86 的能力误判。

| 旅程 | 用户操作及界面结果 | 后端事实 / 必测失败 |
|---|---|---|
| provider 准备 | 在连接页进入 #97 提供的 provider 管理；账号/登录状态与模型绑定分开 | 删除旧 Key/地址保存、文件导入、按 agent 授权和旧 test-auth/provider-test 控件；非模型秘密和平台接入不受影响 |
| 创建 | 选择 harness，手填模型 ID，提交后展示已创建与配置结果 | 不自动启动；模型不存在、网关不可达、部分创建分别可恢复；不悄悄选默认模型 |
| 配置 | 打开 Agent 模型设置，读取当前绑定与 revision，保存新意图 | 保存与运行状态分开；并发冲突回读，不覆盖他人变化；运行中配置沿用生命周期协调，不直接重启进程 |
| 未知结果 | 保留操作标识，刷新状态；可显式“继续配置”或“取消配置” | 页面重载后从 daemon 恢复，不依靠浏览器保存秘密或第二份 durable 状态；取消未知仍显示待确认 |
| 启动 | 用户单独点击启动，提供既有 cwd/approve | 信任校验未绕过；缺绑定/pending/cleanup/模型不可用均拒绝；不能因配置保存成功伪造 running |
| 聊天与停止 | 真实运行后发消息，直接核对 Agent 回复气泡，再点击停止并回读 | start accepted、running、首条真实回复和 stop 完成分别举证；观测未知不显示虚构成功 |

不保留旧“测试 Auth”方法作为新链路依赖。若 #97 的管理契约提供显式模型测试，GUI 可消费它并明确测试范围；未提供则不另外复活 provider-test。目录存在/账号已登录不能标成“模型测试通过”。

优先复用 `features/agents`、`features/connections`、`ContactsPage` 和 onboarding 的共享组件，跨 feature 只经 index 公共面。provider 管理后端未交付时，设计、组件和 Contract Mock 验证可继续，真实能力记 BLOCKED；不能让 mock 成功代替正式能力。

## 6. 外部依赖与可独立推进项

下表列出消费需求和验收边界；实施先后及承接以第 10 节的最新协调为准。设计已合入、主会话已有准备计划与代码已交付分别记录，不能混用。

| 依赖 | 需要的可审查交付 | 未到位时的边界 |
|---|---|---|
| #97 Provider Port | 模型 ID 存在性查询；就绪检查/服务启动结果；只含网关地址与占位符的执行配置；中性错误；固定版本实测 | S1 可用端口假实现测试状态机；真实启动及 S2 组合验收 BLOCKED |
| #97 provider 管理 | user.provider 三方法的封闭 schema、准入、登录进度/账号列表、取消/失败语义及生成例子 | S3 可先完成 Agent 页面；连接页真实旅程等该契约，不能自己直连 Magpie |
| #97 服务授权适配 | 授权方网关 Key 管理、接收方登记、撤销/到期删除的真实证据 | 只把得到的模型 ID 当目录输入；不在绑定复制 grant/Key；单机手动配置验收不等于跨主机授权验收 |
| #142 架构迁移 | Runtime/ports/app 最小骨架与边界检查；Agent/Cell 公开协调接口 | 固定目标提交后落位；不复制旧私有导入或把目录计划声称为已迁移 |
| #142 GUI host 问题 Q2 | 现有进程内 request_http 与 M1 的最终边界裁决 | 本线不改 host 进程模型；如实施触及该入口，先取得该线已批准的接缝 |
| 产品改名 | 新 home、命令/包/契约命名及人工全新安装流程 | 不写本线迁移代码，不部署到旧 home；重新固定实施基线 |

Provider Port 的具体 Python 名称由 #97/#142 的端口 PR 定义，本表是消费需求，不冒充已经存在的接口。上游仍需实测的分组 thinking、Codex Responses 回退、服务启动形态等沿用 #97 的待核实项；本线在对应 harness 验收时引用固定证据，不据设计文字判 PASS。Windows 模型执行按 #97 的范围明确不可用，不实现替代 Magpie 服务。

## 7. 切片、合并顺序与关闭条件

每片从当时固定 dev 建短分支；若依赖尚未合入，可堆叠在明确的前置 head 上，只审增量，前置合入后重新基于 dev 验证。每片少于 50 文件（包括生成物/测试）；超额先修订本表，不把缺失生成物留给下一片。

S1 只交可独立测试的新格式与端口实现，不切换现行公开配置入口；S2 在契约、组合根与 CLI 齐备的同一片切换。切换后只走新路径，不保留旧认证回退。若源码核对表明这种隔离无法成立，先重划 S1/S2 的原子切换边界，不能合入一个对外半切换的提交。

| 顺序 | 计划 PR / 范围 | 合入前置 | 核心验收 | 当前状态 |
|---|---|---|---|---|
| S1 | daemon Agent Runtime：无凭据绑定格式、存储和恢复、Cell 协调端口、销毁与启动准入 | 设计对齐；主会话第 7 步后模型绑定工作的承接边界；所需最小骨架/Provider Port；人工格式切换方案 | CAS/回执/取消/并发销毁红绿；未知格式拒绝；不读旧凭据；架构负例 | 待分工对齐与固定交付：主会话已有实施准备计划，见第 10 节；预计 20–40 文件 |
| S2 | daemon request + CLI：三 model 方法、显式 create/start/stop、公共 schema/errors/例子/生成物/命令清单 | S1；#97 adapter 的实际装配及对应 Harness Port | 真实 IPC→同 handler 与 HTTP 对等；A8；部分创建恢复；CLI 只包装；真实隔离启动 | BLOCKED：前置未齐；预计 30–49 文件 |
| S3 | GUI：模型配置/恢复/启动；连接页改接 provider 管理；首启与预览能力修正 | S2；#97 provider 管理公开契约 | 完整用户旅程、共享页面/能力差异、真实浏览器与错误矩阵 | BLOCKED：前置未齐；预计 25–45 文件 |
| 收口 | 旧 PR 处置及本设计台账；#71 单独在新方案确定后关闭 | S1–S3 合入或明确替代；实际发布依赖完成 | merge SHA、剩余缺口、人工指南和真实验收逐项对照 | 待实施；不要求 #71 等到全部实现完成 |

若 S2 的三 harness 接入或生成物超额，先在本表拆成独立可验证的片，不用“全部 UI 已完成”掩盖未接线的 harness。文件预算是计划，不是已统计 diff。

设计评审通过只关闭设计疑问，不能替代任何实现评审。每片固定 head/base/tree 和依赖提交，开发自测后由 cc-gui-orgs 独立评审；WIP/Draft、本地检查、CI、真实验收及合并分别记录。CI 状态从该片当前 SHA 读取，不能沿用 11 月“CI 不可用”或别片成功；合并由负责人/指定验收方执行，开发位不自行合并。

旧 #84/#85/#86 现在保持冻结。替代设计经评审后在旧 PR 标明对应切片；实际替代合入或负责人明确关闭处置后才关闭旧 PR，不为恢复旧堆叠去解冲突。[#71 的负责人处置留言](https://github.com/Hyprial/mobe/pull/71#issuecomment-7378726028) 明确其在新方案确定后关闭，不要求等到 S1–S3 全部实现。关闭时链接本设计、已合入的 #129/#130/#131 与旧证据，必要的现行操作指南随对应实现维护；后续替代提交和验收由本设计继续记录。本轮只修正文档口径，不执行关闭或合并。

## 8. 验收矩阵与本轮证据

| 层次 | 必须取得的证据 |
|---|---|
| 状态与授权 | owned/incarnation/member 准入；同 ID 同/异摘要；满额；Cell CAS 并发；取消与重启恢复；无 binding 销毁及同名重建；权限拒绝发生在 provider 调用前 |
| 传输与契约 | MethodSpec/IPC/HTTP 同一语义；schema 拒旧认证字段；A8 扫描及负例；生成 client/mock 与清单一致；HTTP 状态与 data 分类完整 |
| Runtime | 网关缺失/拒绝/目录变动；真实 harness 启动、单 writer、stop/信号释放；同 model ID 恢复、不同 ID 拒绝；group 后端变化；环境诱饵不会成为凭据来源 |
| GUI | 创建→配置→刷新→显式启动→真实回复气泡→停止；部分创建、并发冲突、断连、取消未知；preview/live 同组件；键盘/窄屏；无能力不伪造可调用方法 |
| 外部集成 | macOS/Linux 真实 Magpie 与声明支持的 harness/mode 矩阵；真实 provider 登录和调用；服务授权撤销单独标记；Windows 明确拒绝而非假通过 |
| 版本与发布 | 精确依赖/head/tree；新 home 人工安装演练；全量/焦点/CI 的原始结果和失败 ID；旧证据不跨 tree 自动复用 |

真实测试必须隔离 home、IPC、端口与 Magpie 的 `XDG_CONFIG_HOME`、`MAGPIE_ADDR`、`MAGPIE_NO_ACCOUNTS=1`，不使用日常生产配置。实际账号用凭据测试另列授权与脱敏；成功和失败截图、日志均遮蔽 Key/Authorization。浏览器通过点击/填写完成旅程，不能用 URL 跳转或接口脚本替代操作证据。

本轮只核对固定源码、已合入设计与前序 PR 处置，并提交本设计和索引。产品实现、真实 Magpie/浏览器旅程及替代实现 CI 均为 **NOT_RUN/UNKNOWN**。文档检查的命令和实测结果记录在本 PR 正文，后续每片在此表补实际 PR、提交与结论，不提交重复全量日志。

## 9. 独立设计评审与实施前检查

cc-gui-orgs 于 2026-12-03 15:59 UTC 对 `d3c541a3568e4c6a950ac9c4cf649ae4d8cc2299`（tree `8d9baec19dbcab34c2cf7a6db5d3d93bffcf0a58`，base 见页首，2 文件）给出设计 **PASS，无 P1**。其独立核对为 clean、文件范围、diff-check、设计内 24 处相对链接及所引用基线源码；开发位报告的 85 链接/172 策略测试/结构与模块门不是评审位的独立复跑结论。本节只把评审意见纳入执行检查，不把该固定对象的 PASS 扩大到以后提交的设计或实现。

该固定初稿的 GitHub [pr-hygiene 47144872065](https://github.com/Hyprial/mobe/actions/runs/47144872065) 与 [gate 47144871969](https://github.com/Hyprial/mobe/actions/runs/47144871969) 均已完成 SUCCESS。它们是文档 PR 的选定检查，不是产品全量、Magpie 或浏览器验证。此后提交仍按自己的 SHA 记录 CI。

| 评审检查项 | 完成时点与可核验材料 | 状态 |
|---|---|---|
| S2 文件预算接近 50 | 开工及提交前按产品/测试/契约/生成物/文档列文件清单和合计；OpenAPI/client/mock/CLI 超额则先拆片，保留原子切换 | 待 S2 |
| 部分创建的公开结果 | S2 固定 agentId、operationId、配置状态的封闭 schema；给出 GUI 续办例子、失败与结果未知负例 | 待 S2，S3 消费 |
| 旧 home 与旧格式拒绝 | S1/S2 的 preflight、操作员指南和负例必须覆盖；改名/新 home 切换前不向旧 home 部署 S2 | 待 S1/S2 |
| group 实际后端变化 | S2/S3 验证 thinking 与会话兼容；#97 未交付或未实测时记 BLOCKED | 待 S2/S3 |
| S1/S3 文件预算 | 同样列完整文件清单，包含生成物；每片 <50，不能只统计源码 | 待 S1/S3 |
| 错误与 A8 | S2 固定 code/phase/reason/HTTP status/harness 字段及负例；不留到 GUI 片补定 | 待 S2 |

上述检查是实施验收焦点，不要求设计阶段虚构代码文件计数或运行证据。S1–S3 的依赖和分工按第 6、7、10 节对齐；#154 保持 WIP/Draft，旧 PR 本轮不改代码或状态。

## 10. 主会话合入窗口与实施衔接（2026-12-04）

以 [Allen 在 #154 的合入窗口留言](https://github.com/Hyprial/mobe/pull/154#issuecomment-7385839374) 为最新安排，覆盖此前仅从设计 PR 元数据和协作者记录得出的“实施未排期”状态：

- 改名计划在 org join 修复 #155 合入后、最晚 2026-12-04 03:00 +08 冻结 dev 合入。变更包括 `src/hyprial` → `src/mobe`、`HYPRIAL_*` → `MOBE_*`；本线仍处设计对齐阶段，不为赶窗口跳过评审或提前合并。
- 未赶上窗口的分支在改名合入后，按该留言于本分支执行 `scripts/rename/` 的幂等脚本，再合并 dev。后续模块搬迁用 AST 工具及 manifest 重放；使用届时实际交付的工具和固定提交，保留本线增量并重新验证链接、路径与检查。
- 模块迁移顺序更新为 **0 → 6 → 7 → 1–5 → 8–9**；cells/user/org 在第 5 步进入 `core/domain/cells`。此顺序用于本线对齐，不沿用旧顺序推导相互等待。
- 主会话计划在第 7 步后于 `core/runtime/agent` 与 `core/edge/adapters/provider` 实现模型绑定；#154 按此对照，冲突以 #97、#135 为准。

主会话的模型绑定计划与本表 S1/S2 有交集，需在本 PR 明确其交付范围、可消费的端口和本线承接片，再更新切片/文件预算。确认前不由本线建立第二份绑定实现；已提出的存储恢复、契约及 GUI 验收要求继续作为对齐清单。GUI 与公共方法的承接随实际边界确定，不能把“准备计划”记录为实现已完成。

本轮只更新设计。改名、AST 搬迁和模型绑定代码的实际合入 SHA/运行结果尚未在本线核实；取得后再更新基线。此前 d3c541a 的设计 PASS 和 cba12ce 的 CI 结果保留原范围，本次新修订另行验证，不自动继承。
