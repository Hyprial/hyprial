# 目标模块结构与迁移

- 日期：2026-12-03
- 状态：负责人已同意方向，逐条待批；具体实现以源码、契约和测试证据为准
- 前置：[架构边界与依赖规则](architecture-boundaries-2026-12-03.md)（PR #135）
- 范围：`src/mobe/` 的目标包结构、概念到代码的映射、迁移顺序，以及与在途开发线的先后

## 1. 为什么重排

现行结构是 `kernel → identity → daemon → biz → shell` 五个深模块（AGENTS.md「仓库布局纪律」）。它按进程和层次划分，不按领域划分，与架构边界决议的 Domain → Runtime Contract ← Adapter 对不上：

- `daemon/impl` 有 45 个子目录，领域（`cells`、`pac`、`inbox`、`conversations`、`orgfs`）、运行时（`harnesses/runtime`、`cells/runtime`）和具体适配器（`harnesses/claude`、`codex`、`pi`、`agy`，`adapters/lark`）都在里面。五模块门禁只检查跨模块依赖，看不见这些边界。
- Provider 管理（`identity/impl/provider_auth`、`provider_keys`）位于 `identity`，按决议它属于 Provider Adapter 一侧。
- 领域被拆在两个模块：PAC 在 `daemon/impl/pac`，routine 和 workflow 在 `biz`，且 `biz` 依赖 `daemon`。
- 已有反向依赖：`daemon/impl/harnesses` 有 7 个文件 import `daemon/impl/cells`（例如 `harnesses/runtime/ports.py` 引用 `cells.actor.contracts.CellDispatchEnvelope`）；`pac/contracts/workflow.py` import `harnesses.model_provider`。

这是第一次重构时对架构的认识还不清晰留下的。负责人 2026-12-03：按新架构重新考虑模块结构，不在现有结构里强行调整。

## 2. 负责人裁决（2026-12-03）

| # | 裁决 |
|---|---|
| D1 | 以 Cell（即 Virtual Actor）为核心。新增 User Cell。OrgFS 中「组织的共享空间」并入 Org Cell；复制式文档存储作为 Storage Port 后面的实现，所有 Cell 共用。 |
| D2 | 不设 Cell Runtime 层：Cell 的规则与持久化归领域 `cells`，承载（激活、按需运行、迁移）归 Actor Engine。 |
| D3 | Cell 类型不按模块划分：类型是声明（参数 schema、成员种类、可暴露的能力），放在 `cells` 下；类型间真正不同的行为经各自的 Port。 |
| D4 | 服务授权是 Cell 的一种能力，归领域 `cells`；端口暴露、转发和连接归边缘 `services`。 |
| D5 | 三圈结构：`domain`（cells、pac、messaging）、`runtime`（agent、harness、ports）、`edge`（api、adapters、services）。 |
| D6 | 交互端（CLI、GUI host）放在顶层，只依赖共享底座和 Daemon Request 契约；其余收为 `core`，以后可以把交互端迁出成独立包。 |
| D7 | 包名用 `core`，包内不再保留 `daemon` 这个词；daemon 只指运行 `core/app` 的进程（原 Q4）。 |

## 3. 目标结构

```text
src/mobe/
  kernel/              两侧共用的底座：原语、本机 IPC、配置、日志、平台层（manysys）、
                       密码学原语、MethodSpec 与契约类型
  core/                daemon 侧全部；将来可独立成包
    engine/              Actor Engine：Virtual Actor 承载、激活、mailbox、监督、迁移
    domain/
      cells/             通用 cell 机制、持久化（经 Storage Port）、能力（含服务授权）
        kinds/           各类型的声明：agent、user、org
      pac/               任务图、触发（含 routine）、等待、结果证据、workflow 编译前端
      messaging/         地址、投递、durable inbox、conversation
    runtime/
      agent/             模型绑定解析、能力选择；Agent Cell 只经它取得模型能力
      harness/           执行会话、I/O、生命周期；经 Harness Port 接入具体 harness
      ports/             Provider / Harness / Storage / Transport Port 的定义与契约类型
    edge/
      api/               Daemon Request：MethodSpec 目录、IPC 入口、HTTP 入口、MCP 入口
      adapters/
        harness/         claude、codex、pi、agy 等
        provider/        Magpie 适配与 Provider 管理
        storage/         replicated_spaces（原 OrgFS 存储部分）、sqlite
        transport/       zenoh、tailcat
        platform/        lark 等外部平台
      services/          服务暴露、跨设备转发、连接建立
    app/                 composition root：组装 daemon 进程、进程生命周期、升级
  cli/                 命令行：只依赖 kernel 和 Daemon Request 契约
  gui/                 GUI 会话 host：依赖规则同 cli（命名见 §9 Q1）
```

