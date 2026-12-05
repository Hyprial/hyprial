# Routine 解耦实施台账

[设计与现场记录](../agent-lifecycle-routine-decoupling-wip-2026-11-30.md) · [计划 PR #127](/../../pull/127) · [看板页面源文件](progress.html)

Git 保存范围、可复验的验收条件和最终合并证据。本机 Kanban 项目 `routine-detach` 保存卡片状态、直接前置 UUID、阻塞原因和过程证据。内网页面每 15 秒读取该项目。初始计划基线为 `dev@4996472318ea17210040022247edb9c9e76e0220`。

## 实施顺序

| 卡片 | 直接前置 | 交付 | 验收 |
| --- | --- | --- | --- |
| PLAN 计划独立审核 | 无 | 固定 #127 的设计、分片验收、UC 接口和 Kanban。 | 同一提交取得 cc-routine-detach-review 的计划通过记录；#127 继续 Draft。 |
| RD01 隔离环境记录创建与修复基线 | PLAN | 在临时 home 记录普通新建、同名复用、旧 home 修复和默认 routine。用隔离样本做首次只读盘点。 | 区分创建、启动及 routine 注册失败，读回 Cell、identity 和 home 回执。盘点标明来源、模板匹配、用户改写与在途状态，前后配置相同。 |
| RD02 普通 agent 创建与默认 routine 解耦 | RD01 | IPC create 显式触发 Cell 登记；普通 managed 新建/复用从 daemon 内部准备 home，去掉默认调度与其回滚。 | routine 服务可用、不可用及重启后均无隐式注册；有 home 后报告新建成功；旧身份修复失败可重试；external、启动期注册、persona route 和旧已接纳操作均有回归。 |
| RD03 允许最后一条 routine 被移除 | RD02 | 同步协调器和直接移除路径、保留持久化预留及所有权围栏，校对列表契约和操作指南。 | 零条 routine 的 agent 可列出、启动和收发。删除最后一条时借用的 agent 保留，routine 自有 actor 按既有回收规则释放。并发删除与重试只回收一次，其他显式业务 routine 可继续工作。 |
| RD04 暂停调度并允许在途任务交付 | RD03 | 分离停派与图的终态，暂停后停发新任务，已有工作保留到完成或原截止。 | 暂停前后到达的结果都能按原请求结算一次；暂停、重启和恢复不重复派单，不会因暂停取消图或持续高频轮询。 |
| RD05 超时回收与有界状态复查 | RD04 | 修复 stale cycle、非终态状态复查与 effect 遗失重复告警，使用 PAC 权威结果和原 deadline。 | PAC 图仍 running 时，即使 agent 离线或会话已取代，仍保留原归属至完成或原 deadline，期间有界退避且不取消、不升级。到期按权限处置并至多升级一次；原请求有效结果只结算一次，已结算或已超时的重放不再生效。无真实在途的 stale cycle 有界回收，重启不重复告警、结算或升级。 |
| RD06 迁出 home 准备与运行上下文的公开调用者 | RD05 | 迁出 Claude 受管启动、交互 CLI、旧 PTY 和 legacy home 修复的公开调用。更新 teleport 预检及 readiness 提示，联测 #60/#70 的启动租约与身份代次。 | 新建与已有 agent 的受管启动经 daemon 准备 home。缺 home 的 teleport 预检和 readiness 给出可执行的受管启动路径，检查本身无副作用；按提示准备好同一身份后重新检查通过。 |
| RD07 退役公开的内部 home 方法 | RD06 | 最后一位调用者迁出后移除 agent.ensure-home 和 agent.runtime-context 的外部路由、目录与泄漏实现细节的示例。 | 旧 IPC、HTTP、CLI 入口退役，替代启动路径可用。同步契约与生成物、teleport 文档、Pi 恢复指南、GUI 能力清单和 mobe-ops skill；A8 门和启动回归通过。 |
| RD08 存量默认任务盘点与收口演练 | RD07 | 用隔离副本演练识别、备份、停用和恢复旧模板，核对用户改写的同名任务、在途图和遗留 cycle。 | 重复盘点/执行幂等，用户改写项保留，无法确认的项报告；隔离 daemon 串通创建、home、Cell、消息及业务 routine。 |
| CLOSE 汇总证据并收口 #127 | RD08 | 核对每片 dev 合并 SHA、替代关系、独立审核与 CI，复验最终范围，最后提交文档终审并移出 Draft。 | 所有切片均有 dev 落点及验收，计划末版完成独立审核、CI；记录 #127 合并 SHA。 |

## 评审和合入

1. #127 是指向 dev 的文档 PR，计划通过独立审核后保持 Draft。按 RD01–RD08 顺序最多同时推进两张实施卡。前片在当前 head 独审通过并移出 Draft 后，等待 CI 期间可以领取后片。开发、独审、等待 CI 和返工各占一个名额；已有两张时先处理这两张。每个子 PR 正文反链 #127，写明直接依赖及合入 dev 的顺序。[User Cell 同步规则](/../../pull/147)
2. `codex-routine-detach` 开发、自测，固定 base/head/tree、文件差异和证据。行为变更附具名测试的红、绿结果。现状样本用基线读数和来源说明。预估超过约 50 个文件时先复核范围，按能独立合入的行为重新分片，含测试与生成物。
3. `cc-routine-detach-review` 在独立检出审核固定提交，出具通过或退回意见。开发者逐项修改，提交变更后重新送审。实施 PR 审核通过才移出 Draft。
4. 移出 Draft 后运行并核对 CI。当前 gate 监听 opened、synchronize、reopened，ready 本身不会触发。若该 head 的检查已提前结束，重新运行对应 gate；尚在运行则等待。修复 CI 时恢复 Draft，使用新提交重走独审与 CI，记录最后一次检查的 SHA、结果和链接。
5. 同一 head 独审与 CI 均通过后，在 Kanban 登记“待合并”、完整 head 及 CI 链接，释放名额，等待 Owner 按依赖顺序合并。换 head 时旧记录失效，重新计入在制；若两个名额均已占用，优先处理返工，暂停领取后续卡。合入 dev 后记录 merge SHA 并归档。已登记待合并与已合入分开计数。
6. 从最新 dev 开分支。依赖尚未合入的前片时，从前片固定提交开发，以该提交为独审的增量基线。实施 PR 以 dev 为 GitHub 目标，使当前 head 能运行正式 CI。正文列出前片、增量 diff、dev 基线和合并顺序。若已使用临时 PR base，在进入正式 CI 前切回 dev，并复核累计差异和合并树。前片实际合入后再次核对目标、差异和 CI。head 变化须重新独审。全部实施片均合入 dev 或有经独审确认的等效落点后，回填本文件的最终证据，再对 #127 最终提交独审、移出 Draft、跑 CI、等待合并。

### dev 合入窗口与产品改名

2026 年 12 月 4 日，#155 合入后进入 dev 冻结窗口，最晚北京时间 03:00 冻结合入。在途实施 PR 可以在 dev 目标上验证，按上述顺序由 Owner 安排合并。[#157 独立审核](/../../pull/157#issuecomment-7387082197) · [#157 固定提交的 CI](/../../pull/157#issuecomment-7388710462)

#152 于北京时间 09:54 合入 dev（`084303fc2f`）。跨窗口分支从该提交取得 [改名工具](../../../scripts/rename/README.md)，用私有清单执行 plan、apply、check，再合并更新后的 dev。保留上游手修，重建本片生成物，核对增量差异后固定新 base、head、tree，重新独审并核实正式 CI。[Allen 的改名窗口](/../../pull/157#issuecomment-7385838420)

按 [#127 的搬迁留言](/../../pull/127#issuecomment-7398561947)，#142 依次推进 0 → 6 → 7 → 1 → 2 → 3 → 4 → 5 → 8 → 9。期间可继续开发、独审及 CI。#159、#161 涉及第 1 步 PAC/routine 与第 4 步 request catalog/IPC；后续各片以实际差异判断。涉及的搬迁步骤合入后，在分支按[重构工具说明](../../../scripts/refactor/README.md)重放对应 manifest，合并新 dev、重建生成物并重新独审与验证，再交 Owner 合入。模型绑定在第 7 步后接入，交叉冲突以 #97 与 #135 为准。

#163 合入后，当前验证入口按新布局列在下节。按官方 core_layout 映射复核本计划的四个文件，映射未改写文本；原始调查的旧路径保留其提交锚点。[目录搬迁完成记录](/../../pull/127#issuecomment-7400587820)

## 验证入口和交接

- RD01/RD02 从 `tests/identity/agents/registry/entity/test_routines.py`、`tests/daemon/application/routines/test_default_routine_template.py`、`tests/daemon/attach/` 和 `tests/identity/agents/home/roots/` 开始。RD01 记录现状，RD02 在引入新行为时更新对应断言。区分 routine 服务缺席、明确拒绝及接纳后超时。验收旧补偿回放不会删除其他代次。
- RD03 覆盖 daemon 协调器与直接 registry 两条路径，并验证 `agent.list` 的字段兼容性。RD04/RD05 从 `tests/biz/routines/actors/inflight/` 的真实 store 与可控制时钟开始，增加暂停前已派发的完成、重复状态、失联、超时和重启场景。PAC 的创建者与 terminal proof 决定谁能结算哪张图。
- RD06 对照 [P02](/../../pull/60) 和[收敛设计](/../../pull/70)，逐条记录两个待退役方法的调用者、替代入口及复验结果。覆盖 Claude managed launch（`src/mobe/cli/commands/agent/runtime/claude.py`）、交互启动、旧 PTY、headless、legacy home 修复及 readiness 的 action。启动保留租约和身份代次检查，验证或修复失败后仍可按原身份重试。
- 源端 teleport 预检保持只读。`tests/daemon/teleport/source/test_preflight.py::test_agent_without_home_points_at_managed_start` 覆盖 dry-run 和实际请求均在传输或停机前返回 `TELEPORT_RUNTIME_UNSUPPORTED`，提示经受管启动准备该 agent 的 home。再测执行提示后保留原身份、重试预检通过。readiness 同样验证提示可执行、检查本身不写 home。
- RD07 逐项核对 IPC/HTTP 路由、CLI 帮助、契约、生成类型，以及 `docs/design/agent-teleport-{handoff,protocol}.md`、`contract/identity/default-claude-credential.md`、`docs/guides/pi-projection-recovery.md`、`gui/docs/business-lines/README.zh-CN.md` 和 `src/mobe/skills/mobe-ops/SKILL.md`。搜索两个旧方法及 CLI 拼写，逐项区分活动指引、退役说明、负向测试和历史证据；活动调用及推荐旧命令的指引计数均为零。
- 触及普通 agent 的隐式通知生产者前与 [User Cell](/../../pull/147#issuecomment-7384153119) 核对。保留显式业务 routine 的既有升级目标和收件回执。稳定 uid 的生产切换归 UC11，与 Messaging 接收方同片启用。
- 聚焦测试使用隔离目录。产品改动按 AGENTS.md 运行结构门、模块门、焦点测试、全套 pytest 和 Ruff。契约变更同步 OpenAPI、GUI 生成物、契约测试及相关 skill。RD08 在隔离 daemon 完成端到端验证。将真实执行的 PASS/FAIL/BLOCKED 与未覆盖的 UNKNOWN 分开记录。复验入口见 [RD08 的隔离演练和 E2E-016](/../../pull/292)。

## 合并证据

计划首轮独审由 `cc-routine-detach-review` 于 2026-12-04 回报。审核 [410d960a](/../../commit/410d960aa519770b496602da9122570397f79edf) 的结果为 CHANGES_REQUESTED，记录在 PAC `wf-bd6a7617a59b44e5b039346fd86976e2/review`。本次修订在 RD05 明确离线后的原期限、单次结算与重放，在 RD06/RD07 补入 teleport、readiness、Claude 启动及运维资料，也明确了 RD01 只读盘点和 RD03 按所有权回收的验收条件。

第二轮独审通过 [1906b146](/../../commit/1906b1464b6551266d7352f540d6a1963b2e7d88)，记录在 PAC `wf-439dcc2c223546b49e44a954a4ce892e/review`。下表分别记录 cc 独审的提交、合入人验证的最终提交和 dev 上的合并提交。每行链接指向合入人对四个 Linux 测试分片的对照记录。

| 实施片 | cc 独审 PASS | 合入前 head | dev 合并提交 | 合入时的 Linux 测试结果 |
| --- | --- | --- | --- | --- |
| RD01 | `681fea83` | `1c1f14b9` | `a729f6aa` | PR 114 项失败，基线 115 项，新增 0。[#158 合入记录](/../../pull/158#issuecomment-7406276185) |
| RD02 | `7fc92801` | `95d1a89c` | `8e7a4ea8` | PR 76 项失败，对照 dev 115 项，新增 0。[#159 合入记录](/../../pull/159#issuecomment-7407358447) |
| RD03 | `57bb0756` | `698b214e` | `ad33f078` | PR 与基线各 78 项失败，新增 0。[#161 合入记录](/../../pull/161#issuecomment-7408227863) |
| RD04 | `3dbae6d7` | `f3b9bc83` | `fa334c24` | PR 与基线的 6 项失败相同，新增 0。[#215 合入记录](/../../pull/215#issuecomment-7419038168) |
| RD05 | `5ec60306` | `61cc4223` | `352408b1` | PR 与基线的四分片均通过。[#231 合入记录](/../../pull/231#issuecomment-7420891147) |
| RD06 | `a59788d8` | `ee0ca3c4` | `b4e8290d` | PR 四分片共 33,675 项，0 失败或错误，对照 dev 有 1 项失败。[#238 合入记录](/../../pull/238#issuecomment-7421823724) |
