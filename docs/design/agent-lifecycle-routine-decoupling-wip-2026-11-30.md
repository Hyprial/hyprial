# Agent 生命周期与 routine 解耦（WIP）

- 状态：WIP / 仅现象与 proposal，不改产品代码、不改 `contract/`
- 基线：GitHub `Hyprial/hyprial` dev `d1209dda`（2026-11-29）；Forgejo 旧基线 `3e9b4adf7f`
- 日期：2026-11-30
- 结论：**routine 是配置，不是机制**。默认 `agent-home-setup` 不应由 agent 生命周期创建；
  agent 创建/启动应直接走 `agent.ensure-home`，cell runtime 组合应显式化；
  routine 只保留给用户显式配置的调度任务，同时修复 cycle 自愈与 pause 语义。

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

## 3. Proposal

### 3.1 agent 生命周期：直接 ensure-home，不再创建默认 routine

对 `agent.create` 和 **新建** managed `agent.start`：

1. 创建 agent identity；
2. 对 daemon-managed、非 external custody 的 agent 调用 `agent.ensure-home`（幂等）；
3. 在 IPC `agent.create` 路径显式调用 `cell_runtime(self)`，保留当前
   “创建即注册 cell”的行为；`cell_runtime` 本身 never raises，失败只留 dirty；
4. `_declare_persona_route` 等现有步骤不变；
5. **不创建任何默认 routine，不返回 `routineWarning`**。

对已有 agent 的 `agent.start`：启动前调用一次 `agent.ensure-home`（幂等）；
`agent ensure-home --all-legacy` 继续作为存量迁移/修复入口。

`agent.attach` 保持不变：external custody，不调用 ensure-home，不创建 routine，
cell 成员由 attach/registrar 维护。

失败语义建议：

- `ensure-home` 失败返回类型化错误，agent identity 保留，允许再次 `agent ensure-home`；
- 不因 routine 服务不可用而回滚 agent creation（删除当前的
  `AGENT_DEFAULT_ROUTINE_FAILED` 回滚路径）；
- 是否让 `agent.create` 同步等待 home ready，还是返回“home provisioning”状态，
  是 §6 的待决问题；无论哪种，都不再引入 routine。

### 3.2 routine 只作为可选配置

- routine 仅由用户显式 `routine add` 创建；zero routine 是正常状态；
- `ROUTINE_LAST_BINDING` 删除或放宽，允许删最后一个 routine；
- `agent.list.agentsWithoutRoutine` 保留兼容但改为 informational / 未来 deprecated，
  不再表示“不健康”；GUI 目前只有生成类型和测试引用，没有功能依赖（见 `gui/src/client/generated/types.ts:394`）；
- 现有 9 个 `agent-home-setup-*` 做一次性清理：备份后删除/停用，不能继续自动创建；
  `ctyuntest` 的 stale cycle 在 cycle 修复或迁移中清除；
- adapter route/绑定不属于 routine：它是 cell 成员/thread 配置，按需由 operator/agent 显式设置。

### 3.3 cycle 引擎修复（routine 保留时也必须修）

1. **cycle watchdog**：cycle 超过 deadline（建议由 routine 的 `on_task_timeout` + 一个
   poll/完成宽限期推导）仍未完成 → 关闭 cycle、清 in-flight、按一次 escalate；
2. **pause 语义**：pause 时清理/放弃当前 cycle 与 in-flight，或进入有上限的 drain；
   paused 后不再为 `pac.status` 续发 effect；
3. **非终态 running**：`_status_completed` 不把 `running` 当完成；记录 `next_check`，
   按指数退避（上限例如 60s）重查；达到 poll 上限或 graph deadline 后 escalate；
4. **effect 丢失**：只有 terminal graph 才 reclaim；非终态或 effect 已消费时，
   每个 cycle 只 warn 一次，记录 `missing_effect` 状态并进入退避，不重复刷日志；
5. **agent 不活跃**：目标 agent offline / `SESSION_SUPERSEDED` 时 fail/escalate，
   不再等 routine 的无限 poll；
6. **图所有权**：routine 作为 graph creator 应能在超时/暂停时 cancel 自己的图，
   不再出现只能让 agent 自己 cancel 的 `WORKFLOW_NOT_OWNER` 死角；