每一圈和圈内每个子模块都沿用 AGENTS.md 的深模块约定：`interface.py` 定义公共面，实现在 `impl/`，跨模块只消费公共面。

## 4. 依赖规则

```text
cli, gui ──> kernel + Daemon Request 契约
core/edge/api ──> core/domain ──> core/runtime/ports <── core/edge/adapters
core/domain ──> core/engine ──> kernel
core/app ──> 全部（唯一选择具体实现的地方）
```

| 规则 | 内容 | 对应决议条目 |
|---|---|---|
| M1 | `cli`、`gui` 不 import `core`；与 daemon 只经本机 IPC 和契约交互 | D6 |
| M2 | `domain` 不 import `edge`；只依赖 `runtime` 公共面、`engine` 公共面和 `kernel` | A1、A2、A3 |
| M3 | `runtime` 不 import `domain` 实现；Port 用到的类型由 `runtime/ports` 定义 | A1、A4 |
| M4 | `edge/adapters` 只依赖 `runtime/ports` 与 `kernel`，不 import `domain` | A4 |
| M5 | `domain` 内 `pac` 只经 Cell 地址、`messaging` 和公开能力与 `cells` 协作 | A5 |
| M6 | 领域数据只由所属领域读写；`edge/adapters/storage` 不解释领域数据 | A6 |
| M7 | 具体实现只在 `core/app` 选择和组装 | A7 |
| M8 | `edge/api` 的契约满足 A8（不泄漏实现类型与 harness/provider 细节） | A8 |

`scripts/ci/check_module_boundaries.py` 在同一静态导入图上执行既有 `intra/*` 和 M1–M7。#163 机械搬迁后的实现可以位于 `impl/`，也可以位于已归属模块下的其他路径。聚合目录只接纳登记的子模块。各具体 adapter 和 Cell kind 有各自的实现归属，同族实现不共享私有访问权限。顶层 CLI 与 GUI host 都是 M1 来源；根 `gui/` 沿用自己的 TypeScript 门禁。

检查器用显式导出解析已确认的公共面和兼容面。包初始化文件、子树中的任意 `interface.py` 和内部延迟转发表本身不授予跨模块访问权限。经旧兼容面选中符号时，逐跳检查提供方和对应的父包初始化。普通包导入仅沿急切加载边检查。新的公共面负责其跨所有者转发，聚合公共面可以转发所属子模块已声明的公共符号。`core/app` 当前还经同一延迟转发表暴露声明和装配，待拆出独立的声明面后才能据此放行跨层引用。

首次启用时，检查器从已发布的 #163 合并提交 `d331ad2ce369c5633663e5815b7772b6db834940` 扫描源码，并根据该提交与精确启用基点之间的 #167 `core/app` 文件迁移投影导入端点。`scripts/ci/module-boundary-baseline.json` 必须逐身份、逐次数等于该投影，并与候选树扫描相符。首份账本覆盖 664 个 M1–M7 身份、4,775 条 `public-face-bypass` 和 6 条 `reverse-domain`。

M1–M7 以规则、来源模块和禁止的 selector 标识身份。两种直接导入违规以规则、来源模块和导入 selector 标识身份，selector 包含导入模块、所取符号、导入类型和延迟导出名（如有）；重复导入按次数登记。行列位置、诊断 target 和 witness 不参与比较。CI 使用可信事件基点的精确 SHA。仅已固定的首次启用基点可以缺少账本。其余基点直接读取已提交账本并检查只减不增。消失的违规若仍留在候选账本，门禁报 stale；删除账本记录后，报告列出相对基点减少的次数。无效 SHA、缺失的所需对象或无效账本均使门禁失败。

