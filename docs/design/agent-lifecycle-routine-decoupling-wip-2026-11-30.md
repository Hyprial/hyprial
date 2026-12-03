# Agent 生命周期与 routine 解耦

[设计 PR #127](https://github.com/Hyprial/mobe/pull/127) 持续追踪本线。开发由 `codex-routine-detach` 承担，独立审核由 `cc-routine-detach-review` 承担。设计和验收条件随本 PR 版本化。实施依赖、开工条件和收口流程见[实施台账](routine-detach/implementation-tracker.md)。

2026-11-29/30 的现场与对应代码位置保存在 §1、§2 和 §7。以下历史行号和运行读数仅对应当时的版本。§3 起记录 2026-12-04 按架构留言和 Owner 讨论修订的目标行为。[11 月 30 日原稿](https://github.com/Hyprial/mobe/blob/71a9e86cf47c0177d6d3756b2e94ae168a6c4af3/docs/design/agent-lifecycle-routine-decoupling-wip-2026-11-30.md)

## 1. 现象

### 1.1 默认 `agent-home-setup` 会长期空转

本机 agent `ctyuntest` 的 `agent-home-setup-abaec2f110f051c4`：

- 2026-11-23 09:24 由产品在新建 agent 时创建，15m 调度；
- 存储 YAML 仍是旧模板（“pin 了你的那个 adapter”，pin 已退役）；
- `workflow_graphs` 有 4 张 `failed`，reason `pac:node-failed:work`；
- routine `outcomes` 为 5 个 `escalated`；
- `routine_cycles` 留下 `pending_status=1` 的 stale cycle；
- 此后每 15 分钟的 `routine_schedule_events` 都是 `skipped / cycle-busy`，持续数小时；
- 2026-11-29 用用户上下文 `routine pause` 后 `enabled=false`、`inFlight=[]`，但 stale cycle 仍在；
  公开 CLI 没有清理它的命令。

这说明默认 routine 不是“建完就退场”的一次性 onboarding，而是一个会永久留在 agent 上的
15m 调度配置；一旦 agent 没有完成、离线、或被废弃，它会反复派单/升级，最后卡在 cycle。

### 1.2 业务 routine 的 in-flight 轮询会打满日志/CPU

`codex-daemon-request-daily` 和 `codex-gui-orgs-review` 的 PAC 图卡在 `running` 时：

- routine 每 4–8 秒轮询 `pac.status`；
- 完成事件到达时 effect 已经被消费，日志反复记
  `routine.pac.effect_missing_reclaimed state=running reclaimed=false reason=non-terminal`；
- `routine pause` 只停新 cycle，不停止 in-flight，也不清理 cycle；
- 最后只能先 cancel 图，再 pause；图由 agent 创建时，`workflow cancel` 还受
  `WORKFLOW_NOT_OWNER` 限制。

### 1.3 直接 `ensure-home` 可以独立完成

2026-11-30 对 `codex-swm`、`codex-daemon-request`、`codex-gui-orgs-review`、
`codex-nightly` 执行 `hyprial agent ensure-home <name> --json`，均返回
`home.status=ready`、`provisioned=1`、`failed=0`。说明 home provisioning 本身不需要
agent turn，也不需要默认 routine。

（同日这四个席位的 `agent start` 还遇到 runtime-context 的 home access 等待超时；
那是 home access/大 home 排队问题，见 §6，不改变本结论。）

## 2. 现状与耦合

### 2.1 新建 agent 的默认 routine 是硬耦合

- `daemon/impl/application/actors/agents_admin/registry_ops.py:410`：
  `agent.create` 新建记录后调用 `_finish_resident_agent_creation(agent)`。
- `daemon/impl/application/actors/agents_registry.py:599`：
  managed launch（`agent start` 新建）也调用同一方法；`wf-` PAC worker 跳过。
- `daemon/impl/application/actors/routines.py:267-312`：
  生成 `agent-home-setup-<sha256(actor)[:16]>`，渲染
  `biz/impl/routine/templates/agent-home-setup.yaml`，15m、dispatch，
  任务要求 agent：绑定 adapter route → 完成 home → 用 `routine add/set` 替换默认 routine。
- `routines.py:291-294`：这个注册函数还兼职调用 `cell_runtime(self)` 组合 cell runtime；
  `agent.create` 的 cell 注册目前依赖“默认 routine 注册”这个副作用。
- `routines.py:340-378` + 测试
  `tests/identity/agents/registry/entity/test_routines.py::test_agent_create_rolls_back_when_default_routine_registration_fails`：
  默认 routine 注册失败会让 **agent creation 回滚**。routine 因此成了 agent 生命周期的硬依赖，
  与“routine 不是核心功能/核心依赖”的设计目标冲突。
- `ROUTINE_LAST_BINDING`（`biz/impl/routine/execution/registry/core.py:253/315`）：
  agent 的最后一个 routine 不能直接删除；默认 routine 就是最后一个时，只能先 add 占位或
  `routine set`，进一步固化“每个 agent 必须有一个 routine”的印象。

### 2.2 `agent.attach` 与用户设想不完全一样

- `hyprial agent attach` 走 `agent.attach` → `composition/cells/attach.py` 的 `attach_agent`，
  用 `app.agents.create` 创建 **external custody** agent，写 cell 成员；
  **不会创建默认 routine，也不会走 daemon home**。
- 因此“每个 agent 被创建或 attach 都会跑 routine”只对 `agent.create` / 新 managed launch
  成立；attach 的 external agent 不跑 routine。这个差异应在实现中保留：
  external agent 没有 daemon 管理的 home，不能自动 `ensure-home`。

### 2.3 当前 cell 模型

- agent cell 由 identity 的 agent id 派生；`cells/runtime/agents.py` 的 spec 是
  **一个 harness 成员**（external 是 custody 参数，detach 时无成员）。
- adapter 是 cell 成员（`role: adapter`），不是 routine；adapter 绑定/route 是
  cell/thread 配置，可选。`agent.cell.get/update` 是当前编辑面
  （`daemon/impl/request_catalog/agent/cell/`、`application/actors/cell_admin/service.py`）。
- `cell_runtime(app)` 是懒组合、**never raises**（`composition/cells/wiring.py:264`）；
  组合后 `attach_agent_cells` 会把现有 agent 注册为 cell
  （`composition/cells/agents.py`），OrgFS 不可用时只留 dirty，不阻塞 agent 创建/消息。
- `agent.attach` 的外部 harness 已经按 cell 模型工作；它的 cell 成员/ custody 由 record
   reconcile，不需要 routine。

### 2.4 cycle 的缺陷点

- `biz/impl/routine/execution/registry/events.py:76` `_poll_in_flight`：
  已经有 cycle 时直接 return，stale cycle 没有自愈入口。
- `events.py:301` `_status_completed`：
  非终态 `state=running` 不记录 outcome、不删除 in-flight、不关闭 cycle；
  下一次 timer 再发 `pac.status`，形成 4–8 秒轮询。
- `registry/core.py:564-565`：`not row.enabled` 仍调用 `_poll_in_flight`；
  `events.py:613-623` `_valid_completion` 对 `pac.status` 在 disabled 时仍放行。
- `registry/core.py:487-497` `_pause`：只 `enabled=False` + `clear_work_for`，
  不清理 `routine_cycles` / `in_flight`。
- `core.py:560-580` 自己已经记录了 cycle-busy 的版本 fence 风险：
  跳过 slot 时不能 bump version，否则会 orphan cycle；但当前没有超时回收。
- `events.py:235-300`：`effect_missing_reclaimed` 对非终态每次轮询都 warn，没有去重/退避。

## 3. 普通 agent 的创建和启动

普通 managed agent 可在零条 routine 的情况下创建、启动、收发消息。routine 属于 PAC，由用户显式配置。daemon 在创建和启动路径内准备受管 home。公开契约将撤下 `agent.ensure-home` 和 `agent.runtime-context`。外部调用者的替代路径及验收在 RD06/RD07 完成。本线与 #60/#70 协调旧 PTY 和 legacy home 修复，与 #147 协调 PAC 通知。见 [Allen 对 #127 的意见](https://github.com/Hyprial/mobe/pull/127#issuecomment-7378725065)、[架构边界](architecture-boundaries-2026-12-03.md)和[目标模块结构](module-structure-target-2026-12-03.md)。

| 调用 | 可观察结果 |
| --- | --- |
| 普通 IPC 新建 | 沿用 registry 内部准备 home 的路径，成功时受管 home 已就绪。显式触发 Cell 登记，OrgFS 暂不可用时保留恢复登记的能力。persona route 按既有规则声明。 |
| 新 managed launch、已有 agent 再启动 | 启动前通过 daemon 内部能力幂等准备或验证 home。启动期延用 registrar 的登记时机。相同身份复用；验证失败时保留已有 agent 并返回可诊断错误。 |
| 新建失败或中断 | 区分内部创建记录与正式可见身份。按 registry 的代次和回执处理补偿、重放；客户端等待超时后先核实同一操作的结果。新建成功以 registry 已提交且 home 就绪为准。 |
| external attach | Cell 按外部 custody 登记 harness 成员。外部执行环境自行管理 home。adapter 是可选的 Cell 成员，其绑定由 operator 或 agent 显式配置。 |

旧 home 的 teleport 源端预检与 readiness 检查保持只读。缺少受管 home 时告知用户通过受支持的受管启动入口准备同一 agent，再运行原检查。预检在准备传输或停机之前返回现有错误。Claude 受管启动、交互和旧 PTY 在 daemon 内取得启动所需的上下文。RD06 先从真实入口验证替代路径，RD07 同步退役契约、帮助、运维指引与 skill。

普通创建和启动应摆脱 routine 服务的可用性、注册等待、失败补偿以及 `routineWarning`。已接纳的旧注册效果、迟到回执和升级重启要有单独兼容测试，避免误删已经存在的身份。取消最后一条绑定限制时维持 routine 自有 actor 与借用 actor 各自的回收规则。列表保留 `agentsWithoutRoutine` 的兼容形状，解释为信息字段。公开字段、示例、GUI 生成类型与 CLI 提示随行为同片更新。

## 4. PAC 调度、暂停和恢复

Owner 于 2026-12-04 确认：用户暂停 routine 后立即停止新派单；暂停前已接纳的工作可继续执行、提交结果，到原定截止时间按既有超时规则处理。暂停自身不取消 PAC 图。例：一张图已开始执行，用户暂停后错过两个调度时段，在途节点仍可按原 request ID 提交；两个错过的时段均不应补发。

- 保存能关联 routine、原请求与图的在途记录，区分暂停之前已接纳的派发与暂停之后的时段。迟到完成可核对身份和代次后结算一次。暂停、恢复及重启与完成并发时都要验证。
- 以 PAC 图终态、明确缺失或原 deadline 的权威处置为依据。running 时按有上限的退避复查，优先使用已有完成通知；effect 已消费只记录一次诊断。暂停不再以原 4–8 秒频率轮询。
- agent 离线或会话被取代时，若 PAC 图仍在运行，则保留原请求和图归属，按有界退避复查。原期限内出现有效完成回执时按原请求结算一次。等待期间不因离线取消图或升级。达到原 deadline 后按既有权限处理超时，最多升级一次；已经结算或超时的结果在重放时维持原终态。重启不得再次告警、结算或升级。确认没有真实在途工作的 stale cycle 才可有界回收。
- 通知仍走 PAC 与 Messaging 的公开边界。UC07 提供内部收件能力，UC10 准备稳定 uid 的目标生成并验证既有投递，UC11 同版切换生产方和接收方。本线触及默认 `escalate_to` 生产者时与 User Cell 对齐，在他们的切换之前继续验证既有显式业务 routine 通知。[User Cell 实施计划](https://github.com/Hyprial/mobe/pull/147#issuecomment-7384153119)

## 5. 存量与验收

11 月 30 日观测到 9 条默认 routine，此数只用于说明当时现场。旧模板允许用 `routine set` 原地换成业务任务，其确定性名称会保留。RD01 在隔离样本上先做只读盘点，记录 actor、模板版本与实际任务内容、在途图和可核验来源。RD02 停止自动创建，RD03 解除最后一条限制。两步都保留原有调度配置，存量启用项仍按原计划运行。RD08 重新盘点隔离副本，在配置或在途状态发生变化时重新分类，再演练备份、停用与恢复。同名但来源不明的条目标记待核，用户改写项和在途结果未知的配置保留。记录操作前后的可复核结果。生产处置需要对应实例的单独授权。

每个切片在[实施台账](routine-detach/implementation-tracker.md)给出入口和结果。行为变更先红后绿；原状样本记录基线。最终在隔离 daemon 实测创建、home 就绪、Cell 注册、消息可达、显式 routine 的暂停和原任务结算。验证使用独立 home、端口和临时数据。实机未测项按 UNKNOWN/BLOCKED 记载。

## 6. 决策来历

| 议题 | 本版依据 |
| --- | --- |
| 创建是否等待 home、失败时身份如何处理 | §3 沿用 [P02 的创建基线](https://github.com/Hyprial/mobe/pull/60)和既有 registry 提交边界。11 月超过 70 秒的是启动时访问大 home。首次创建如需新的异步完成协议，另行评审。 |
| 零条 routine、列表字段 | 11 月草案 §3.2 已建议兼容保留列表。此次验证无 routine 时的正常操作。 |
| 暂停、图归属和超时 | 以 §4 的 Owner 决定为准，超时处置遵守 PAC 创建者权限。 |
| 存量清理 | §5 采用显式、可审计、可回退的处理；本计划的验收在隔离副本完成。 |

## 7. 证据索引（基线 3e9b4adf7f）

- `src/hyprial/daemon/impl/application/actors/routines.py:267-312,340-378`
- `src/hyprial/daemon/impl/application/actors/agents_admin/registry_ops.py:410,552-570`
- `src/hyprial/daemon/impl/application/actors/agents_registry.py:599`
- `src/hyprial/biz/impl/routine/templates/agent-home-setup.yaml`
- `src/hyprial/biz/impl/routine/execution/registry/core.py:253,315,487-497,560-580`
- `src/hyprial/biz/impl/routine/execution/registry/events.py:76,235-300,301-350,613-623`
- `src/hyprial/daemon/impl/composition/cells/wiring.py:264`
- `src/hyprial/daemon/impl/composition/cells/agents.py`（agent cell registrar）
- `src/hyprial/daemon/impl/cells/runtime/agents.py`（agent cell spec / external custody）
- `src/hyprial/daemon/impl/request_catalog/agent/cell/`（`agent.cell.get/update`）
- `src/hyprial/daemon/impl/composition/cells/attach.py`（`agent.attach`，无 routine）
- `tests/identity/agents/registry/entity/test_routines.py`（默认 routine、回滚、last-binding）
- `tests/daemon/application/routines/test_default_routine_template.py`（cell 组合副作用）
- 2026-11-29/30 现场：`ctyuntest` 的 4 failed graphs、5 escalated、stale cycle；
  两条业务 routine 的 `effect_missing_reclaimed` 4–8s 轮询。

验收进度以 #127 的实施台账及对应子 PR 的证据为准。