7. **测试**：stale cycle 自愈、pause 清 in-flight、running 退避、effect 丢失只 warn 一次、
   pause 后不轮询、agent offline escalate。

### 3.4 与当前 cell 模型的适配结论

**适配，且比现在更干净**，但有一个必须同时搬走的副作用：

| 项 | 现状 | 解耦后 |
|---|---|---|
| agent cell | identity 派生，`agent.cell.get/update` | 不变 |
| cell runtime 组合 | 藏在默认 routine 注册里（仅 IPC create） | `agent.create` 显式 `cell_runtime(self)`；managed launch 仍由 registrar 在组合时注册 |
| adapter | cell 成员，可选，不是 routine | 不变；不再由默认 routine 教 agent 去 pin/route |
| external agent | `agent.attach` 无 routine、无 daemon home | 不变；ensure-home 跳过 external |
| persona route | `_declare_persona_route` | 不变 |
| org cell | 只消费 agent cell / 成员 | 不变 |
| zero routine | 受 `ROUTINE_LAST_BINDING` 限制 | 允许；`agentsWithoutRoutine` 变 informational |
| routine 服务 | agent creation 的硬依赖，失败回滚 | 可选；不可用时 agent 仍可创建/启动 |

关键点：`cell_runtime(self)` 必须从 `_register_default_agent_routine` 搬到
`agent.create`（或一个共享的 `ensure_agent_runtime`），否则删掉默认 routine 会丢失
“IPC 创建即注册 cell”的行为。`cell_runtime` 的 never-raise 语义使这一步不会反过来
把 cell/OrgFS 故障变成 agent creation 故障。

### 3.5 迁移与兼容

- 现有默认 routine 清理（备份 + 审计；只按系统生成的
  `agent-home-setup-<16hex>` 精确匹配，不动用户自建 routine）；
- 存量 agent 的 home：`agent ensure-home --all-legacy` 或启动时幂等 ensure；
- `agent.create` 的 `routineWarning` 删除/置空是 contract 变更，需同步
  `contract/daemon-request/openapi.json` 与 GUI 生成类型；
- `agentsWithoutRoutine` 语义变更同样需要 contract/UI 口径；
- 先删自动创建，再删 last-binding，最后清理存量 cycle；三步都要有回滚预案。

## 4. 非目标

- 不删除 PAC；PAC 仍是派单/图执行的核心机制；
- 不改消息投递、inbox、cell 模型、adapter 送达；
- 不自动绑定 adapter，也不替用户创建业务 routine；
- 本 WIP 不改代码，不宣称已验证实现。

## 5. 验证计划（实现 PR 使用）

- `agent.create` 在 routine service 不可用时成功，且无默认 routine；
- `agent.create` 后 cell runtime 组合、agent cell 可 lookup；
- `agent.create` 对 managed agent 调用 ensure-home；external attach 不调用；
- `agent.start` 新 agent 无默认 routine；已有 agent 启动前 ensure-home 幂等；
- zero routine 的 agent 可正常 `agent.list`/启动/收发消息；
- `ROUTINE_LAST_BINDING` 删除后最后一个 routine 可移除；
- cycle watchdog/pause/backoff/effect-missing 的单元与集成测试；
- 至少一个真实/隔离的 daemon E2E：创建 agent → home ready → cell 注册 → 消息可达。

## 6. 待决问题

1. `agent.create` 是否同步等待 `ensure-home` 完成？大 P2 home 的 home access 实测可超过
   runtime-context 的 70s 预算；建议 create 返回 home 状态/可重试 receipt，而不是把它
   藏进 15m routine。
2. `ensure-home` 失败时是回滚 agent identity，还是保留 identity 供 `agent ensure-home` 重试？
   倾向后者（identity 可复用，home 可修复），但需产品确认。
3. `agentsWithoutRoutine` 是保留并改语义，还是下个 breaking 版本删除？
4. routine 的 graph 所有权/cancel 语义：由 routine 自动 cancel，还是要求显式 operator 操作？
5. 现有 9 个默认 routine 的迁移由 daemon 启动迁移、`routine remove` 操作，还是手工清理？
   需要决定审计与回滚边界。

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

本文件是 WIP proposal，不是实现承诺；代码/contract 改动需另开 PR 并按仓库门禁验证。