## 5. 关键决定说明

### 5.1 Cell 为核心，类型是声明

现状：cell 是一份数据文档（kind、成员、权限面、参数表），`CellKind = Literal["agent", "org"]`（`daemon/impl/cells/model.py`），类型相关代码只有参数校验（`cells/org/params.py`）。已有裁决：cell 内部是数据；能做成运行时数据的不写死在代码里。

所以 `cells/kinds/` 下每种类型只是一份声明加很薄的校验。新增 User Cell 是加一份声明，不是加一个模块。

User Cell 收拢目前散在各处的「用户」：cell 的 `authority`（`user:u.<sub>`）、`user:<owner>` 的投递（`adapters/user_delivery`）、owner-home 空间、设备与 user key（`identity/impl/users`、`device`、`user_key`、`onboarding`）。设备成为 User Cell 的成员，与 agent 由 harness 成员组成是同一种结构。

### 5.2 OrgFS 一分为二

| 部分 | 现在承担 | 目标 |
|---|---|---|
| 组织的共享空间：目录、成员名册、组织文档、组织内的权限 | 组织的领域状态 | 并入 Org Cell（`domain/cells`，kind `org`） |
| 复制式文档存储：spaces / docs / blob 的 CRDT 复制与同步 | 被 agent cell（owner-home 空间）、conversation（chat space）、组织共同使用 | `edge/adapters/storage/replicated_spaces`，位于 Storage Port 之后 |

若整个 OrgFS 并入 Org Cell，User Cell 和 Agent Cell 存数据就要依赖 Org Cell，违反决议原则 4（Graph 由各领域权威定义）、A6，以及已有裁决「OrgFS → Zenoh → Tailcat 下层不调用上层」。

### 5.3 没有 Cell Runtime

现在的 `daemon/impl/cells/runtime`（`CellRuntimePort`：index、lookup、ensure、update、retire、kick）做两件事：存取 cell 文档（先写 `cells.sqlite3` 再写 OrgFS），以及承载 cell actor。前者是 Cell 的持久化，归 `domain/cells` 经 Storage Port；后者是 Virtual Actor 的本职，归 `core/engine`。架构边界决议与概念图同步删去 Cell Runtime（本 PR 一并修改）。

### 5.4 服务授权与服务暴露

服务授权是 Cell 的能力：「谁能访问我的服务」由 User Cell 或 Org Cell 声明，授权文档属于授权方自己的 Cell。端口暴露、跨设备转发和连接建立是边缘实现，归 `edge/services`。

需要改写的已有裁决措辞：2026-11-25 服务授权裁决写的是「授权文档写在成员自己的 OrgFS 文档里，不进 org cell、不经 org owner 转抄」。本意（不经 owner 转抄）不变，措辞改为「授权文档属于授权方自己的 User Cell，存放在组织空间里由授权方负责的部分」。

### 5.5 kernel 拆分与交互端迁出

CLI 和 GUI host 目前用到 kernel 的本机 IPC、`ProcessFileLock`、`MethodSpec` 类型，因此这些留在顶层 `kernel`。Actor Engine（`kernel/impl/actor_runtime`）只有 daemon 使用，移入 `core/engine`。M1 由边界检查器锁定之后，交互端迁出只是搬目录和改包名。

## 6. 概念到代码的映射

「置信」一列：高 = 读码确认职责；中 = 依目录与文件名判断，迁移前逐项确认。

### 6.1 kernel

| 现在 | 目标 | 置信 |
|---|---|---|
| `kernel/impl/primitives`、`log`、`configuration`、`ipc`、`manysys`、`contracts`、`observation` | `kernel` | 高 |
| `kernel/impl/actor_runtime` | `core/engine` | 高 |
| `kernel/impl/facts`、`kernel/impl/hooks` | 按用途分到 `kernel` 或 `core/engine` | 中 |

### 6.2 identity（解散）

| 现在 | 目标 | 置信 |
|---|---|---|
| `users`、`device`、`user_key`、`onboarding` | `domain/cells`（kind `user`） | 中 |
| `org_directory`、`org_membership`、`authorization`、`adapter_contracts` | `domain/cells`（kind `org` 与能力授权） | 中 |
| `agents`（Agent 实体、配置、存活） | `domain/cells`（kind `agent`） | 高 |
| `agents/home`（home、readiness、原生凭据） | `runtime/agent` 与 `edge/adapters/harness`；原生凭据随 Magpie 迁移删除 | 中 |
| `provider_auth`、`provider_keys` | `edge/adapters/provider` | 高 |
| `sealed_envelope` | `kernel`（密码学原语） | 高 |

### 6.3 daemon

| 现在 | 目标 | 置信 |
|---|---|---|
| `cells` | `domain/cells`；`cells/runtime` 的承载部分归 `core/engine` | 高 |
| `org`（cell actor、成员、邀请） | `domain/cells`（kind `org`） | 中 |
| `orgfs` | 一分为二，见 §5.2 | 高 |
| `pac` | `domain/pac` | 高 |
| `inbox`、`delivery`、`conversations`、`dispatch` | `domain/messaging` | 中 |
| `adapters/user_delivery` | `domain/messaging` | 中 |
| `adapters/lark` | `edge/adapters/platform/lark` | 高 |
| `harnesses/runtime`、`actor`、`turn_delivery`、`streaming`、`protocol`、`carrier`、`session_actor` | `runtime/harness` | 中 |
| `harnesses/claude`、`codex`、`pi`、`agy`、`agent_sdk`、`python_worker` | `edge/adapters/harness` | 高 |
| `harnesses/model_routes`、`model_probe`、`desired_state`（模型绑定存储） | `runtime/agent`；Provider 一侧归 `edge/adapters/provider` | 中 |
| `provider_keys` | `edge/adapters/provider` | 高 |
| `transport`（zenoh、presence）、`network`（路由、可达性、tailcat） | `edge/adapters/transport`；Port 定义在 `runtime/ports` | 中 |
| `service_grants` | `domain/cells`（能力） | 高 |
| `service_connect`、`services`、`forwarding` | `edge/services` | 中 |
| `teleport`、`transfer` | 迁移语义归 `core/engine`，打包与传输归 `edge/adapters` | 中 |
| `request_catalog`、`ipc`、`facade`、`mcp`、`path_authz` | `edge/api` | 中 |
| `agent_templates`、`user_agent` | `domain/cells`（类型声明与数据） | 中 |
| `application`、`composition`、`bootstrap`、`configuration`、`lifecycle`、`lifecycle_manager`、`processes`、`operations`、`upgrade`、`autoupdate`、`updates`、`status`、`actor_custody`、`hooks`、`state_persistence`、`route_registration`、`runtime`、`correlation`、`identity`、`user_key` | 以 `core/app` 为主，逐项确认后拆到所属圈 | 中 |

### 6.4 biz（解散）

| 现在 | 目标 | 置信 |
|---|---|---|
| `routine`、`workflow` | `domain/pac` | 高 |
| `service`（随产品发布的服务） | `core/app` 或 `edge/services`，待确认 | 中 |
| `hooks` | 待确认 | 中 |

### 6.5 shell

| 现在 | 目标 | 置信 |
|---|---|---|
| `cli` | `cli` | 高 |
| `gui` | `gui` | 高 |
| `request_http`、`http_contract` | `edge/api`（HTTP 入口属于 System API） | 高 |
| `daemon_wiring`（routine 协调、hooks、usage、onboarding 启动） | `core/app` 与对应领域 | 中 |
| `login`、`invites` | 协议与状态归 `core`（登录是 daemon 操作）；交互呈现留在 `cli` | 中 |
| `packaging` | `cli` 或构建脚本，待确认 | 中 |

## 7. 缺失概念的归属

| 概念 | 归属 |
|---|---|
| durable inbox | `domain/messaging`；daemon 持有的消息与恢复权威边界不变 |
| conversation | `domain/messaging`；不是 cell（2026-11-16 裁决不变） |
| OrgFS | 见 §5.2 |
| routine | `domain/pac`（触发机制，2026-11-16 裁决：routine 属于 PAC） |
| 用户、设备、授权 | `domain/cells`（User Cell、Org Cell 及其能力） |
| service grant | `domain/cells`（能力），见 §5.4 |

GLOSSARY 中对应条目在各自迁移 PR 中同步更新。

## 8. 迁移

### 8.1 方式

逐个领域搬迁（strangler）：每次搬一个子模块，行为不变，同一个 PR 里在边界检查器加对应规则行，按只减不增推进。不做一次性大搬家。每个 PR 遵守结构门（每个目录最多 7 个直接文件、每个代码文件最多 1000 行）。

### 8.2 顺序与在途开发线

| 步骤 | 内容 | 依赖 / 避让 |
|---|---|---|
| 0 | 建骨架：`core/` 与三圈的公共面（交互端的 `cli/`、`gui/` 到第 8 步再建）；边界检查器支持新包与 M1–M7 规则（先以基线形式登记现有违规） | 无 |
| 1 | `domain/pac`：`daemon/impl/pac` + `biz/routine` + `biz/workflow`；修掉 `pac → harnesses.model_provider` | 无在途线改动这些目录 |
| 2 | `core/engine`：`kernel/impl/actor_runtime` 迁出 | 无 |
| 3 | `domain/messaging`：inbox、delivery、conversations、dispatch、user_delivery | 与 conversation 线确认 |
| 4 | `edge/api`：request_catalog、ipc、HTTP 入口、MCP | daemon-request 收敛线（#60、#70）与 A8 线；先合并它们或协调同一批次 |
| 5 | `domain/cells`：cells、org、identity 的 user/org/agent 部分；新增 kind `user`；OrgFS 一分为二；服务授权并入 | Magpie 线（#97）删除原生凭据之后；模型连接线（#84–#86）合入或重做之后 |
| 6 | `runtime/harness` 与 `edge/adapters/harness` | hc 终端后端（#112）S9 拆除旧交互会话子系统之后 |
| 7 | `runtime/agent` 与 `edge/adapters/provider` | 与 Magpie 线同步 |
| 8 | 交互端：`cli`、`gui` 移到顶层，清除对 `core` 的 import（M1 清零） | 步骤 4 之后（HTTP 入口已在 `edge/api`） |
| 9 | 解散 `identity`、`daemon`、`biz`、`shell` 空壳；AGENTS.md「仓库布局纪律」改为新结构 | 全部完成 |

## 9. 待定问题

以下问题不阻塞本文合入和第 0、1 步，在所列步骤开始前再定。原 Q4（包名）已由 D7 裁定。

| # | 问题 | 选项 | 定于 |
|---|---|---|---|
| Q1 | 交互端目录命名：仓库根已有 `gui/`（TypeScript 网页 UI），`src/mobe/gui/` 会同名 | `cli/` + `gui/`；`cli/` + `gui_host/`；`shell/{cli,gui}` | 第 8 步前（第 0 步的骨架暂不建交互端） |
| Q2 | GUI 会话 host 目前在自己的进程内提供 `request_http`（#2822 单一 Python host）。按 M1，HTTP 入口属于 `core/edge/api`，GUI host 若继续在进程内承载它，就要 import `core` | HTTP 入口回到 daemon 进程，GUI host 只反向代理；或接受 GUI host 依赖 `core/edge/api` 公共面，迁出时一起带走 | 第 4 步前 |
| Q3 | `biz/service`、各处 `hooks`、`packaging` 的归属 | 迁移到对应步骤时逐项确认 | 各自的迁移步骤 |

## 10. 证据状态

本文是目标结构与迁移计划，不声称当前代码已符合。§1 的依赖事实与 §6 的「高」置信映射来自 2026-12-03 对 `origin/dev` `a93aca447d` 的读码；「中」置信项须在对应迁移 PR 中读码确认。
